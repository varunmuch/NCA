"""
The counselor's side of memory: index after a reply, retrieve before one.

Everything here is best effort and fails closed: a problem with memory (database, embedder,
pgvector) logs a count-only warning and the chat carries on without it. Nothing here may
raise into a reply. Every database call runs inside `store.student_scope`, so row-level
security applies on top of the student id in each query.

Privacy: logs and retrieval records carry ids, counts, scores and exception class names.
Never message, summary, fact or document text (exception messages can hold SQL parameters,
so only the class name is logged).

Memory is on for every student by default. Pause (memory_settings.enabled) is honoured on
write and read by the store; retention is honoured here: nothing older than the student's
retention window is written or retrieved.

CIE_MEMORY=0 switches the whole feature off (the test suite does this by default).
"""

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.core.llm import untrusted_block
from app.memory import store
from app.memory.embedding import get_embedder
from app.services import job_queue

log = logging.getLogger(__name__)

EMBED_KIND = "embed_memory"
QUERY_EMBED_TIMEOUT = 4.0   # seconds; past this the turn uses keyword search instead
WRITE_TIMEOUT = 5.0
MEMORY_TYPES = ["turn", "summary"]  # facts are already in the profile block
MEMORY_HITS = 4
KNOWLEDGE_HITS = 3
MEMORY_BLOCK_CHARS = 2400           # about 600 tokens
STUDENT_CHARS = 380
COUNSELOR_CHARS = 180
KNOWLEDGE_BLOCK_CHARS = 1800
MIN_QUERY_CHARS = 3


def enabled() -> bool:
    return os.getenv("CIE_MEMORY", "1").strip().lower() not in {"0", "off", "false", "no"}


def _factory():
    from app.core.database import AsyncSessionLocal  # imported late: needs the database URL

    return AsyncSessionLocal


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------- texts

def turn_text(question: str, reply: str) -> str:
    return f"Student: {question.strip()[:1500]}\nCounselor: {reply.strip()[:2000]}"


def fact_text(category_label: str, value: str) -> str:
    return f"{category_label}: {value}".strip()


def student_part(chunk_text: str) -> str:
    """Just what the student said, from a turn chunk (the counselor's side is dropped)."""
    head = chunk_text.split("\nCounselor:", 1)[0]
    return head.removeprefix("Student:").strip()


# ------------------------------------------------------------------- write

async def _retention_days(db, student_id: str) -> int | None:
    row = (await db.execute(text("SELECT retention_days FROM memory_settings WHERE student_id = :s"), {"s": student_id})).first()
    return row[0] if row else None


async def _within_retention(db, student_id: str, occurred_at: datetime) -> bool:
    days = await _retention_days(db, student_id)
    return days is None or occurred_at >= _now() - timedelta(days=days)


async def _guarded(kind: str, coro_factory) -> None:
    """Run a write best-effort: never raises, never logs text."""
    if not enabled():
        return
    try:
        await asyncio.wait_for(coro_factory(), timeout=WRITE_TIMEOUT)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning("memory write skipped: kind=%s error=%s", kind, type(exc).__name__)


async def index_turn(student_id: str, conversation_id: str, user_message, assistant_message, *, sensitive: bool = False,
                     factory=None) -> None:
    """Index one question-and-answer exchange after the reply is saved, and queue its embedding.
    `sensitive` marks a crisis or distress turn: kept for tone, recalled only for this student."""
    async def work() -> None:
        occurred_at = _now()
        async with store.student_scope(factory or _factory(), student_id) as db:
            if not await _within_retention(db, student_id, occurred_at):
                return
            chunk_id = await store.add_turn(db, student_id, conversation_id, user_message.id, assistant_message.id,
                                            turn_text(user_message.content, assistant_message.content), occurred_at,
                                            sensitive=sensitive)
            if chunk_id is not None:
                await job_queue.enqueue(db, EMBED_KIND, student_id)
        if chunk_id is not None:
            job_queue.wake()

    await _guarded("turn", work)


async def index_summary(student_id: str, conversation_id: str, summary: str, *, sensitive: bool = False, factory=None) -> None:
    """A refreshed conversation summary replaces the old one (which stays as history)."""
    if not summary.strip():
        return

    async def work() -> None:
        async with store.student_scope(factory or _factory(), student_id) as db:
            chunk_id = await store.add_summary(db, student_id, conversation_id, summary, _now(), sensitive=sensitive)
            if chunk_id is not None:
                await job_queue.enqueue(db, EMBED_KIND, student_id)
        if chunk_id is not None:
            job_queue.wake()

    await _guarded("summary", work)


async def index_fact(student_id: str, fact_id: int, category_label: str, value: str, *, factory=None) -> None:
    """A CONFIRMED fact becomes memory (a changed value keeps the old one as history)."""
    async def work() -> None:
        async with store.student_scope(factory or _factory(), student_id) as db:
            chunk_id = await store.upsert_fact(db, student_id, fact_id, fact_text(category_label, value), _now())
            if chunk_id is not None:
                await job_queue.enqueue(db, EMBED_KIND, student_id)
        if chunk_id is not None:
            job_queue.wake()

    await _guarded("fact", work)


async def retire_fact(student_id: str, fact_id: int, *, factory=None) -> None:
    """A fact that was rejected, un-confirmed or removed stops being retrieved."""
    async def work() -> None:
        async with store.student_scope(factory or _factory(), student_id) as db:
            await store.retire_fact(db, student_id, fact_id)

    await _guarded("retire", work)


# -------------------------------------------------------------------- read

@dataclass
class Recall:
    """What retrieval found. `memory_text` and `knowledge_text` go in the prompt; the rest is ids and scores."""
    memory_text: str = ""
    knowledge_text: str = ""
    student_text: str = ""  # only what the student said, for grounding
    memory: list[dict] = field(default_factory=list)      # {"id", "score"} of hits shown
    knowledge: list[dict] = field(default_factory=list)
    keyword_only: bool = False

    def as_context(self) -> dict:
        return {"memory_text": self.memory_text, "knowledge_text": self.knowledge_text, "memory_student_text": self.student_text,
                "memory_recall": {"memory": self.memory, "knowledge": self.knowledge, "keyword_only": self.keyword_only}}


def _clip(value: str, limit: int) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1].rsplit(" ", 1)[0] + "..."


SENSITIVE_NOTE = "use for tone and care only; do not bring up unless the student does"
# The rule itself is stated in the trusted section header (context_service); this label inside the
# untrusted block is only a marker. Any copy of it in ordinary content is defused so it can't be faked.
HARD_HEADER = "Earlier hard moments"
_HEADER_RE = re.compile(r"earlier\s+hard\s+moments", re.IGNORECASE)


def _defuse(text: str) -> str:
    return _HEADER_RE.sub("Earlier hard-moments", text)


def _memory_lines(hits) -> tuple[list[str], list[str], list]:
    """Ordinary hits first, then hard-moment hits under their own note. The student's words from a
    hard moment are never added to `student_lines` (what grounding may treat as recalled)."""
    lines, student_lines, shown, used = [], [], [], 0
    sensitive_lines: list[str] = []
    header = f"{HARD_HEADER} ({SENSITIVE_NOTE}):"
    ordered = [h for h in hits if not getattr(h, "sensitive", False)] + [h for h in hits if getattr(h, "sensitive", False)]

    for hit in ordered:
        hard = bool(getattr(hit, "sensitive", False))
        if hard:
            line = _defuse(f"- {hit.occurred_at:%b %d, %Y}, {_clip(student_part(hit.content) if hit.source_type == 'turn' else hit.content, STUDENT_CHARS)}")
            if not sensitive_lines:
                used += len(header)  # the header line counts against the block
            if used + len(line) > MEMORY_BLOCK_CHARS and (lines or sensitive_lines):
                if not sensitive_lines:
                    used -= len(header)
                break
            used += len(line)
            sensitive_lines.append(line)
            shown.append(hit)
            continue
        if hit.source_type == "turn":
            student = student_part(hit.content)
            counselor = hit.content.split("\nCounselor:", 1)[1] if "\nCounselor:" in hit.content else ""
            line = f"- {hit.occurred_at:%b %d, %Y}, the student said: {_clip(student, STUDENT_CHARS)}"
            if counselor.strip():
                line += f" (the counselor replied: {_clip(counselor, COUNSELOR_CHARS)})"
            student_lines.append(_clip(student, STUDENT_CHARS))  # exactly what the prompt showed
        else:
            line = f"- {hit.occurred_at:%b %d, %Y}, notes from an earlier chat: {_clip(hit.content, STUDENT_CHARS + COUNSELOR_CHARS)}"

        line = _defuse(line)
        if used + len(line) > MEMORY_BLOCK_CHARS and lines:
            break

        used += len(line)
        lines.append(line)
        shown.append(hit)

    if sensitive_lines:
        lines.append(header)
        lines.extend(sensitive_lines)

    return lines, student_lines, shown


def _knowledge_lines(rows) -> tuple[list[str], list[dict]]:
    lines, shown, used = [], [], 0

    for row in rows:
        source = " ".join(part for part in (str(row.get("source") or ""), f"as of {row['as_of']}" if row.get("as_of") else "") if part)
        line = f"- {row['title']} ({source}): {_clip(row['content'], 400)}"

        if used + len(line) > KNOWLEDGE_BLOCK_CHARS and lines:
            break

        used += len(line)
        lines.append(line)
        shown.append(row)

    return lines, shown


async def _query_vector(query: str, embedder) -> list[float] | None:
    try:
        vectors = await asyncio.wait_for(embedder.embed([query]), timeout=QUERY_EMBED_TIMEOUT)
        return vectors[0]
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning("memory query embedding unavailable: error=%s; using keyword search", type(exc).__name__)
        return None


async def recall(student_id: str, conversation_id: str | None, query: str, floor_message_id: int | None, *,
                 factory=None, embedder=None) -> Recall:
    """
    Memories and knowledge for this student's message. `floor_message_id` is the oldest
    message already in the prompt: turns at or after it are skipped. Never raises.
    """
    if not enabled() or len(query.strip()) < MIN_QUERY_CHARS:
        return Recall()

    try:
        try:
            embedder = embedder or get_embedder()
            model = embedder.model
            vector = await _query_vector(query, embedder)
        except Exception as exc:  # misconfigured embedder: keywords only
            log.warning("memory embedder unavailable: error=%s; using keyword search", type(exc).__name__)
            model, vector = "unavailable", None

        async with store.student_scope(factory or _factory(), student_id) as db:
            hits = await store.search(db, student_id, vector, query, model, k=MEMORY_HITS + 2, conversation_id=conversation_id,
                                      recent_floor_message_id=floor_message_id, types=MEMORY_TYPES)
            retention = await _retention_days(db, student_id)
            knowledge = await store.search_knowledge(db, vector, query, model, k=KNOWLEDGE_HITS)

        if retention is not None:
            cutoff = _now() - timedelta(days=retention)
            hits = [h for h in hits if h.occurred_at >= cutoff]

        # The current chat's own summary is already in the prompt.
        hits = [h for h in hits if not (h.source_type == "summary" and conversation_id and h.conversation_id == conversation_id)][:MEMORY_HITS]

        memory_lines, student_lines, shown = _memory_lines(hits)
        knowledge_lines, shown_knowledge = _knowledge_lines(knowledge)

        return Recall(
            memory_text=untrusted_block("student_memory", "\n".join(memory_lines)) if memory_lines else "",
            knowledge_text=untrusted_block("reference_passages", "\n".join(knowledge_lines)) if knowledge_lines else "",
            student_text="\n".join(student_lines),
            memory=[{"id": h.id, "score": float(h.score)} for h in shown],
            knowledge=[{"id": int(k["id"]), "score": float(k["score"])} for k in shown_knowledge],
            keyword_only=vector is None,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning("memory recall skipped: error=%s", type(exc).__name__)
        return Recall()


async def drop_reply(student_id: str, conversation_id: str, message_id: int, *, factory=None) -> None:
    """Regenerate: the replaced reply leaves memory. Best effort, ids only in logs."""

    async def work() -> None:
        async with store.student_scope(factory or _factory(), student_id) as db:
            await store.drop_reply(db, student_id, conversation_id, message_id)

    await _guarded("drop_reply", work)


async def record_recall(student_id: str, message_id: int, context: dict, *, factory=None) -> None:
    """After the reply: log which chunks fed it (ids, ranks, scores; no text)."""
    info = (context or {}).get("memory_recall") or {}

    if not enabled() or not (info.get("memory") or info.get("knowledge")):
        return

    async def work() -> None:
        async with store.student_scope(factory or _factory(), student_id) as db:
            for corpus in ("memory", "knowledge"):
                hits = info.get(corpus) or []
                # Everything shown in the prompt counts as used; the model cannot say which it leaned on.
                await store.record_retrieval(db, student_id, message_id, corpus, hits, used_ids=[h["id"] for h in hits])

    await _guarded("retrieval", work)
