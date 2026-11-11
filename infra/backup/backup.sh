#!/usr/bin/env bash
# Nightly backup: pg_dump -Fc of the app database (from the cie-postgres container)
# plus a tar of backend/storage (uploads, catalog). Timestamped; old sets pruned.
#
#   BACKUP_DIR=/path infra/backup/backup.sh [--dry-run]
#
# Env: BACKUP_DIR (required as root), BACKUP_RETENTION_DAYS (default 14),
#      PG_CONTAINER (default cie-postgres), CIE_STORAGE_DIR (default backend/storage).
# No password is needed or printed: pg_dump runs inside the container over its local socket.
set -euo pipefail

DRY=0
[[ "${1:-}" == "--dry-run" ]] && DRY=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PG_CONTAINER="${PG_CONTAINER:-cie-postgres}"
STORAGE="${CIE_STORAGE_DIR:-$ROOT/backend/storage}"
RETENTION="${BACKUP_RETENTION_DAYS:-14}"

if [[ "$(id -u)" -eq 0 && -z "${BACKUP_DIR:-}" ]]; then
  echo "refusing to run as root without BACKUP_DIR set" >&2; exit 2
fi
BACKUP_DIR="${BACKUP_DIR:-$HOME/cie-backups}"
[[ "$RETENTION" =~ ^[0-9]+$ && "$RETENTION" -ge 1 ]] || { echo "BACKUP_RETENTION_DAYS must be a positive integer" >&2; exit 2; }

TS="$(date -u +%Y%m%dT%H%M%SZ)"
DUMP="$BACKUP_DIR/cie-db-$TS.dump"
UPLOADS="$BACKUP_DIR/cie-uploads-$TS.tar.gz"

echo "step 1/4: target $BACKUP_DIR, container $PG_CONTAINER, retention ${RETENTION}d"
if [[ $DRY -eq 1 ]]; then
  echo "dry-run: would pg_dump -Fc to $DUMP"
  echo "dry-run: would tar $STORAGE to $UPLOADS"
  echo "dry-run: would delete cie-db-*/cie-uploads-* older than $RETENTION days"
  exit 0
fi

umask 077
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
# A failed dump or tar must not leave partial copies of student data behind.
# Completed files were renamed away from .partial, so this never removes them.
trap 'rm -f "$DUMP.partial" "$UPLOADS.partial"' ERR EXIT

echo "step 2/4: database dump -> $DUMP"
# Write to .partial so a crash never leaves a file that looks complete.
docker exec "$PG_CONTAINER" sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$DUMP.partial"
mv "$DUMP.partial" "$DUMP"
docker exec -i "$PG_CONTAINER" pg_restore --list < "$DUMP" > /dev/null
echo "  dump verified readable ($(du -h "$DUMP" | cut -f1))"

echo "step 3/4: uploads -> $UPLOADS"
if [[ -d "$STORAGE" ]]; then
  tar -czf "$UPLOADS.partial" -C "$(dirname "$STORAGE")" "$(basename "$STORAGE")"
  mv "$UPLOADS.partial" "$UPLOADS"
else
  echo "  $STORAGE not found; skipped"
fi

echo "step 4/4: pruning sets older than $RETENTION days"
find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'cie-db-*.dump' -o -name 'cie-uploads-*.tar.gz' \) -mtime +"$RETENTION" -print -delete | sed 's/^/  removed /'
find "$BACKUP_DIR" -maxdepth 1 -type f -name 'cie-*.partial' -mmin +60 -print -delete | sed 's/^/  removed stale /'
echo "backup done: $TS"
