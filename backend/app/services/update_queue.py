"""
The update review queue: proposals wait as 'pending' until a school counselor approves them.

Why: a link that moved or a new deadline must not change what students see until a person has
checked it. Student-facing code only calls `approved_since` and `approved_for`; `pending` is
staff-only. An 'add' or 'update' that carries a url must also carry a source and as_of, so an
unsourced fact cannot be approved into view.
"""

import json
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import text

from app.core.database import AsyncSessionLocal

CHANGES = ("add", "update", "changed", "broken")
COLUMNS = "id, source, data_file, target_id, change, entry, evidence, status, created_at, reviewed_at"


def _row(row) -> dict:
    item = dict(row._mapping)

    for key in ("created_at", "reviewed_at"):
        item[key] = item[key].isoformat() if item.get(key) else None

    return item


def validate(change: str, entry: dict) -> None:
    if change not in CHANGES:
        raise ValueError("Unknown change kind.")

    # A "changed" row can patch a url or source that students see, so it needs the same proof.
    carries_link = change == "changed" and any(entry.get(field) for field in ("url", "source"))

    if (change in ("add", "update") or carries_link) and not all(entry.get(field) for field in ("source", "url", "as_of")):
        raise ValueError("Added or updated data needs a source, url and as_of.")


async def propose(source: str, data_file: str, target_id: str, change: str, entry: dict | None = None, evidence: dict | None = None) -> int | None:
    """Queue a proposal as pending. Skips a duplicate of one already pending. Returns the id."""

    entry = entry or {}
    validate(change, entry)

    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(
                text("SELECT id FROM update_proposals WHERE status = 'pending' AND data_file = :f AND target_id = :t AND change = :c"),
                {"f": data_file, "t": target_id, "c": change},
            )
        ).first()

        if existing:
            return None

        row = (
            await db.execute(
                text(
                    "INSERT INTO update_proposals (source, data_file, target_id, change, entry, evidence) "
                    "VALUES (:s, :f, :t, :c, CAST(:e AS jsonb), CAST(:v AS jsonb)) RETURNING id"
                ),
                {"s": source, "f": data_file, "t": target_id, "c": change, "e": json.dumps(entry), "v": json.dumps(evidence or {})},
            )
        ).first()
        await db.commit()

    return row[0]


async def pending() -> list[dict]:
    """Staff only."""

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("SELECT id, source, data_file, target_id, change, entry, evidence, status, created_at, reviewed_at FROM update_proposals WHERE status = 'pending' ORDER BY created_at, id"))).all()

    return [_row(row) for row in rows]


async def review(proposal_id: int, reviewer: str, approve: bool, before=None) -> dict:
    async with AsyncSessionLocal() as db:
        row = (await db.execute(text("SELECT id, source, data_file, target_id, change, entry, evidence, status, created_at, reviewed_at FROM update_proposals WHERE id = :i FOR UPDATE"), {"i": proposal_id})).first()

        if row is None:
            raise HTTPException(status_code=404, detail="Update not found.")

        item = _row(row)

        if item["status"] != "pending":
            raise HTTPException(status_code=409, detail="This update was already reviewed.")

        if approve:
            try:
                validate(item["change"], item["entry"] or {})
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        status = "approved" if approve else "rejected"

        if before is not None:
            # Apply the file change first: if it fails nothing is saved and the review can be retried.
            await before({**item, "status": status})

        await db.execute(
            text("UPDATE update_proposals SET status = :s, reviewed_at = now(), reviewed_by = :r WHERE id = :i"),
            {"s": status, "r": reviewer, "i": proposal_id},
        )
        await db.commit()

    return {**item, "status": status}


async def approved_since(since: datetime | None, data_file: str | None = None) -> list[dict]:
    """What students may see: approved rows only, optionally those reviewed after `since`."""

    sql = "SELECT id, source, data_file, target_id, change, entry, evidence, status, created_at, reviewed_at FROM update_proposals WHERE status = 'approved'"
    params: dict = {}

    if since is not None:
        sql += " AND reviewed_at > :since"
        params["since"] = since

    if data_file:
        sql += " AND data_file = :f"
        params["f"] = data_file

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(sql + " ORDER BY reviewed_at, id"), params)).all()

    return [_row(row) for row in rows]
