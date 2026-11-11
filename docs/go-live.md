# Go live: phases 7, 2, 0 and the privacy and safety features

Live database today: migration `0005_agent_activity`, image `postgres:16`, volume `infra_cie_postgres_data`.
Target: image `pgvector/pgvector:pg16` (same volume), migrations 0006 to 0009, app connects as `cie_app`.

Claude does steps marked [Claude]. Steps marked [You] are blocked for agents by the project's guard hook (live migrations, `.env`, service restarts) and are yours.

## Before
1. [You] `python3 harness/phase.py close 0` has finished and says accepted.
2. [Claude] All work committed; `git status` clean.

## Steps
1. [Claude] Back up the live database and uploads:
   `BACKUP_DIR=$HOME/cie-backups infra/backup/backup.sh`
   Check the dump: `pg_restore --list` runs inside `restore.sh`; also note its size.
2. [Claude] Stop the backend so nothing writes during the switch: (your step) `sudo systemctl stop cie-backend`.
3. [Claude] Recreate only the Postgres container on the pgvector image (pg16-trixie: same glibc 2.41 as the original data), same volume:
   `docker compose -f infra/docker-compose.yml up -d postgres`
   then check: `docker exec cie-postgres psql -U cie -d cie -c "select count(*) from students"` matches the count taken before.
4. [You] Migrate as the owner, from `backend/` (uses the owner URL in `backend/.env` today):
   `.venv/bin/python -m alembic upgrade head`
   Expected: 0006 knowledge/memory, 0007 jobs, 0008 usage counters, 0009 memory privacy.
5. [You] Create the app role and grants. Choose a strong password (32+ characters) and keep it out of chat:
   `docker exec -i cie-postgres psql -U cie -d cie -v app_password="'<app password>'" < backend/db/memory_store/roles.sql`
6. [You] Edit `backend/.env`:
   - `CIE_DATABASE_URL=postgresql+asyncpg://cie_app:<app password>@127.0.0.1:5432/cie`
   - `CIE_EMBEDDER=granite-r2-small`
   - keep `CIE_AUTH_BRIDGE_SECRET` (already 32+ characters)
   Keep the old owner URL somewhere private: migrations still run as the owner.
7. [Claude] Rebuild the frontend: `cd frontend && npm run build`.
8. [You] Start both services: `sudo systemctl start cie-backend && sudo systemctl restart cie-frontend`.
9. [Claude] Verify: `/ready` returns 200, sign-in page loads, the counselor answers a throwaway test message on the dev database path (not a real student), memory tables exist, `cie_app` cannot read another student's memory (integration tests), logs carry no message text.
10. Optional, later: index existing chats into memory with `backend/scripts/backfill_memory.py --dry-run` first (needs your OK; real student data), and build the knowledge index as the owner with `backend/scripts/build_knowledge_index.py`.

## Roll back
Stop the backend, set the compose postgres image back to `postgres:16`, restore the step 1 dump with `infra/backup/restore.sh --force-live` (your step), put the old `CIE_DATABASE_URL` back, restart.
