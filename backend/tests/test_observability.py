"""Request ids, JSON logs, /metrics, /ready and Sentry scrubbing. No database or model."""

import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import metrics, observability as obs


@pytest.fixture
def client(monkeypatch):
    metrics.reset()
    app = FastAPI()
    app.add_middleware(obs.RequestIdMiddleware)
    app.include_router(obs.router)

    @app.get("/items/{item_id}")
    async def item(item_id: str):
        return {"request_id": obs.request_id_var.get()}

    async def no_depth():
        return 3.0

    monkeypatch.setattr(obs, "queue_depth", no_depth)
    monkeypatch.delenv("CIE_METRICS_TOKEN", raising=False)
    # TestClient's peer address is "testclient"; treat it as localhost.
    return TestClient(app, client=("127.0.0.1", 5000))


def test_request_id_is_made_echoed_and_validated(client):
    made = client.get("/items/1")
    assert len(made.headers["x-request-id"]) == 32
    assert made.json()["request_id"] == made.headers["x-request-id"]

    kept = client.get("/items/1", headers={"X-Request-ID": "abc-12345.xyz"})
    assert kept.headers["x-request-id"] == "abc-12345.xyz"

    for bad in ("short", "has space in it!!", "x" * 80, "semi;colon;id;id", "../../etc/passwd"):
        replaced = client.get("/items/1", headers={"X-Request-ID": bad})
        assert replaced.headers["x-request-id"] != bad


def test_json_log_has_fixed_fields_and_no_message_text():
    token = obs.request_id_var.set("req-12345678")

    try:
        record = logging.LogRecord("cie.test", logging.WARNING, __file__, 1, "Turn failed for %s", ("SECRET WORDS",), None)
        out = json.loads(obs.JsonFormatter().format(record))
    finally:
        obs.request_id_var.reset(token)

    assert set(out) == {"timestamp", "level", "logger", "request_id", "event"}
    assert out["request_id"] == "req-12345678" and out["level"] == "WARNING" and out["logger"] == "cie.test"
    assert "SECRET WORDS" not in json.dumps(out)


def test_metrics_counts_routes_by_template_and_is_local_only(client):
    client.get("/items/aaa")
    client.get("/items/bbb")
    metrics.inc("cie_model_busy_rejections_total", priority="live")
    body = client.get("/metrics")

    assert body.status_code == 200
    text = body.text
    assert 'cie_http_requests_total{method="GET",route="/items/{item_id}",status="200"} 2' in text
    assert "aaa" not in text
    assert "cie_http_request_seconds_bucket" in text
    assert 'cie_model_busy_rejections_total{priority="live"} 1' in text
    assert "cie_jobs_queued 3" in text

    assert client.get("/metrics", headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 404


def test_metrics_token_and_remote_callers(client, monkeypatch):
    remote = TestClient(client.app, client=("10.0.0.9", 5000))
    assert remote.get("/metrics").status_code == 404

    monkeypatch.setenv("CIE_METRICS_TOKEN", "t" * 20)
    assert remote.get("/metrics").status_code == 404
    assert remote.get("/metrics", headers={"Authorization": "Bearer " + "t" * 20}).status_code == 200
    assert client.get("/metrics").status_code == 404  # a token is required once set, even from localhost


def test_model_slot_counts_calls_and_busy(monkeypatch):
    import asyncio

    from app.core import llm

    metrics.reset()
    llm.reset_gate()
    monkeypatch.setattr(llm, "LLM_QUEUE_MAX", 0)
    llm.reset_gate()

    async def run():
        with pytest.raises(llm.LLMBusy):
            async with llm.model_slot():
                pass

    asyncio.run(run())
    assert metrics.counter_value("cie_model_busy_rejections_total", priority="live") == 1

    monkeypatch.setattr(llm, "LLM_QUEUE_MAX", 5)
    llm.reset_gate()

    async def ok():
        async with llm.model_slot():
            pass

    asyncio.run(ok())
    llm.reset_gate()
    assert metrics.counter_value("cie_model_calls_total", priority="live") == 1
    assert 'cie_model_call_seconds_count{priority="live"} 1' in metrics.render()


def test_ready_names_the_failed_part(client, monkeypatch):
    async def up():
        return True

    async def down():
        return False

    monkeypatch.setattr(obs, "check_db", up)
    monkeypatch.setattr(obs, "check_model", up)
    assert client.get("/ready").status_code == 200

    monkeypatch.setattr(obs, "check_model", down)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["failed"] == ["model"]

    monkeypatch.setattr(obs, "check_db", down)
    assert client.get("/ready").json()["failed"] == ["database", "model"]


def test_sentry_is_off_without_a_dsn(monkeypatch):
    monkeypatch.delenv("CIE_SENTRY_DSN", raising=False)
    assert obs.init_sentry() is False


def test_scrub_event_drops_bodies_and_text():
    event = {
        "message": "student said hello",
        "request": {"data": {"text": "my words"}, "headers": {"cookie": "x"}},
        "breadcrumbs": {"values": [{"message": "my words"}]},
        "logentry": {"message": "my words"},
        "user": {"id": "s1"},
        "exception": {"values": [{"type": "ValueError", "value": "my words", "stacktrace": {"frames": [
            {"function": "f", "vars": {"text": "my words"}, "context_line": "x = 'my words'"}]}}]},
    }
    out = obs.scrub_event(event)
    assert "my words" not in json.dumps(out)
    assert out["exception"]["values"][0]["type"] == "ValueError"
    assert out["exception"]["values"][0]["stacktrace"]["frames"][0]["function"] == "f"
