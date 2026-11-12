"""update review queue

Revision ID: 0013_update_queue
Revises: 0012_next_step_events
Create Date: 2026-11-12 12:00:00.000000

update_proposals: changes to sourced data (a resource that moved or broke, a new deadline)
proposed by the link checker or the /refresh-sources research agent. They wait as 'pending';
only an approved row ever reaches a student. Rows hold data facts (ids, urls, dates), never
anything a student wrote.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013_update_queue"
down_revision: str | Sequence[str] | None = "0012_next_step_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS update_proposals (
            id           bigserial    PRIMARY KEY,
            source       varchar(32)  NOT NULL,
            data_file    varchar(120) NOT NULL,
            target_id    varchar(120) NOT NULL,
            change       varchar(16)  NOT NULL CHECK (change IN ('add', 'update', 'changed', 'broken')),
            entry        jsonb        NOT NULL DEFAULT '{}'::jsonb,
            evidence     jsonb        NOT NULL DEFAULT '{}'::jsonb,
            status       varchar(16)  NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
            created_at   timestamptz  NOT NULL DEFAULT now(),
            reviewed_at  timestamptz,
            reviewed_by  varchar(128)
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_update_proposals_status ON update_proposals (status, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS update_proposals")
