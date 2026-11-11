"""jobs: one durable queue for background work (memory embedding first)

Revision ID: 0007_jobs
Revises: 0006_knowledge_memory
Create Date: 2026-11-11 04:00:00.000000

One queue for every kind of background job, not one per feature. A job holds a kind, the
student it is for and a small JSON payload of ids and counts (never message or document
text). Workers claim rows with FOR UPDATE SKIP LOCKED, retry with backoff, and give up
after max_attempts. The table is not row-level secured: the worker has to see jobs of every
student, and does the student's work inside student_scope. Raw SQL with IF NOT EXISTS,
because a fresh database is first built by init_db and then migrated.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0007_jobs"
down_revision: Union[str, Sequence[str], None] = "0006_knowledge_memory"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            kind         varchar(40)  NOT NULL,
            student_id   varchar(128) REFERENCES students(id) ON DELETE CASCADE,
            payload      jsonb        NOT NULL DEFAULT '{}'::jsonb,
            status       varchar(10)  NOT NULL DEFAULT 'queued'
                         CHECK (status IN ('queued', 'running', 'done', 'failed')),
            attempts     integer      NOT NULL DEFAULT 0,
            max_attempts integer      NOT NULL DEFAULT 6,
            run_after    timestamptz  NOT NULL DEFAULT now(),
            locked_at    timestamptz,
            last_error   varchar(120),
            created_at   timestamptz  NOT NULL DEFAULT now(),
            updated_at   timestamptz  NOT NULL DEFAULT now()
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS jobs_due ON jobs (run_after) WHERE status IN ('queued', 'running')")
    # One waiting job per kind and student: a burst of chunks makes a single job.
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS jobs_one_queued ON jobs (kind, student_id) WHERE status = 'queued'")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS jobs")
