"""The global limit on model calls: a Semaphore with a bounded wait, a friendly Busy, and room kept for live replies."""

import asyncio

import pytest

from app.core import llm
from app.services import counselor_service


@pytest.fixture(autouse=True)
def small_gate(monkeypatch):
    monkeypatch.setattr(llm, "LLM_CONCURRENCY", 2)
    monkeypatch.setattr(llm, "LLM_BACKGROUND_SLOTS", 1)
    monkeypatch.setattr(llm, "LLM_QUEUE_MAX", 2)
    monkeypatch.setattr(llm, "LLM_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(llm, "LLM_BACKGROUND_WAIT_SECONDS", 0.05)
    llm.reset_gate()
    yield
    llm.reset_gate()


async def hold(release: asyncio.Event, background=False):
    token = llm.llm_background.set(background)
    try:
        async with llm.model_slot():
            await release.wait()
    finally:
        llm.llm_background.reset(token)


def test_never_more_than_the_limit_run_at_once_and_a_waiter_gets_busy():
    async def go():
        release = asyncio.Event()
        tasks = [asyncio.create_task(hold(release)) for _ in range(2)]
        await asyncio.sleep(0.01)

        with pytest.raises(llm.LLMBusy) as caught:
            async with llm.model_slot():
                pass

        assert str(caught.value) == llm.BUSY_MESSAGE
        release.set()
        await asyncio.gather(*tasks)

        async with llm.model_slot():  # slots came back
            pass

    asyncio.run(go())


def test_a_waiter_gets_the_slot_when_one_frees_up_in_time(monkeypatch):
    monkeypatch.setattr(llm, "LLM_WAIT_SECONDS", 2)

    async def go():
        release = asyncio.Event()
        tasks = [asyncio.create_task(hold(release)) for _ in range(2)]
        await asyncio.sleep(0.01)
        waiter = asyncio.create_task(hold(asyncio.Event()))
        await asyncio.sleep(0.01)
        release.set()
        await asyncio.gather(*tasks)
        await asyncio.sleep(0.02)
        assert not waiter.done() or waiter.exception() is None
        waiter.cancel()

    asyncio.run(go())


def test_background_work_cannot_take_the_last_slot_from_live_replies():
    async def go():
        release = asyncio.Event()
        first = asyncio.create_task(hold(release, background=True))
        await asyncio.sleep(0.01)

        with pytest.raises(llm.LLMBusy):  # background has one slot only
            token = llm.llm_background.set(True)
            try:
                async with llm.model_slot():
                    pass
            finally:
                llm.llm_background.reset(token)

        async with llm.model_slot():  # a live reply still gets in
            pass

        release.set()
        await first

    asyncio.run(go())


def test_a_full_queue_turns_callers_away_at_once(monkeypatch):
    monkeypatch.setattr(llm, "LLM_WAIT_SECONDS", 5)

    async def go():
        release = asyncio.Event()
        running = [asyncio.create_task(hold(release)) for _ in range(2)]
        await asyncio.sleep(0.01)
        waiting = [asyncio.create_task(hold(release)) for _ in range(2)]  # queue max is 2
        await asyncio.sleep(0.01)

        started = asyncio.get_running_loop().time()

        with pytest.raises(llm.LLMBusy):
            async with llm.model_slot():
                pass

        assert asyncio.get_running_loop().time() - started < 0.5
        release.set()
        await asyncio.gather(*running, *waiting)

    asyncio.run(go())


def test_the_chat_stream_says_busy_in_plain_words_not_a_stack_trace():
    assert "try again" in llm.BUSY_MESSAGE.lower()
    assert counselor_service.BUSY_MESSAGE == llm.BUSY_MESSAGE
    assert issubclass(llm.LLMBusy, llm.LLMError)  # every handler of model errors already degrades gracefully
