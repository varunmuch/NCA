"""next step events

Revision ID: 0012_next_step_events
Revises: 0011_one_open_check_in
Create Date: 2026-11-12 10:00:00.000000

next_step_events: one row each time a Next Step is shown, done, snoozed or dismissed.
Only the student, the step id, the kind and the time are stored: no text, so a dismissed
step stays quiet for a while without keeping anything the student wrote.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_next_step_events"
down_revision: str | Sequence[str] | None = "0011_one_open_check_in"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS next_step_events (
            id          bigserial    PRIMARY KEY,
            student_id  varchar(128) NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            step_id     varchar(120) NOT NULL,
            kind        varchar(16)  NOT NULL CHECK (kind IN ('shown', 'done', 'snoozed', 'dismissed')),
            created_at  timestamptz  NOT NULL DEFAULT now()
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_next_step_events_student_time ON next_step_events (student_id, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS next_step_events")
