"""knowledge and memory store: pgvector tables for shared knowledge and per-student memory

Revision ID: 0006_knowledge_memory
Revises: 0005_agent_activity
Create Date: 2026-11-10 20:00:00.000000

Applies backend/db/memory_store/0001_schema.sql. The embedding dimension comes from
CIE_EMBEDDING_DIM (default 384). It is fixed per column: changing it later means a new
column and a re-embed, not an edit of this migration.

Needs the pgvector extension in the database (the compose file uses a pgvector build of
Postgres 16) and a role allowed to CREATE EXTENSION, such as the database owner.
"""

import os
import re
from pathlib import Path
from typing import Sequence, Union

from alembic import op

revision: str = "0006_knowledge_memory"
down_revision: Union[str, Sequence[str], None] = "0005_agent_activity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = Path(__file__).resolve().parents[2] / "db" / "memory_store" / "0001_schema.sql"


def split_sql(sql: str) -> list[str]:
    """
    Split a SQL script into statements. The async driver runs one statement at a time,
    so this honors what a naive split on ';' would break: dollar-quoted function bodies,
    quoted strings and -- comments.
    """
    statements: list[str] = []
    buf: list[str] = []
    dollar: str | None = None
    i, n = 0, len(sql)

    while i < n:
        ch = sql[i]

        if dollar:
            if sql.startswith(dollar, i):
                buf.append(dollar)
                i += len(dollar)
                dollar = None
            else:
                buf.append(ch)
                i += 1
            continue

        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end == -1 else end
            continue

        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'" and sql[j + 1:j + 2] == "'":
                    j += 2
                elif sql[j] == "'":
                    break
                else:
                    j += 1
            buf.append(sql[i:j + 1])
            i = j + 1
            continue

        if ch == "$":
            tag = re.match(r"\$[A-Za-z_]*\$", sql[i:])
            if tag:
                dollar = tag.group(0)
                buf.append(dollar)
                i += len(dollar)
                continue

        if ch == ";":
            statement = "".join(buf).strip()
            if statement:
                statements.append(statement)
            buf = []
            i += 1
            continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)

    return statements


def upgrade() -> None:
    dim = int(os.getenv("CIE_EMBEDDING_DIM", "384"))
    sql = SCHEMA.read_text(encoding="utf-8").replace("{{DIM}}", str(dim))
    connection = op.get_bind()

    for statement in split_sql(sql):
        connection.exec_driver_sql(statement)


def downgrade() -> None:
    # Drops only what this migration created; the vector extension stays.
    for statement in (
        "DROP FUNCTION IF EXISTS sweep_expired_memory()",
        "DROP FUNCTION IF EXISTS search_knowledge(vector, text, varchar, integer, text[], integer)",
        "DROP FUNCTION IF EXISTS search_memory(varchar, vector, text, varchar, integer, integer, real, varchar, bigint, text[])",
        "DROP TABLE IF EXISTS memory_retrievals",
        "DROP TABLE IF EXISTS memory_events",
        "DROP TABLE IF EXISTS memory_settings",
        "DROP TABLE IF EXISTS memory_chunks",
        "DROP TABLE IF EXISTS knowledge_chunks",
    ):
        op.execute(statement)
