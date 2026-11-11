"""usage_counters: fixed-window per-student counters for rate limits

Revision ID: 0008_usage_counters
Revises: 0007_jobs
Create Date: 2026-11-11 06:00:00.000000

One row per (student, action, window start); the count goes up by one per request. Holds
counts only, never message or document text. Not row-level secured: it is written by the
app on the student's behalf and the key always carries the student id. Raw SQL with IF NOT
EXISTS, like 0007. The blanket grant in roles.sql covers the table (re-run migrate).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_usage_counters"
down_revision: str | Sequence[str] | None = "0007_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS usage_counters (
            student_id   varchar(128) NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            action       varchar(32)  NOT NULL,
            window_start timestamptz  NOT NULL,
            count        integer      NOT NULL DEFAULT 0,
            PRIMARY KEY (student_id, action, window_start)
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS usage_counters_old ON usage_counters (window_start)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS usage_counters")
