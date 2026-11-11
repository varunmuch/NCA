"""The model probe passes a compliant stub server and fails a broken one."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts import check_model


def make_handler(mode: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: dict | str, ctype="application/json"):
            data = (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, "")

            if self.path == "/v1/models":
                return self._send(200, {"data": [{"id": "cie-vl", "root": "org/stub-model"}]})

            self._send(404, {})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))

            if self.path == "/tokenize":
                return self._send(200, {"count": len(body["prompt"]) // 4, "tokens": []})

            prompt = body["messages"][0]["content"]

            if body.get("stream"):
                if mode == "broken":  # one blob, not a stream
                    return self._send(200, {"choices": [{"message": {"content": "1 2 3"}}]})

                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()

                for number in range(1, 8):
                    chunk = {"choices": [{"delta": {"content": f"{number} "}}]}
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.flush()
                    time.sleep(0.02)

                self.wfile.write(b"data: [DONE]\n\n")
                self.close_connection = True
                return

            if "response_format" in body:
                content = "not json {" if mode == "broken" else json.dumps(
                    {"career": "Nurse", "fit": "high", "next_steps": ["Take biology"], "years_of_study": 4}
                )
                return self._send(200, {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]})

            if mode == "broken":
                return self._send(400, {"error": "maximum context length exceeded"})

            answer = check_model.NEEDLE if "secret locker code" in prompt else "ok"
            self._send(200, {"choices": [{"message": {"content": f"The code is {answer}"}, "finish_reason": "stop"}]})

    return Handler


@pytest.fixture
def serve():
    servers = []

    def start(mode: str) -> str:
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(mode))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start

    for server in servers:
        server.shutdown()
        server.server_close()


def test_compliant_server_passes(serve, capsys):
    base = serve("good")
    metrics = check_model.run(base, "cie-vl", 16384)

    assert metrics["guided_json_ok"] == 1.0
    assert metrics["streaming_ok"] == 1.0
    assert metrics["full_context_ok"] == 1.0
    assert metrics["chars_per_token"] == pytest.approx(4.0, abs=0.3)
    assert metrics["model"] == "org/stub-model"
    assert check_model.main(["--json", "--base-url", base]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("METRICS {")


def test_broken_server_fails(serve, capsys):
    base = serve("broken")
    metrics = check_model.run(base, "cie-vl", 16384)

    assert metrics["guided_json_ok"] == 0.0
    assert metrics["streaming_ok"] == 0.0
    assert metrics["full_context_ok"] == 0.0
    assert check_model.main(["--json", "--base-url", base]) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("METRICS ")


def test_unreachable_server_exits_3():
    assert check_model.main(["--base-url", "http://127.0.0.1:9"]) == 3


def test_schema_validator_rejects_bad_values():
    assert not check_model.validate({"career": "x", "fit": "great", "next_steps": ["a"], "years_of_study": 1}, check_model.SCHEMA)
    assert not check_model.validate({"career": "x"}, check_model.SCHEMA)
