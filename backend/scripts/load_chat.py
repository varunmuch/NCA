"""
Run N simultaneous chats as throwaway students and report latency and errors.

Same path as the bench and the evals: counselor_service.run_turn_stream with
made-up students (never a real account), deleted afterwards. Messages are
synthetic.

Usage (from backend/, services running, dev or test database):
  .venv/bin/python -m scripts.load_chat --students 5
  .venv/bin/python -m scripts.load_chat --students 8 --json   # last line: METRICS {...}

Refuses to run unless the database name starts with cie_dev or cie_test.
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MESSAGES = [
    "hi",
    "I'm in 10th grade and I have no idea what I want to do",
    "I like art class and I'm pretty good at drawing",
    "maybe something with computers too?",
    "what would I need to study for that?",
    "are there cheaper options than a 4-year college?",
]

PROFILE = {
    "name": "Load Test",
    "preferred_name": "Sam",
    "grade_level": "10th grade",
    "favorite_subjects": ["Art", "Biology"],
    "interests": ["drawing", "video games"],
    "career_status": "exploring",
    "onboarding_completed": True,
}


def database_is_safe(url: str) -> bool:
    name = make_url(url).database or ""
    return name.startswith(("cie_dev", "cie_test"))


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0

    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


def summarize(rows: list[dict], students: int) -> dict:
    totals = [row["total"] for row in rows if row["ok"]]
    return {
        "error_rate": round(sum(1 for row in rows if not row["ok"]) / len(rows), 4) if rows else 1.0,
        "p95_total_seconds": round(pct(totals, 0.95), 3),
        "p50_total_seconds": round(statistics.median(totals), 3) if totals else 0.0,
        "students": students,
        "turns": len(rows),
        "busy_rejections": sum(1 for row in rows if row.get("busy")),
    }


async def one_student(index: int, turns: int, rows: list[dict], created: list[str]) -> None:
    from app.core.llm import BUSY_MESSAGE
    from app.services import counselor_service
    from app.services.memory_service import ensure_student
    from app.services.student_service import save_profile_dict

    student_id = f"load-chat-{uuid4().hex[:12]}"
    created.append(student_id)
    await ensure_student(student_id)
    await save_profile_dict(student_id, PROFILE)
    conversation_id = None

    for number in range(turns):
        text = MESSAGES[(index + number) % len(MESSAGES)]
        started = time.monotonic()
        result = None

        try:
            async for event in counselor_service.run_turn_stream(student_id, conversation_id=conversation_id, text=text):
                if event["event"] in ("done", "error"):
                    result = event
        except Exception:
            result = None

        total = time.monotonic() - started
        ok = bool(result) and result["event"] == "done"
        busy = bool(result) and result["event"] == "error" and BUSY_MESSAGE in json.dumps(result)
        rows.append({"student": index, "turn": number, "total": total, "ok": ok, "busy": busy})

        if result and result.get("conversation_id"):
            conversation_id = result["conversation_id"]

        if not ok:
            print(f"student {index} turn {number}: {'busy' if busy else 'error'}", flush=True)


async def main(args: argparse.Namespace) -> int:
    from app.core.database import DATABASE_URL, AsyncSessionLocal
    from app.db.models import Student

    if not database_is_safe(DATABASE_URL):
        print("Refusing to run: the database name must start with cie_dev or cie_test.")
        return 2

    rows: list[dict] = []
    created: list[str] = []

    try:
        await asyncio.gather(*(one_student(i, args.turns, rows, created) for i in range(args.students)))
    finally:
        async with AsyncSessionLocal() as db:
            for student_id in created:
                await db.execute(delete(Student).where(Student.id == student_id))

            await db.commit()

    metrics = summarize(rows, args.students)
    print(
        f"{metrics['students']} students, {metrics['turns']} turns, error_rate {metrics['error_rate']}, "
        f"p50 {metrics['p50_total_seconds']}s, p95 {metrics['p95_total_seconds']}s, busy {metrics['busy_rejections']}"
    )

    if args.json:
        print("METRICS " + json.dumps(metrics))

    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--students", type=int, default=5)
    parser.add_argument("--turns", type=int, default=3, help="turns per student")
    parser.add_argument("--json", action="store_true", help="print a final METRICS line")
    sys.exit(asyncio.run(main(parser.parse_args())))
