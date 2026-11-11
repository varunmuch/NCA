# Restore drill

Goal: prove a backup can be restored onto a COPY and the app works against it. Never restore over the live database for a drill.

Backups: `infra/backup/backup.sh` writes `cie-db-<UTC>.dump` (pg_dump -Fc) and `cie-uploads-<UTC>.tar.gz` into `BACKUP_DIR`, and prunes sets older than `BACKUP_RETENTION_DAYS` (default 14). The nightly timer is `infra/systemd/cie-backup.timer`.

## Person-only setup (not done by the agent)
1. Choose `BACKUP_DIR` (set it in `infra/systemd/cie-backup.service` or a drop-in). Off-machine, encrypted storage is a deep-dive item; until then copies live on this host only.
2. Install and enable: `sudo cp infra/systemd/cie-backup.service infra/systemd/cie-backup.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now cie-backup.timer`
3. First run by hand: `BACKUP_DIR=... infra/backup/backup.sh --dry-run`, then without `--dry-run`.

## Drill steps
1. Pick the newest dump: `ls -t $BACKUP_DIR/cie-db-*.dump | head -1`.
2. Restore onto a copy: `infra/backup/restore.sh --dump <file> --into cie_drill`. It checks the dump with `pg_restore --list` first and refuses the live database name.
3. Apply roles on the copy if needed, passing the password as a psql variable: `docker exec -i cie-postgres psql -U cie -d cie_drill -v app_password="'<app password>'" < backend/db/memory_store/roles.sql` (type the password in your own shell; never paste it into logs or chat).
4. Start a SECOND backend against the copy on another port, with `CIE_DATABASE_URL` pointing at `cie_drill` as `cie_app`: `cd backend && CIE_DATABASE_URL=... .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8090`. Do not restart the live services.
5. Check the app answers on port 8090 (readiness endpoint), then compare row counts, live vs copy, for `students` and the plan and memory tables:
   `docker exec cie-postgres psql -U cie -d cie -c "select count(*) from students"`, then the same with `-d cie_drill`. Counts should match the backup time (live may be slightly higher).
6. Uploads: `tar -tzf cie-uploads-<UTC>.tar.gz | head`, then extract into a temp directory and spot-check that a document opens.
7. Clean up (required): the copy holds full student data. Stop the second backend, run `docker exec cie-postgres dropdb -U cie cie_drill` (SQL equivalent: `DROP DATABASE cie_drill;`), confirm it is gone with `docker exec cie-postgres psql -U cie -l`, and delete the temp directory. restore.sh prints this reminder when it finishes.
8. Record the date and result. The phase 0 "restore drill" condition is confirmed by the person only.
