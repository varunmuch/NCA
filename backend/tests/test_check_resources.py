import asyncio
import hashlib
import http.server
import threading

import httpx
import pytest

from scripts import check_resources as cr


class Handler(http.server.BaseHTTPRequestHandler):
    body = b"hello"

    def do_GET(self):
        if self.path == "/ok":
            self.send_response(200); self.end_headers(); self.wfile.write(Handler.body)
        elif self.path == "/moved":
            self.send_response(301); self.send_header("Location", "/ok"); self.end_headers()
        else:
            self.send_response(404); self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    Handler.body = b"hello"
    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def run(entries):
    return asyncio.run(cr.run(entries, "2026-11-12"))


def test_ok_is_dated_and_hashed(server):
    entry = {"id": "a", "url": server + "/ok"}
    report = run([entry])
    assert report[0]["status"] == "ok"
    assert entry["as_of"] == entry["last_checked"] == "2026-11-12" and entry["content_hash"] == hashlib.sha256(b"hello").hexdigest()[:16]


def test_broken_is_marked_and_not_dated(server):
    entry = {"id": "b", "url": server + "/gone"}
    assert run([entry])[0]["status"] == "broken"
    assert entry["status"] == "broken" and "as_of" not in entry and "last_checked" not in entry


def test_connection_failure_is_broken():
    entry = {"id": "c", "url": "http://127.0.0.1:1/x"}
    assert run([entry])[0]["status"] == "broken"


def test_changed_content_keeps_old_as_of(server):
    entry = {"id": "d", "url": server + "/ok", "as_of": "2026-01-01", "content_hash": "0" * 16}
    assert run([entry])[0]["status"] == "changed"
    assert entry["as_of"] == "2026-01-01" and entry["last_checked"] == "2026-11-12"


def test_redirect_to_another_place_is_changed(server):
    entry = {"id": "e", "url": server + "/moved"}
    assert run([entry])[0]["status"] == "changed" and "as_of" not in entry


def test_checker_never_sends_student_data_or_stores_content():
    src = open(cr.__file__).read()
    body = src.split("\"\"\"")[2]
    assert "student" not in body.lower() and "response.text" not in body


def test_only_non_ok_results_are_queued(monkeypatch):
    from app.services import update_queue

    calls = []

    async def propose(source, data_file, target, change, entry=None, evidence=None):
        calls.append((source, target, change))
        return 1

    monkeypatch.setattr(update_queue, "propose", propose)
    report = [{"id": "a", "url": "u", "status": "ok"}, {"id": "b", "url": "u", "status": "broken", "detail": "HTTP 404"}, {"id": "c", "url": "u", "status": "changed", "detail": ""}]
    assert asyncio.run(cr.queue(report, "2026-11-12")) == 2
    assert [c[1:] for c in calls] == [("b", "broken"), ("c", "changed")]
