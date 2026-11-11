#!/usr/bin/env bash
# Restore a backup dump into a NEW database (a copy). Never touches the live
# database unless --force-live is given.
#
#   infra/backup/restore.sh --dump FILE [--into NAME] [--force-live] [--dry-run]
#
# Default target is cie_restore_<timestamp>. Run the drill in docs/restore-drill.md.
set -euo pipefail

PG_CONTAINER="${PG_CONTAINER:-cie-postgres}"
DUMP=""; INTO=""; FORCE=0; DRY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dump) DUMP="${2:?--dump needs a file}"; shift 2;;
    --into) INTO="${2:?--into needs a name}"; shift 2;;
    --force-live) FORCE=1; shift;;
    --dry-run) DRY=1; shift;;
    *) echo "unknown option $1" >&2; exit 2;;
  esac
done
[[ -n "$DUMP" && -f "$DUMP" ]] || { echo "need --dump FILE (existing file)" >&2; exit 2; }
INTO="${INTO:-cie_restore_$(date -u +%Y%m%d%H%M%S)}"
[[ "$INTO" =~ ^[a-z_][a-z0-9_]*$ ]] || { echo "database name must match [a-z_][a-z0-9_]*" >&2; exit 2; }

LIVE="$(docker exec "$PG_CONTAINER" sh -c 'printf %s "$POSTGRES_DB"')"
if [[ "$INTO" == "$LIVE" && $FORCE -ne 1 ]]; then
  echo "refusing: '$INTO' is the live database. Use a new name, or --force-live if you mean it." >&2; exit 3
fi

echo "step 1/3: checking dump with pg_restore --list"
docker exec -i "$PG_CONTAINER" pg_restore --list < "$DUMP" > /dev/null
echo "  dump is readable"

if [[ $DRY -eq 1 ]]; then
  echo "dry-run: would restore $DUMP into '$INTO' (live is '$LIVE')"; exit 0
fi

if [[ "$INTO" == "$LIVE" ]]; then
  echo "step 2/3: --force-live: restoring over '$LIVE' (--clean --if-exists)"
  docker exec -i "$PG_CONTAINER" sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < "$DUMP"
else
  echo "step 2/3: creating '$INTO' and restoring"
  docker exec "$PG_CONTAINER" sh -c "createdb -U \"\$POSTGRES_USER\" '$INTO'"
  docker exec -i "$PG_CONTAINER" sh -c "pg_restore -U \"\$POSTGRES_USER\" -d '$INTO' --no-owner" < "$DUMP"
fi
echo "step 3/3: done; restored into '$INTO'"
if [[ "$INTO" != "$LIVE" ]]; then
  echo "REMINDER: '$INTO' holds a full copy of student data. Drop it after the drill:"
  echo "  docker exec $PG_CONTAINER sh -c 'dropdb -U \"\$POSTGRES_USER\" $INTO'"
fi
