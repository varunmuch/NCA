"""
Per-student memory store on pgvector: records conversation turns, summaries and
confirmed facts as searchable chunks, keeps their history, and retrieves with
hybrid (vector + full-text) search.

Isolation, two walls:
  1. Every query names the student (SQL parameter or function argument).
  2. Row-level security: `student_scope` sets app.student_id for the transaction, and
     the database refuses to show or write any other student's rows. This only works
     when the app connects as a normal role (backend/db/memory_store/roles.sql); a
     superuser or table owner skips RLS.

Always use `student_scope`. It opens ONE transaction and sets the student with
set_config(..., true), which is transaction-local, so a pooled connection can never
carry one student's identity into another request.
"""

import hashlib
import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.types import Text


def vec_literal(values: Sequence[float] | None) -> str | None:
    return None if values is None else "[" + ",".join(f"{v:.7g}" for v in values) + "]"


def chunk_hash(source_type: str, source_ids: Sequence, content: str) -> bytes:
    """Same source and same text give the same hash, so re-indexing is idempotent."""
    return hashlib.sha256("|".join([source_type, *(str(i) for i in source_ids), content]).encode()).digest()


@dataclass(frozen=True)
class Hit:
    id: int
    source_type: str
    conversation_id: str | None
    first_message_id: int | None
    last_message_id: int | None
    content: str
    occurred_at: datetime
    similarity: float | None
    vec_rank: int | None
    txt_rank: int | None
    score: float
    sensitive: bool = False  # set by search(); true for a hard-moment turn or a summary of such a chat


@asynccontextmanager
async def student_scope(factory: async_sessionmaker[AsyncSession], student_id: str) -> AsyncIterator[AsyncSession]:
    """One transaction, with row-level security scoped to this student."""
    async with factory() as db, db.begin():
        await db.execute(text("SELECT set_config('app.student_id', :sid, true)"), {"sid": student_id})
        yield db


async def _event(db: AsyncSession, student_id: str, chunk_id: int | None, event: str, detail: dict | None = None) -> None:
    await db.execute(
        text("INSERT INTO memory_events (student_id, chunk_id, event, detail) VALUES (:s, :c, :e, CAST(:d AS jsonb))"),
        {"s": student_id, "c": chunk_id, "e": event, "d": json.dumps(detail or {})},
    )


# ------------------------------------------------------------------ settings

async def memory_enabled(db: AsyncSession, student_id: str) -> bool:
    row = (await db.execute(text("SELECT enabled FROM memory_settings WHERE student_id = :s"), {"s": student_id})).first()
    return True if row is None else bool(row[0])


async def set_enabled(db: AsyncSession, student_id: str, enabled: bool) -> None:
    await db.execute(text("""
        INSERT INTO memory_settings (student_id, enabled) VALUES (:s, :e)
        ON CONFLICT (student_id) DO UPDATE SET enabled = :e, updated_at = now()"""), {"s": student_id, "e": enabled})
    await _event(db, student_id, None, "resumed" if enabled else "paused")


async def get_retention(db: AsyncSession, student_id: str) -> int | None:
    row = (await db.execute(text("SELECT retention_days FROM memory_settings WHERE student_id = :s"), {"s": student_id})).first()
    return row[0] if row else None


async def set_retention(db: AsyncSession, student_id: str, days: int | None) -> None:
    await db.execute(text("""
        INSERT INTO memory_settings (student_id, retention_days) VALUES (:s, :d)
        ON CONFLICT (student_id) DO UPDATE SET retention_days = :d, updated_at = now()"""), {"s": student_id, "d": days})


# ------------------------------------------------------------------- writing

async def _insert(db: AsyncSession, student_id: str, source_type: str, content: str, occurred_at: datetime, *,
                  hash_ids: Sequence, conversation_id: str | None = None, first_message_id: int | None = None,
                  last_message_id: int | None = None, fact_id: int | None = None, importance: float = 0.5,
                  pinned: bool = False, metadata: dict | None = None, sensitive: bool = False) -> int | None:
    """Insert one chunk. Returns its id (the existing one if already indexed), or None when memory is paused."""
    if not await memory_enabled(db, student_id):
        return None

    params = {"s": student_id, "t": source_type, "c": conversation_id, "fm": first_message_id, "lm": last_message_id,
              "f": fact_id, "content": content.strip(), "h": chunk_hash(source_type, hash_ids, content.strip()),
              "imp": importance, "pin": pinned, "at": occurred_at, "meta": json.dumps(metadata or {}),
              "sens": sensitive}
    row = (await db.execute(text("""
        INSERT INTO memory_chunks (student_id, source_type, conversation_id, first_message_id, last_message_id, fact_id,
                                   content, content_hash, importance, pinned, occurred_at, metadata, sensitive)
        VALUES (:s, :t, :c, :fm, :lm, :f, :content, :h, :imp, :pin, :at, CAST(:meta AS jsonb), :sens)
        ON CONFLICT (student_id, source_type, content_hash) WHERE status = 'active' DO NOTHING
        RETURNING id"""), params)).first()

    if row:
        await _event(db, student_id, row[0], "created", {"source": source_type})
        return row[0]

    if sensitive:
        # Already indexed (say, by an earlier backfill that didn't know): the flag is only ever raised, never cleared.
        await db.execute(text("""
            UPDATE memory_chunks SET sensitive = true
            WHERE student_id = :s AND source_type = :t AND content_hash = :h AND status = 'active' AND NOT sensitive"""), params)

    existing = (await db.execute(text("""
        SELECT id FROM memory_chunks WHERE student_id = :s AND source_type = :t AND content_hash = :h AND status = 'active'"""), params)).first()
    return existing[0] if existing else None


@dataclass(frozen=True)
class Tombstones:
    """What the student asked to forget: SOURCE ids only (never text), and a forget-all cutoff."""
    message_ids: frozenset = frozenset()
    summary_conversations: frozenset = frozenset()
    fact_ids: frozenset = frozenset()
    all_before: datetime | None = None

    def blocks_turn(self, first_message_id: int, last_message_id: int, occurred_at: datetime) -> bool:
        return bool({first_message_id, last_message_id} & self.message_ids) or self._old(occurred_at)

    def blocks_summary(self, conversation_id: str, occurred_at: datetime) -> bool:
        return conversation_id in self.summary_conversations or self._old(occurred_at)

    def blocks_fact(self, fact_id: int, occurred_at: datetime) -> bool:
        return fact_id in self.fact_ids or self._old(occurred_at)

    def _old(self, occurred_at: datetime) -> bool:
        return self.all_before is not None and _aware(occurred_at) <= self.all_before


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def tombstones(db: AsyncSession, student_id: str) -> Tombstones:
    """Read this student's 'forgotten' events. Indexing (live and backfill) skips whatever they name."""
    rows = (await db.execute(text("SELECT detail FROM memory_events WHERE student_id = :s AND event = 'forgotten'"), {"s": student_id})).all()
    messages, conversations, facts, cutoff = set(), set(), set(), None

    for (detail,) in rows:
        detail = detail if isinstance(detail, dict) else json.loads(detail or "{}")
        kind = detail.get("source_type")

        if kind == "turn":
            messages.update(i for i in (detail.get("first_message_id"), detail.get("last_message_id")) if i is not None)
        elif kind == "summary" and detail.get("conversation_id"):
            conversations.add(detail["conversation_id"])
        elif kind == "fact" and detail.get("fact_id") is not None:
            facts.add(detail["fact_id"])

        if detail.get("all_before"):
            at = _aware(datetime.fromisoformat(detail["all_before"]))
            cutoff = at if cutoff is None or at > cutoff else cutoff

    return Tombstones(frozenset(messages), frozenset(conversations), frozenset(facts), cutoff)


async def add_turn(db: AsyncSession, student_id: str, conversation_id: str, first_message_id: int, last_message_id: int,
                   content: str, occurred_at: datetime, importance: float = 0.5, metadata: dict | None = None,
                   sensitive: bool = False) -> int | None:
    """One question-and-answer exchange (or any run of messages), embedded later by the worker."""
    if (await tombstones(db, student_id)).blocks_turn(first_message_id, last_message_id, occurred_at):
        return None  # the student asked to forget it
    return await _insert(db, student_id, "turn", content, occurred_at, hash_ids=(conversation_id, first_message_id, last_message_id),
                         conversation_id=conversation_id, first_message_id=first_message_id, last_message_id=last_message_id,
                         importance=importance, metadata=metadata, sensitive=sensitive)


async def _mark_superseded(db: AsyncSession, student_id: str, rows: Sequence, new_id: int) -> list[int]:
    ids = [r[0] for r in rows]
    for old_id in ids:
        await _event(db, student_id, old_id, "superseded", {"by": new_id})
    return ids


async def add_summary(db: AsyncSession, student_id: str, conversation_id: str, content: str, occurred_at: datetime,
                      sensitive: bool = False) -> int | None:
    """A conversation's rolling summary. The previous summary becomes history, not search."""
    if (await tombstones(db, student_id)).blocks_summary(conversation_id, occurred_at):
        return None
    new_id = await _insert(db, student_id, "summary", content, occurred_at, hash_ids=(conversation_id,),
                           conversation_id=conversation_id, importance=0.6, sensitive=sensitive)
    if new_id is not None:
        rows = (await db.execute(text("""
            UPDATE memory_chunks SET status = 'superseded', superseded_by = :new
            WHERE student_id = :s AND status = 'active' AND id <> :new
              AND source_type = 'summary' AND conversation_id = :c RETURNING id"""),
            {"s": student_id, "new": new_id, "c": conversation_id})).all()
        await _mark_superseded(db, student_id, rows, new_id)
    return new_id


async def upsert_fact(db: AsyncSession, student_id: str, fact_id: int, content: str, occurred_at: datetime) -> int | None:
    """Index a CONFIRMED fact. If its value changed, the old value stays as history."""
    if (await tombstones(db, student_id)).blocks_fact(fact_id, occurred_at):
        return None
    new_id = await _insert(db, student_id, "fact", content, occurred_at, hash_ids=(fact_id,), fact_id=fact_id, importance=0.8)
    if new_id is not None:
        rows = (await db.execute(text("""
            UPDATE memory_chunks SET status = 'superseded', superseded_by = :new
            WHERE student_id = :s AND status = 'active' AND id <> :new AND fact_id = :f RETURNING id"""),
            {"s": student_id, "new": new_id, "f": fact_id})).all()
        await _mark_superseded(db, student_id, rows, new_id)
    return new_id


async def retire_fact(db: AsyncSession, student_id: str, fact_id: int) -> int:
    """A fact the student rejected or removed: keep the row as history, stop retrieving it."""
    rows = (await db.execute(text("""
        UPDATE memory_chunks SET status = 'superseded'
        WHERE student_id = :s AND fact_id = :f AND status = 'active' RETURNING id"""), {"s": student_id, "f": fact_id})).all()
    for (chunk_id,) in rows:
        await _event(db, student_id, chunk_id, "superseded", {"by": None})
    return len(rows)


# ---------------------------------------------------------------- embeddings

async def pending_embeddings(db: AsyncSession, student_id: str, limit: int = 32) -> list[tuple[int, str]]:
    """This student's chunks waiting for a vector. Run inside student_scope: the worker handles one student per job."""
    rows = (await db.execute(text("""
        SELECT id, content FROM memory_chunks WHERE student_id = :s AND embedding IS NULL AND status = 'active'
        ORDER BY id LIMIT :n FOR UPDATE SKIP LOCKED"""), {"s": student_id, "n": limit})).all()
    return [(r[0], r[1]) for r in rows]


async def set_embedding(db: AsyncSession, student_id: str, chunk_id: int, vector: Sequence[float], model: str) -> None:
    await db.execute(text("UPDATE memory_chunks SET embedding = CAST(:v AS vector), embedding_model = :m WHERE id = :id AND student_id = :s"),
                     {"v": vec_literal(vector), "m": model, "id": chunk_id, "s": student_id})
    await _event(db, student_id, chunk_id, "embedded", {"model": model})


# ----------------------------------------------------------------- retrieval

_SEARCH = text("""
    SELECT * FROM search_memory(:s, CAST(:q AS vector), :text, :model, :k, :pool, :hl, :conv, :floor, :types)
""").bindparams(bindparam("types", type_=ARRAY(Text)))


async def search(db: AsyncSession, student_id: str, query_vector: Sequence[float] | None, query_text: str, model: str, *,
                 k: int = 6, pool: int = 30, half_life_days: float = 60, conversation_id: str | None = None,
                 recent_floor_message_id: int | None = None, types: list[str] | None = None) -> list[Hit]:
    """
    Hybrid search over THIS student's memory. Pass the id of the first message of the
    turn in progress as `recent_floor_message_id` (with `conversation_id`) to skip turns
    that are already in the prompt. With no vector (embedder down) it falls back to text.
    """
    if not await memory_enabled(db, student_id):
        return []
    rows = (await db.execute(_SEARCH, {"s": student_id, "q": vec_literal(query_vector), "text": query_text, "model": model, "k": k,
                                       "pool": pool, "hl": half_life_days, "conv": conversation_id, "floor": recent_floor_message_id,
                                       "types": types})).all()
    hits = [Hit(*row) for row in rows]
    if not hits:
        return hits
    flagged = {r[0] for r in (await db.execute(
        text("SELECT id FROM memory_chunks WHERE student_id = :s AND sensitive AND id = ANY(CAST(:ids AS bigint[]))"),
        {"s": student_id, "ids": [h.id for h in hits]})).all()}
    return [replace(h, sensitive=h.id in flagged) for h in hits]


async def search_knowledge(db: AsyncSession, query_vector: Sequence[float] | None, query_text: str, model: str, *,
                           k: int = 6, corpora: list[str] | None = None) -> list[dict]:
    stmt = text("SELECT * FROM search_knowledge(CAST(:q AS vector), :text, :model, :k, :corpora)").bindparams(bindparam("corpora", type_=ARRAY(Text)))
    result = await db.execute(stmt, {"q": vec_literal(query_vector), "text": query_text, "model": model, "k": k, "corpora": corpora})
    return [dict(row._mapping) for row in result]


async def record_retrieval(db: AsyncSession, student_id: str, message_id: int, corpus: str, hits: Sequence, used_ids: Sequence[int] = ()) -> None:
    """Log which chunks were retrieved for an answer, and which the answer actually used. No text."""
    if hits:
        await db.execute(text("""
            INSERT INTO memory_retrievals (student_id, message_id, corpus, chunk_id, rank, score, used)
            VALUES (:s, :m, :c, :id, :r, :score, :used)"""),
            [{"s": student_id, "m": message_id, "c": corpus, "id": h.id if hasattr(h, "id") else h["id"], "r": i,
              "score": h.score if hasattr(h, "score") else h["score"], "used": (h.id if hasattr(h, "id") else h["id"]) in set(used_ids)}
             for i, h in enumerate(hits, 1)])


# ------------------------------------------------------- history and control

# history and export use the same rule as sweep_expired_memory(): expired or past the student's retention window,
# unless pinned. The sweep deletes on a schedule; until it runs, these must not show such chunks.
async def history(db: AsyncSession, student_id: str, limit: int = 50, before: datetime | None = None, include_superseded: bool = True,
                  before_id: int | None = None) -> list[dict]:
    """Newest first. Page with the (occurred_at, id) of the last row: ties on occurred_at are split by id, so none is skipped."""
    rows = (await db.execute(text("""
        SELECT id, source_type, status, conversation_id, content, occurred_at, superseded_by, pinned
        FROM memory_chunks
        WHERE student_id = :s AND (:inc OR status = 'active') AND (CAST(:before AS timestamptz) IS NULL OR occurred_at < :before
               OR (occurred_at = :before AND id < COALESCE(CAST(:before_id AS bigint), 0)))
          AND (pinned OR ((expires_at IS NULL OR expires_at > now()) AND NOT EXISTS (
              SELECT 1 FROM memory_settings ms WHERE ms.student_id = memory_chunks.student_id AND ms.retention_days IS NOT NULL
                AND occurred_at < now() - make_interval(days => ms.retention_days))))
        ORDER BY occurred_at DESC, id DESC LIMIT :n"""), {"s": student_id, "inc": include_superseded, "before": before, "before_id": before_id, "n": limit})).all()
    return [dict(r._mapping) for r in rows]


def _source_detail(row) -> dict:
    """The source ids of a chunk (never its text), so a re-index of the same source can be refused."""
    kind, conversation_id, first, last, fact_id = row
    if kind == "turn":
        return {"source_type": "turn", "conversation_id": conversation_id, "first_message_id": first, "last_message_id": last}
    if kind == "summary":
        return {"source_type": "summary", "conversation_id": conversation_id}
    return {"source_type": "fact", "fact_id": fact_id}


async def drop_reply(db: AsyncSession, student_id: str, conversation_id: str, message_id: int) -> int:
    """A reply the student replaced (Regenerate): its memory and recall log go, so it can't be recalled later.
    Unlike forget(), no tombstone: the question is still there and its new answer is indexed normally."""
    await db.execute(text("DELETE FROM memory_retrievals WHERE student_id = :s AND message_id = :m"), {"s": student_id, "m": message_id})
    rows = (await db.execute(text("""
        DELETE FROM memory_chunks WHERE student_id = :s AND source_type = 'turn' AND conversation_id = :c AND last_message_id = :m
        RETURNING id"""), {"s": student_id, "c": conversation_id, "m": message_id})).all()
    return len(rows)


async def forget(db: AsyncSession, student_id: str, chunk_id: int) -> bool:
    """Delete one chunk for good and remember its source, so backfill and live indexing never bring it back.
    The raw message stays in the chat history; only the memory of it goes."""
    row = (await db.execute(text("""
        DELETE FROM memory_chunks WHERE id = :id AND student_id = :s
        RETURNING source_type, conversation_id, first_message_id, last_message_id, fact_id"""), {"id": chunk_id, "s": student_id})).first()
    if row:
        await _event(db, student_id, chunk_id, "forgotten", _source_detail(row))
    return row is not None


async def forget_all(db: AsyncSession, student_id: str) -> int:
    """Delete everything, and record a cutoff: nothing that existed up to now is ever indexed again."""
    count = (await db.execute(text("WITH d AS (DELETE FROM memory_chunks WHERE student_id = :s RETURNING id) SELECT count(*) FROM d"), {"s": student_id})).scalar_one()
    await _event(db, student_id, None, "forgotten", {"count": count, "all_before": datetime.now(timezone.utc).isoformat()})
    return count


async def sweep_student(db: AsyncSession, student_id: str) -> int:
    """Retention for one student, run as the app role inside student_scope (same rule as sweep_expired_memory(),
    which is owner-only). Removes expired and out-of-window chunks, keeps pinned ones, logs 'expired' per chunk."""
    rows = (await db.execute(text("""
        DELETE FROM memory_chunks c
        WHERE c.student_id = :s AND NOT c.pinned
          AND ((c.expires_at IS NOT NULL AND c.expires_at <= now())
               OR EXISTS (SELECT 1 FROM memory_settings ms WHERE ms.student_id = c.student_id AND ms.retention_days IS NOT NULL
                          AND c.occurred_at < now() - make_interval(days => ms.retention_days)))
        RETURNING c.id"""), {"s": student_id})).all()
    for (chunk_id,) in rows:
        await _event(db, student_id, chunk_id, "expired")
    return len(rows)


async def export_memory(db: AsyncSession, student_id: str) -> list[dict]:
    """Everything stored about this student's memory, without the vectors. For the data-export flow."""
    rows = (await db.execute(text("""
        SELECT id, source_type, status, conversation_id, first_message_id, last_message_id, fact_id, content,
               importance, pinned, occurred_at, created_at, metadata
        FROM memory_chunks WHERE student_id = :s
          AND (pinned OR ((expires_at IS NULL OR expires_at > now()) AND NOT EXISTS (
              SELECT 1 FROM memory_settings ms WHERE ms.student_id = memory_chunks.student_id AND ms.retention_days IS NOT NULL
                AND occurred_at < now() - make_interval(days => ms.retention_days))))
        ORDER BY occurred_at, id"""), {"s": student_id})).all()
    await _event(db, student_id, None, "exported", {"count": len(rows)})
    return [dict(r._mapping) for r in rows]
