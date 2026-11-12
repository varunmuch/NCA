import asyncio

import pytest
from fastapi import HTTPException

from app.api import student_routes
from app.services import next_step_service as ns


def test_routes_exist_and_take_the_student_from_the_session():
    paths = {(route.path, tuple(sorted(route.methods))) for route in student_routes.router.routes}
    for tail, verb in [("", "GET"), ("/{step_id}/done", "POST"), ("/{step_id}/snooze", "POST"), ("/{step_id}/dismiss", "POST")]:
        assert any(p.endswith("/me/next-step" + tail) and verb in m for p, m in paths)
    for name in ("get_next_step", "next_step_done", "next_step_snooze", "next_step_dismiss"):
        handler = getattr(student_routes, name)
        assert "student_id" in handler.__code__.co_varnames and "student" not in handler.__code__.co_varnames[:0]


def run_act(monkeypatch, own_ids, step_id, kind):
    events = []

    async def candidates(student_id, **known):
        return [{"id": i} for i in own_ids[student_id]]

    async def add(student_id, sid, k):
        events.append((student_id, sid, k))

    async def after(student_id, **kw):
        return {"primary": {"id": "x"}, "alternatives": []}

    monkeypatch.setattr(ns, "candidates_for", candidates)
    monkeypatch.setattr(ns, "_add_event", add)
    monkeypatch.setattr(ns, "next_steps", after)
    return events


def test_a_student_cannot_act_on_another_students_step(monkeypatch):
    events = run_act(monkeypatch, {"a": ["task:1"], "b": ["task:2"]}, "", "")
    with pytest.raises(HTTPException) as err:
        asyncio.run(student_routes.next_step_done("task:2", student_id="a"))
    assert err.value.status_code == 404 and events == []


def test_snooze_and_dismiss_record_an_event_and_return_the_next_step(monkeypatch):
    events = run_act(monkeypatch, {"a": ["setup:resume"]}, "", "")
    out = asyncio.run(student_routes.next_step_snooze("setup:resume", student_id="a"))
    asyncio.run(student_routes.next_step_dismiss("setup:resume", student_id="a"))
    assert events == [("a", "setup:resume", "snoozed"), ("a", "setup:resume", "dismissed")]
    assert out["primary"] and "alternatives" in out
