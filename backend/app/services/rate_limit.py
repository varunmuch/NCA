"""
Per-student rate limits (chat, plan generation, uploads) with fixed-window counters.

Why: one student (or a stuck browser tab) must not use up the single GPU or the disk. Each
request adds one to the counter for (student, action, window); past the limit the route
answers 429 with a short, friendly message. The counter is one atomic upsert, so two
requests at once cannot both slip under the limit. Counts only, no text.

Limits come from the environment (CIE_RATE_<ACTION>_MAX and CIE_RATE_<ACTION>_WINDOW, in
seconds), with defaults a real student never reaches.
"""

import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from app.core.security import current_student_id


@dataclass(frozen=True)
class Limit:
    max: int
    window: int  # seconds
    message: str


DEFAULTS = {
    "chat": Limit(30, 300, "You've sent a lot of messages in a short time. Take a short break and try again in a few minutes."),
    "plan": Limit(6, 3600, "You've asked for a lot of plans in a short time. Take a break and try again in a little while."),
    "upload": Limit(10, 3600, "You've uploaded a lot of files in a short time. Take a break and try again in a little while."),
}


def limit_for(action: str) -> Limit:
    base = DEFAULTS[action]
    key = f"CIE_RATE_{action.upper()}"

    def number(suffix: str, default: int) -> int:
        try:
            return max(1, int(os.getenv(f"{key}_{suffix}", "") or default))
        except ValueError:
            return default

    return Limit(number("MAX", base.max), number("WINDOW", base.window), base.message)


def window_start(now: float, window: int) -> float:
    return now - (now % window)


async def _count(factory, student_id: str, action: str, start: float) -> int:
    async with factory() as db, db.begin():
        row = await db.execute(
            text("""INSERT INTO usage_counters (student_id, action, window_start, count)
                    VALUES (:s, :a, to_timestamp(:w), 1)
                    ON CONFLICT (student_id, action, window_start) DO UPDATE SET count = usage_counters.count + 1
                    RETURNING count"""),
            {"s": student_id, "a": action, "w": start},
        )
        used = row.scalar_one()

    return used


async def sweep_old(factory) -> int:
    """Drop counters for windows over a day old. Runs in the worker's daily sweep, never in a chat request."""
    async with factory() as db, db.begin():
        result = await db.execute(text("DELETE FROM usage_counters WHERE window_start < now() - interval '1 day'"))

        return result.rowcount or 0


async def check(student_id: str, action: str, *, factory=None, now: Callable[[], float] = time.time, count=_count) -> None:
    """Count one use of `action`; raise 429 when this student is over the limit for the current window."""

    limit = limit_for(action)
    start = window_start(now(), limit.window)
    used = await count(factory or AsyncSessionLocal, student_id, action, start)

    if used > limit.max:
        retry_after = max(1, int(start + limit.window - now()))
        raise HTTPException(status_code=429, detail=limit.message, headers={"Retry-After": str(retry_after)})


def limited(action: str):
    """Route dependency: `dependencies=[limited("chat")]`. The student comes from the verified session, never the client."""

    async def dependency(student_id: str = Depends(current_student_id)) -> None:
        await check(student_id, action)

    return Depends(dependency)
