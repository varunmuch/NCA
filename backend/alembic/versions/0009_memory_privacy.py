"""memory privacy: staff-sharing setting and the sensitive flag on memory chunks

Revision ID: 0009_memory_privacy
Revises: 0008_usage_counters
Create Date: 2026-11-11 09:00:00.000000

student_sharing: one row per student who has ever touched the setting; no row means off.
It is deliberately NOT under row-level security (unlike memory_settings): the staff view
reads it with no memory student set. It holds one boolean, never text.

memory_chunks.sensitive: true for turns that were crisis or distress and for summaries of
chats that contain one. Default false, so existing rows are unchanged. Raw SQL with IF NOT
EXISTS (the dev database is built with create_all first). The blanket grant in roles.sql
covers the new table (re-run migrate).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_memory_privacy"
down_revision: str | Sequence[str] | None = "0008_usage_counters"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS student_sharing (
            student_id              varchar(128) PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
            share_facts_with_staff  boolean      NOT NULL DEFAULT false,
            updated_at              timestamptz  NOT NULL DEFAULT now()
        )""")
    op.execute("ALTER TABLE memory_chunks ADD COLUMN IF NOT EXISTS sensitive boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE memory_chunks DROP COLUMN IF EXISTS sensitive")
    op.execute("DROP TABLE IF EXISTS student_sharing")
