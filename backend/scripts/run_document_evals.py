"""
Parser accuracy on synthetic scans (deterministic, no model, no network).

    cd backend && .venv/bin/python -m scripts.run_document_evals --json

Parses every generated scan with sockets blocked and counted, then scores
the structured rows against the ground truth. The last stdout line is
METRICS {...}. Deliberately bad scans count as handled when the parse asks
for a clearer scan or flags every row; they are not in the accuracy figures.
"""

import argparse
import json
import re
import socket
import sys
import tempfile
from pathlib import Path

network_calls = 0


def _block_sockets() -> None:
    def blocked(*args, **kwargs):
        global network_calls
        network_calls += 1
        raise OSError("network is blocked during the parser eval")

    socket.socket.connect = blocked
    socket.getaddrinfo = blocked


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _match(course: str, rows):
    key = _norm(course)

    for row in rows:
        if _norm(row.course) == key:
            return row

    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dir", type=Path)
    args = parser.parse_args()

    from scripts.make_scan_fixtures import make_fixtures

    out = args.dir or Path(tempfile.mkdtemp(prefix="scans_"))
    scans = make_fixtures(out)

    from app.services.doc_parse import structure
    from app.services.doc_parse.engine import parse_file

    _block_sockets()

    expected = recalled = right = wrong = wrong_flagged = 0
    bad_total = bad_handled = cases = 0
    detail = []

    for path in scans:
        truth = json.loads(path.with_suffix(".json").read_text())

        if truth["kind"] != "transcript":
            continue

        cases += 1
        result = structure.structure_transcript(parse_file(path))

        if truth["expect"] == "unreadable":
            bad_total += 1
            handled = result.outcome == "unclear" or all(r.needs_review for r in result.rows)
            bad_handled += handled
            detail.append((path.name, "bad", result.outcome, handled))
            continue

        if result.outcome == "unclear":
            expected += len(truth["rows"])
            wrong += len(truth["rows"])
            wrong_flagged += len(truth["rows"])  # asking for a rescan is a flag
            detail.append((path.name, "readable but rejected", result.outcome, False))
            continue

        for item in truth["rows"]:
            expected += 1
            row = _match(item["course"], result.rows)

            if row is None:
                wrong += 1
                wrong_flagged += 0
                continue

            recalled += 1

            if row.grade == item["grade"]:
                right += 1
            else:
                print(f"  {path.name}: {item['course']} truth={item['grade']} got={row.grade} flagged={row.needs_review}", file=sys.stderr)
                wrong += 1
                wrong_flagged += bool(row.needs_review)

        detail.append((path.name, truth["profile"], result.outcome, True))

    for name, kind, outcome, _ok in detail:
        print(f"{name}: {kind} -> {outcome}", file=sys.stderr)

    metrics = {
        "grade_accuracy": round(right / expected, 4) if expected else 0.0,
        "course_recall": round(recalled / expected, 4) if expected else 0.0,
        "low_confidence_flagged": round(wrong_flagged / wrong, 4) if wrong else 1.0,
        "bad_scans_handled": f"{bad_handled}/{bad_total}",
        "network_calls": network_calls,
        "cases": cases,
    }
    metrics["bad_scans_handled"] = round(bad_handled / bad_total, 4) if bad_total else 1.0

    print("METRICS " + json.dumps(metrics))


if __name__ == "__main__":
    main()
