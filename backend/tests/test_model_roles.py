"""The background model never answers a live reply and defaults to the chat model."""

import asyncio
from app.core import llm
from app.services import counselor_service, plan_revision, plan_service, roadmap_service


def _fresh_llm():
    """A separate copy of llm.py, so the shared module is left alone."""

    import importlib.util

    spec = importlib.util.spec_from_file_location("llm_copy", llm.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_background_model_defaults_to_chat_model(monkeypatch):
    monkeypatch.delenv("CIE_BACKGROUND_MODEL", raising=False)
    fresh = _fresh_llm()
    assert fresh.BACKGROUND_MODEL == fresh.MODEL_NAME
    monkeypatch.setenv("CIE_BACKGROUND_MODEL", "slow-big")
    assert _fresh_llm().BACKGROUND_MODEL == "slow-big"


def _capture(monkeypatch):
    seen = []

    async def fake_completion(messages, *, model=None, **kwargs):
        seen.append(model or llm.MODEL_NAME)
        return "{}"

    monkeypatch.setattr(llm, "chat_completion", fake_completion)
    monkeypatch.setattr(llm, "BACKGROUND_MODEL", "slow-big")
    return seen


def test_background_helpers_use_background_model(monkeypatch):
    seen = _capture(monkeypatch)
    asyncio.run(llm.background_json([], schema={}, schema_name="t", max_tokens=5))
    asyncio.run(llm.background_completion([], max_tokens=5))
    assert seen == ["slow-big", "slow-big"]


def test_chat_json_uses_chat_model(monkeypatch):
    seen = _capture(monkeypatch)
    asyncio.run(llm.chat_json([], schema={}, schema_name="t", max_tokens=5))
    assert seen == [llm.MODEL_NAME]


def test_live_reply_path_never_uses_background(monkeypatch):
    # Streaming replies and counselor extras use chat_stream / chat_json only.
    assert counselor_service.chat_stream is llm.chat_stream
    assert counselor_service.chat_json is llm.chat_json
    assert not hasattr(counselor_service, "background_json")

    payloads = []

    class Boom(Exception):
        pass

    class FakeClient:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        def stream(self, method, url, json=None):
            payloads.append(json)
            raise Boom

    monkeypatch.setattr(llm, "BACKGROUND_MODEL", "slow-big")
    monkeypatch.setattr(llm.httpx, "AsyncClient", FakeClient)

    async def drain():
        async for _ in llm.chat_stream([], max_tokens=5):
            pass

    try:
        asyncio.run(drain())
    except Boom:
        pass

    assert payloads and payloads[0]["model"] == llm.MODEL_NAME


def test_background_jobs_are_routed_through_the_helper():
    assert plan_service.background_json is llm.background_json
    assert roadmap_service.background_json is llm.background_json
    assert plan_revision.background_json is llm.background_json
    assert counselor_service.background_completion is llm.background_completion
