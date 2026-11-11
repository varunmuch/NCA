"""one open check-in notice per student

Revision ID: 0011_one_open_check_in
Revises: 0010_crisis_escalation
Create Date: 2026-11-11 15:00:00.000000

A partial unique index so two concurrent care turns cannot open two notices for one student.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_one_open_check_in"
down_revision: str | Sequence[str] | None = "0010_crisis_escalation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_check_in_notices_open ON check_in_notices (student_id) WHERE acknowledged_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_check_in_notices_open")
