"""
Threshold escalation: when a student has had enough care turns (or one crisis turn), school staff
get an in-app notice to check in. Ships OFF (`settings.CRISIS_ESCALATION_ENABLED`).

Privacy: only the student id, timestamps and state are stored or logged. A notice never holds chat
text, a summary, the reason, a count or which pattern fired. Staff see nothing before the threshold.

Episode: starts at the first notice; ends after D days with no care turn, or when staff acknowledge.
Counting only uses care turns at or after the time escalation was last switched on, and after the
last acknowledgement, so a new episode starts from zero.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.core import config
from app.core.database import AsyncSessionLocal

logger = logging.getLogger(__name__)

NOTICE_TEXT = "Please check in with this student."


class SqlStore:
    """The few queries escalation needs. Every one filters by student id (or is the single state row)."""

    async def state(self) -> tuple[bool, datetime | None] | None:
        async with AsyncSessionLocal() as db:
            row = (await db.execute(text("SELECT enabled, enabled_at FROM crisis_escalation_state WHERE id = 1"))).first()
        return (row[0], row[1]) if row else None

    async def set_state(self, enabled: bool, at: datetime | None) -> None:
        async with AsyncSessionLocal() as db:
            await db.execute(
                text(
                    "INSERT INTO crisis_escalation_state (id, enabled, enabled_at) VALUES (1, :e, :at) "
                    "ON CONFLICT (id) DO UPDATE SET enabled = :e, enabled_at = COALESCE(:at, crisis_escalation_state.enabled_at)"
                ),
                {"e": enabled, "at": at},
            )
            await db.commit()

    async def add_care_turn(self, student_id: str, at: datetime) -> None:
        async with AsyncSessionLocal() as db:
            await db.execute(text("INSERT INTO care_turn_log (student_id, created_at) VALUES (:s, :at)"), {"s": student_id, "at": at})
            await db.commit()

    async def last_care_turn(self, student_id: str) -> datetime | None:
        async with AsyncSessionLocal() as db:
            return (await db.execute(text("SELECT max(created_at) FROM care_turn_log WHERE student_id = :s"), {"s": student_id})).scalar()

    async def count_care_turns(self, student_id: str, since: datetime) -> int:
        async with AsyncSessionLocal() as db:
            return (
                await db.execute(
                    text("SELECT count(*) FROM care_turn_log WHERE student_id = :s AND created_at >= :since"),
                    {"s": student_id, "since": since},
                )
            ).scalar_one()

    async def has_open_notice(self, student_id: str) -> bool:
        async with AsyncSessionLocal() as db:
            return (
                await db.execute(
                    text("SELECT 1 FROM check_in_notices WHERE student_id = :s AND acknowledged_at IS NULL LIMIT 1"), {"s": student_id}
                )
            ).first() is not None

    async def last_acknowledged(self, student_id: str) -> datetime | None:
        async with AsyncSessionLocal() as db:
            return (
                await db.execute(text("SELECT max(acknowledged_at) FROM check_in_notices WHERE student_id = :s"), {"s": student_id})
            ).scalar()

    async def close_open_notices(self, student_id: str, at: datetime) -> None:
        """A stale open notice (its episode went quiet) is closed so the new episode's notice can exist."""

        async with AsyncSessionLocal() as db:
            await db.execute(
                text("UPDATE check_in_notices SET acknowledged_at = :at WHERE student_id = :s AND acknowledged_at IS NULL"),
                {"s": student_id, "at": at},
            )
            await db.commit()

    async def create_notice(self, student_id: str, at: datetime) -> bool:
        """False when another turn already opened one (the unique index allows one open notice per student)."""

        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    text(
                        "INSERT INTO check_in_notices (student_id, created_at) VALUES (:s, :at) "
                        "ON CONFLICT (student_id) WHERE acknowledged_at IS NULL DO NOTHING RETURNING id"
                    ),
                    {"s": student_id, "at": at},
                )
            ).first()
            await db.commit()
            return row is not None


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def _sync_state(store, enabled: bool, now: datetime) -> datetime | None:
    """Record when the setting was switched on (first sight of True after False or unset); returns that time."""

    state = await store.state()

    if enabled:
        if state is None or not state[0]:
            await store.set_state(True, now)
            return now
        return _aware(state[1]) if state[1] else now

    if state is not None and state[0]:
        await store.set_state(False, None)

    return None


async def record_care_turn(student_id: str, *, crisis: bool, store=None, now: datetime | None = None) -> bool:
    """Count one care turn; True when this turn triggers a staff notice (the caller then tells the student).

    While the setting is off nothing is counted, created or logged (only the on/off state may be noted).
    """

    store = store or SqlStore()
    now = now or datetime.now(UTC)
    enabled_at = await _sync_state(store, bool(config.settings.CRISIS_ESCALATION_ENABLED), now)

    if enabled_at is None:
        return False

    window = timedelta(days=config.settings.ESCALATION_WINDOW_DAYS)
    previous = await store.last_care_turn(student_id)
    await store.add_care_turn(student_id, now)

    # Same episode: an open notice and care turns that haven't gone quiet for D days.
    if await store.has_open_notice(student_id) and previous is not None and now - _aware(previous) < window:
        return False

    since = max(enabled_at, now - window)
    acknowledged = await store.last_acknowledged(student_id)

    if acknowledged is not None:
        since = max(since, _aware(acknowledged))

    if not crisis and await store.count_care_turns(student_id, since) < config.settings.ESCALATION_CARE_TURNS:
        return False

    await store.close_open_notices(student_id, now)

    if not await store.create_notice(student_id, now):
        return False

    logger.info("crisis escalation: student=%s time=%s", student_id, now.isoformat())
    return True


async def list_check_ins() -> list[dict]:
    """Open notices for staff: name, id, time and the fixed text. Nothing from the chat, ever."""

    if not config.settings.CRISIS_ESCALATION_ENABLED:
        return []

    from app.db.models import StudentAuthIdentity, StudentProfileMemory
    from app.services.student_service import display_name

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("SELECT id, student_id, created_at FROM check_in_notices WHERE acknowledged_at IS NULL ORDER BY created_at"))).all()
        names: dict[str, str] = {}

        for student_id in {row[1] for row in rows}:
            profile = (await db.scalar(select(StudentProfileMemory.profile_json).where(StudentProfileMemory.student_id == student_id))) or {}
            email = await db.scalar(select(StudentAuthIdentity.email).where(StudentAuthIdentity.student_id == student_id).limit(1))
            names[student_id] = display_name(profile) or (email or "").split("@")[0]

    return [
        {"id": row[0], "student_id": row[1], "student_name": names[row[1]], "created_at": row[2].isoformat(), "text": NOTICE_TEXT}
        for row in rows
    ]


async def acknowledge(notice_id: int) -> dict | None:
    """Ends the episode. None when there is no such open notice."""

    now = datetime.now(UTC)

    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(
                text("UPDATE check_in_notices SET acknowledged_at = :at WHERE id = :i AND acknowledged_at IS NULL RETURNING id"),
                {"at": now, "i": notice_id},
            )
        ).first()
        await db.commit()

    return {"id": row[0], "acknowledged_at": now.isoformat()} if row else None
