"""
Index existing chat turns, conversation summaries and CONFIRMED facts into vector memory.

  python -m scripts.backfill_memory --dry-run      counts only; writes nothing
  python -m scripts.backfill_memory                index everyone, one student per transaction
  python -m scripts.backfill_memory --reset        ignore the checkpoint and start over

Safe to re-run and to stop: chunks are keyed by a content hash, so a repeat adds nothing
(and matches what the live path writes), and a checkpoint file remembers the last student
finished, so a restart resumes after them. Each student is handled inside `student_scope`
(row-level security) in its own transaction; a failure for one student is counted and the
run moves on. Paused students are skipped, and the student's retention window is honoured.

Privacy: prints counts and student ids only, never message, summary or fact text.
Rule 5: do not point this at the production database. Use the dev database or a copy.
Embedding is left to the worker (`python -m scripts.run_worker`), as on the live path.
"""

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlalchemy import select

from app.memory import service as memory_service
from app.memory import store
from app.services import job_queue, safety

log = logging.getLogger("backfill_memory")
CHECKPOINT = BACKEND / ".backfill_memory.checkpoint.json"
COUNT_KEYS = ("students", "paused", "failed", "turns", "summaries", "facts", "too_old")


@dataclass
class StudentItems:
    turns: list[dict] = field(default_factory=list)      # conversation_id, first_id, last_id, text, at
    summaries: list[dict] = field(default_factory=list)  # conversation_id, text, at
    facts: list[dict] = field(default_factory=list)      # fact_id, text, at


async def list_student_ids(factory, after: str | None) -> list[str]:
    from app.db.models import Student

    async with factory() as db:
        query = select(Student.id).order_by(Student.id)
        if after:
            query = query.where(Student.id > after)
        return list((await db.scalars(query)).all())


def pair_turns(messages: list) -> list[tuple]:
    """(user message, the assistant reply right after it), per conversation order. A question with no reply yet is skipped."""
    pairs, pending = [], None

    for message in messages:
        if message.role == "user":
            pending = message
        elif message.role == "assistant" and pending is not None:
            pairs.append((pending, message))
            pending = None

    return pairs


async def load_student_items(db, student_id: str) -> StudentItems:
    """Read one student's raw history. Every query filters by the student id."""
    from app.db.models import Conversation, Message, StudentFact
    from app.services.student_service import ALL_CATEGORIES

    items = StudentItems()
    conversations = (await db.scalars(select(Conversation).where(
        Conversation.student_id == student_id, Conversation.deleted_at.is_(None)).order_by(Conversation.created_at))).all()

    for conversation in conversations:
        messages = (await db.scalars(select(Message).where(
            Message.student_id == student_id, Message.conversation_id == conversation.id).order_by(Message.id))).all()

        for user, reply in pair_turns(list(messages)):
            items.turns.append({"conversation_id": conversation.id, "first_id": user.id, "last_id": reply.id,
                                "question": user.content, "reply": reply.content, "at": _aware(reply.created_at)})

        if (conversation.summary or "").strip():
            care = any(safety.needs_care(m.content or "") for m in messages if m.role == "user")
            items.summaries.append({"conversation_id": conversation.id, "text": conversation.summary, "at": _aware(conversation.updated_at), "care": care})

    facts = (await db.scalars(select(StudentFact).where(
        StudentFact.student_id == student_id, StudentFact.status == "confirmed").order_by(StudentFact.id))).all()

    for fact in facts:
        label = ALL_CATEGORIES.get(fact.category, fact.category)
        items.facts.append({"fact_id": fact.id, "label": label, "value": fact.value, "at": _aware(fact.updated_at or fact.created_at)})

    return items


def _aware(value: datetime | None) -> datetime:
    value = value or datetime.now(UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def load_checkpoint(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return {"last_student_id": data.get("last_student_id"), "counts": {k: int(data.get("counts", {}).get(k, 0)) for k in COUNT_KEYS}}
    except (OSError, ValueError):
        return {"last_student_id": None, "counts": dict.fromkeys(COUNT_KEYS, 0)}


def save_checkpoint(path: Path, state: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(path)


async def backfill_student(factory, student_id: str, *, dry_run: bool) -> dict:
    """One student, one transaction. Returns counts only."""
    counts = dict.fromkeys(COUNT_KEYS, 0)

    async with store.student_scope(factory, student_id) as db:
        if not await store.memory_enabled(db, student_id):
            counts["paused"] = 1
            return counts

        items = await load_student_items(db, student_id)
        days = await memory_service._retention_days(db, student_id)
        cutoff = datetime.now(UTC) - timedelta(days=days) if days else None
        wrote = False
        # Same flags as the live path (index_turn sensitive=care, index_summary sensitive=hard).
        care_conversations = {t["conversation_id"] for t in items.turns if safety.needs_care(t["question"] or "")}

        for turn in items.turns:
            if cutoff and turn["at"] < cutoff:
                counts["too_old"] += 1
                continue

            counts["turns"] += 1
            if not dry_run:
                wrote |= await store.add_turn(db, student_id, turn["conversation_id"], turn["first_id"], turn["last_id"],
                                              memory_service.turn_text(turn["question"], turn["reply"]), turn["at"],
                                              sensitive=safety.needs_care(turn["question"] or "")) is not None

        for summary in items.summaries:
            counts["summaries"] += 1
            if not dry_run:
                wrote |= await store.add_summary(db, student_id, summary["conversation_id"], summary["text"], summary["at"],
                                                 sensitive=bool(summary.get("care")) or summary["conversation_id"] in care_conversations) is not None

        for fact in items.facts:
            counts["facts"] += 1
            if not dry_run:
                wrote |= await store.upsert_fact(db, student_id, fact["fact_id"], memory_service.fact_text(fact["label"], fact["value"]), fact["at"]) is not None

        if wrote:
            await job_queue.enqueue(db, memory_service.EMBED_KIND, student_id)

    counts["students"] = 1
    return counts


async def run(factory, *, dry_run: bool = False, checkpoint: Path = CHECKPOINT, reset: bool = False, say=print) -> dict:
    state = {"last_student_id": None, "counts": dict.fromkeys(COUNT_KEYS, 0)} if reset or dry_run else load_checkpoint(checkpoint)
    ids = await list_student_ids(factory, state["last_student_id"])
    say(f"{'dry run: ' if dry_run else ''}{len(ids)} students to go" + (f" (resuming after {state['last_student_id']})" if state["last_student_id"] else ""))

    blocked = False

    for student_id in ids:
        try:
            counts = await backfill_student(factory, student_id, dry_run=dry_run)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # class name only: the message can hold SQL parameters with text  # noqa: BLE001
            log.warning("backfill failed for a student: id=%s error=%s", student_id, type(exc).__name__)
            counts = {**dict.fromkeys(COUNT_KEYS, 0), "failed": 1}

        for key, value in counts.items():
            state["counts"][key] += value

        # The checkpoint stops advancing at the first failure, so the next run retries that student.
        if counts["failed"]:
            blocked = True
        elif not dry_run and not blocked:
            state["last_student_id"] = student_id
            save_checkpoint(checkpoint, state)

    if not dry_run:
        job_queue.wake()

    say(" ".join(f"{k}={v}" for k, v in state["counts"].items()))
    return state["counts"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="count what would be indexed; write nothing")
    parser.add_argument("--reset", action="store_true", help="ignore the checkpoint and start from the first student")
    parser.add_argument("--checkpoint", type=Path, default=CHECKPOINT)
    args = parser.parse_args()

    from app.core.database import AsyncSessionLocal

    asyncio.run(run(AsyncSessionLocal, dry_run=args.dry_run, checkpoint=args.checkpoint, reset=args.reset))


if __name__ == "__main__":
    main()
