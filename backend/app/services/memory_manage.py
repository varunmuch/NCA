"""
What the student can do with their own memory: look at it (with older versions), forget one
thing, forget everything, pause and resume, export.

Every call takes the student id the route resolved from the verified session, runs inside
`store.student_scope` (row-level security) and names that student in every query, so one
student can never see or delete another's chunk. Nothing here is reachable from a staff
route: memory holds chat text, and staff never see chat.

These work even when CIE_MEMORY=0: the student can always look, forget and export.
"""

from datetime import datetime

from fastapi import HTTPException

from app.memory import store
from app.services import sharing

KIND_LABELS = {"turn": "A conversation", "summary": "A chat summary", "fact": "A fact about you"}
MAX_LIMIT = 200


def _factory():
    from app.core.database import AsyncSessionLocal

    return AsyncSessionLocal


def _item(row: dict) -> dict:
    return {
        "id": row["id"],
        "kind": row["source_type"],
        "label": KIND_LABELS.get(row["source_type"], "A memory"),
        "status": row["status"],  # "active" or "superseded" (an older version, kept as history)
        "text": row["content"],
        "occurred_at": row["occurred_at"],
        "conversation_id": row.get("conversation_id"),
        "replaced_by": row.get("superseded_by"),
        "pinned": bool(row.get("pinned")),
    }


def parse_cursor(cursor: "datetime | str | None") -> tuple[datetime | None, int | None]:
    """The page cursor is "<occurred_at>|<id>". A bare timestamp (older clients) still works but may skip ties."""
    if cursor is None or isinstance(cursor, datetime):
        return cursor, None
    stamp, _, raw_id = cursor.partition("|")
    try:
        return datetime.fromisoformat(stamp), (int(raw_id) if raw_id else None)
    except ValueError:
        raise HTTPException(status_code=422, detail="That page marker isn't valid. Please reload the list.") from None


async def list_memory(student_id: str, *, limit: int = 50, before: "datetime | str | None" = None, include_superseded: bool = True, factory=None) -> dict:
    limit = max(1, min(limit, MAX_LIMIT))
    before, before_id = parse_cursor(before)

    async with store.student_scope(factory or _factory(), student_id) as db:
        enabled = await store.memory_enabled(db, student_id)
        rows = await store.history(db, student_id, limit=limit + 1, before=before, include_superseded=include_superseded,
                                   before_id=before_id)

    more = len(rows) > limit
    items = [_item(r) for r in rows[:limit]]
    return {"enabled": enabled, "items": items, "next_before": f"{items[-1]['occurred_at'].isoformat()}|{items[-1]['id']}" if more else None}


async def forget_one(student_id: str, chunk_id: int, *, factory=None) -> dict:
    async with store.student_scope(factory or _factory(), student_id) as db:
        deleted = await store.forget(db, student_id, chunk_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="We couldn't find that memory. It may already be gone.")

    return {"status": "forgotten"}


async def forget_everything(student_id: str, *, factory=None) -> dict:
    async with store.student_scope(factory or _factory(), student_id) as db:
        count = await store.forget_all(db, student_id)

    return {"status": "forgotten", "count": count}


async def set_paused(student_id: str, paused: bool, *, factory=None) -> dict:
    async with store.student_scope(factory or _factory(), student_id) as db:
        await store.set_enabled(db, student_id, not paused)

    return {"enabled": not paused}


async def export_all(student_id: str, *, factory=None) -> dict:
    async with store.student_scope(factory or _factory(), student_id) as db:
        enabled = await store.memory_enabled(db, student_id)
        rows = await store.export_memory(db, student_id)

    return {"enabled": enabled, "count": len(rows), "memories": rows}


async def get_settings(student_id: str, *, factory=None) -> dict:
    """Pause, retention (None = keep until forgotten) and whether staff see confirmed facts."""
    async with store.student_scope(factory or _factory(), student_id) as db:
        enabled = await store.memory_enabled(db, student_id)
        retention = await store.get_retention(db, student_id)

    return {"paused": not enabled, "retention_days": retention,
            "share_facts_with_staff": await sharing.get_sharing(student_id, factory=factory)}


async def set_sharing(student_id: str, share: bool, *, factory=None) -> dict:
    await sharing.set_sharing(student_id, share, factory=factory)
    return await get_settings(student_id, factory=factory)
