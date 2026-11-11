"""Per-student rate limits: limits per student and action, isolation, the friendly 429, and window reset (no database)."""

import asyncio

import pytest
from fastapi import HTTPException

from app.api.student_routes import router
from app.services import rate_limit


class Counters:
    """In-memory stand-in for the usage_counters upsert."""

    def __init__(self):
        self.rows: dict[tuple, int] = {}

    async def __call__(self, factory, student_id, action, start):
        key = (student_id, action, start)
        self.rows[key] = self.rows.get(key, 0) + 1
        return self.rows[key]


@pytest.fixture
def counters():
    return Counters()


def hit(counters, student, action="chat", at=1000.0):
    return asyncio.run(rate_limit.check(student, action, now=lambda: at, count=counters))


def test_chat_stops_after_the_limit_with_a_friendly_429(counters, monkeypatch):
    monkeypatch.setenv("CIE_RATE_CHAT_MAX", "3")

    for _ in range(3):
        hit(counters, "s1")

    with pytest.raises(HTTPException) as caught:
        hit(counters, "s1")

    assert caught.value.status_code == 429
    assert caught.value.detail == "You've sent a lot of messages in a short time. Take a short break and try again in a few minutes."
    assert int(caught.value.headers["Retry-After"]) >= 1


def test_one_student_hitting_the_limit_does_not_block_another(counters, monkeypatch):
    monkeypatch.setenv("CIE_RATE_CHAT_MAX", "2")
    hit(counters, "s1"); hit(counters, "s1")

    with pytest.raises(HTTPException):
        hit(counters, "s1")

    hit(counters, "s2")  # still fine
    hit(counters, "s2")


def test_actions_are_counted_separately(counters, monkeypatch):
    monkeypatch.setenv("CIE_RATE_CHAT_MAX", "1")
    hit(counters, "s1", "chat")
    hit(counters, "s1", "plan")
    hit(counters, "s1", "upload")

    with pytest.raises(HTTPException):
        hit(counters, "s1", "chat")


def test_the_count_starts_over_in_the_next_window(counters, monkeypatch):
    monkeypatch.setenv("CIE_RATE_CHAT_MAX", "1")
    monkeypatch.setenv("CIE_RATE_CHAT_WINDOW", "300")
    hit(counters, "s1", at=1000.0)  # window 900..1200

    with pytest.raises(HTTPException):
        hit(counters, "s1", at=1199.0)

    hit(counters, "s1", at=1200.0)  # new window


def test_limits_have_defaults_and_bad_env_values_fall_back(monkeypatch):
    monkeypatch.setenv("CIE_RATE_PLAN_MAX", "lots")
    assert rate_limit.limit_for("plan").max == rate_limit.DEFAULTS["plan"].max
    assert rate_limit.limit_for("upload").window > 0


def test_the_expensive_student_routes_are_limited():
    limited_paths = {}

    for route in router.routes:
        if "POST" in getattr(route, "methods", ()):
            names = [d.call.__qualname__ for d in route.dependant.dependencies]
            limited_paths[route.path.removeprefix("/api/v1")] = any("limited" in n for n in names)

    for path in ("/me/counselor/messages", "/me/counselor/messages/stream", "/me/plans", "/me/plans/stream", "/me/documents"):
        assert limited_paths[path], path
