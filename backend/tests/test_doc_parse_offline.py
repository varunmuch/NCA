import logging
import socket

from app.services.doc_parse import engine
from tests.scan_support import needs_models, truth_for

pytestmark = needs_models


def test_parser_works_with_the_network_blocked_and_logs_no_text(scans, monkeypatch, caplog):
    def blocked(*args, **kwargs):
        raise AssertionError("the parser tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(engine, "_converter", None)  # build fresh under the block
    engine._converter = None

    path = scans / "01_transcript_clean.pdf"
    truth = truth_for(path)

    with caplog.at_level(logging.DEBUG):
        parsed = engine.parse_file(path)

    assert parsed.text
    logs = caplog.text
    assert truth["student"] not in logs
    assert all(row["course"] not in logs for row in truth["rows"])
    assert truth["school"] not in logs
