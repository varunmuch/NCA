"""No student message, reply or document text in any log record or in Sentry's before_send output."""

import json
import logging
from types import SimpleNamespace

import pytest

from app.core import llm, observability as obs
from app.services import counselor_service as cs
from app.services import record_updates
from app.services import document_service as ds
from tests.test_counselor_stream import collect, fake_turn, stream_of  # noqa: F401

STUDENT_TEXT = "zq-student-words I want to be a zebra wrangler"
REPLY_TEXT = "zq-reply-words Zebra wrangling sounds fun."
DOC_TEXT = "zq-document-words Jane Roe, GPA 3.9, Lincoln High"


@pytest.fixture(autouse=True)
def no_record_extraction(monkeypatch):
    """The turn would otherwise call the real model to look for record changes."""

    async def nothing(text, record):
        return {}, []

    monkeypatch.setattr(record_updates, "extract", nothing)


def everything_logged(caplog) -> str:
    """Formatted message, raw args, and the JSON formatter's output for every record."""

    parts = []

    for record in caplog.records:
        parts.append(record.getMessage())
        parts.append(repr(record.args))
        parts.append(obs.JsonFormatter().format(record))

    return "\n".join(parts)


def assert_clean(caplog, *secrets):
    logged = everything_logged(caplog)

    for secret in secrets:
        assert secret not in logged


def test_chat_turn_logs_no_text(fake_turn, monkeypatch, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(cs, "chat_stream", stream_of(REPLY_TEXT))

    async def extras(*args, **kwargs):
        raise llm.LLMError("model said: " + REPLY_TEXT + " about " + STUDENT_TEXT)

    monkeypatch.setattr(cs, "chat_json", extras)
    events = collect(text=STUDENT_TEXT)

    assert events[-1]["event"] == "done"
    assert caplog.records
    assert_clean(caplog, "zq-student-words", "zq-reply-words")


def test_failed_chat_turn_logs_no_text(fake_turn, monkeypatch, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)

    async def broken(messages, **kwargs):
        raise RuntimeError("boom: " + STUDENT_TEXT + REPLY_TEXT)
        yield ""

    monkeypatch.setattr(cs, "chat_stream", broken)
    events = collect(text=STUDENT_TEXT)

    assert events[-1]["event"] == "error"
    assert_clean(caplog, "zq-student-words", "zq-reply-words")


def test_document_processing_logs_no_text(monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    path = tmp_path / "resume.docx"
    path.write_bytes(b"x")
    record = SimpleNamespace(id=7, file_path=str(path), doc_type="resume", status="processing", error_message=None)

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, model, key):
            return record

        async def commit(self):
            return None

    monkeypatch.setattr(ds, "AsyncSessionLocal", lambda: FakeSession())

    def reads_text(_path):
        raise RuntimeError("parser choked on: " + DOC_TEXT)

    monkeypatch.setattr(ds, "_docx_text", reads_text)

    import asyncio

    asyncio.run(ds.process_document(7))

    assert record.status == "failed"
    assert_clean(caplog, "zq-document-words", "Jane Roe")

    # Details extraction failing after the text was read must not log the text either.
    monkeypatch.setattr(ds, "_docx_text", lambda _p: DOC_TEXT * 3)

    async def extraction_fails(doc_type, text):
        raise llm.LLMError(text)

    monkeypatch.setattr(ds, "_extract_structured", extraction_fails)
    caplog.clear()

    try:
        asyncio.run(ds.process_document(7))
    except Exception:
        pass  # later steps need a real database; only the log lines up to here matter

    assert_clean(caplog, "zq-document-words", "Jane Roe")


def test_sentry_before_send_drops_all_text():
    event = {
        "message": STUDENT_TEXT,
        "request": {"data": {"text": STUDENT_TEXT}, "query_string": DOC_TEXT},
        "logentry": {"message": "reply %s", "params": [REPLY_TEXT]},
        "breadcrumbs": {"values": [{"message": REPLY_TEXT}]},
        "extra": {"doc": DOC_TEXT},
        "exception": {"values": [{"type": "LLMError", "value": REPLY_TEXT, "stacktrace": {"frames": [
            {"function": "run_turn_stream", "vars": {"text": STUDENT_TEXT}, "context_line": f"text = '{DOC_TEXT}'"}]}}]},
    }
    out = json.dumps(obs.scrub_event(event))

    for secret in ("zq-student-words", "zq-reply-words", "zq-document-words"):
        assert secret not in out
