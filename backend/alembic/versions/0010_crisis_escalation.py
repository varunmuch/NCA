"""crisis escalation: care-turn timestamps, escalation state and staff check-in notices

Revision ID: 0010_crisis_escalation
Revises: 0009_memory_privacy
Create Date: 2026-11-11 12:00:00.000000

Only student ids, timestamps and state are stored: never message text, a pattern name or a reason.
Raw SQL with IF NOT EXISTS (the dev database is built with create_all first); no ORM models.
  care_turn_log             one row per care turn, written only while escalation is enabled
  crisis_escalation_state   one row: whether the code last saw the setting on, and when it was switched on
  check_in_notices          one row per episode that crossed the threshold; acknowledged_at ends the episode
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010_crisis_escalation"
down_revision: str | Sequence[str] | None = "0009_memory_privacy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS care_turn_log (
            id          bigserial    PRIMARY KEY,
            student_id  varchar(128) NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            created_at  timestamptz  NOT NULL DEFAULT now()
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_care_turn_log_student_time ON care_turn_log (student_id, created_at)")
    op.execute("""
        CREATE TABLE IF NOT EXISTS crisis_escalation_state (
            id          smallint     PRIMARY KEY CHECK (id = 1),
            enabled     boolean      NOT NULL DEFAULT false,
            enabled_at  timestamptz
        )""")
    op.execute("""
        CREATE TABLE IF NOT EXISTS check_in_notices (
            id               bigserial    PRIMARY KEY,
            student_id       varchar(128) NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            created_at       timestamptz  NOT NULL DEFAULT now(),
            acknowledged_at  timestamptz
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_check_in_notices_student ON check_in_notices (student_id, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS check_in_notices")
    op.execute("DROP TABLE IF EXISTS crisis_escalation_state")
    op.execute("DROP TABLE IF EXISTS care_turn_log")
