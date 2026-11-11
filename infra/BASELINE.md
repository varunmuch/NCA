CIE Model Serving Baseline

Hardware
- GPU: NVIDIA A100-SXM4-40GB
- VRAM: 40960 MiB
- CPU: 32 cores
- RAM: 115 GiB

Serving
- vLLM: 0.28.0
- Model: Qwen/Qwen2.5-VL-32B-Instruct-AWQ
- Served name: cie-vl
- Context length: 16384
- GPU memory utilization: 0.88

Observed
- vLLM GPU allocation: ~35.1 GB
- Text inference: PASS
- Image inference: PASS
- OpenAI-compatible endpoint: PASS
- CUDA OOM: No

Serving a candidate
- List profiles: ./infra/run-vllm.sh (no argument prints usage and the names in infra/models/)
- Preview the command: DRY_RUN=1 ./infra/run-vllm.sh <profile>
- Serve: ./infra/run-vllm.sh <profile>  (stop the running vLLM container first; one model at a time on the 40 GB card)
- Gemma is gated: accept its conditions on Hugging Face and export HF_TOKEN before serving
- Profiles pin vllm/vllm-openai:v0.28.0 via vllm_image
- The measurements above are for the Qwen profile and are unchanged

Postgres pgvector migration (compose now says pgvector/pgvector:pg16; NOT applied yet)
Same major version (16) and same volume (cie_postgres_data), so data is compatible. The person runs, in order:
1. Back up first: BACKUP_DIR=$HOME/cie-backups infra/backup/backup.sh   (see docs/restore-drill.md)
2. Recreate only the postgres container (same volume): docker compose -f infra/docker-compose.yml up -d postgres
3. Migrate as the owner, from backend/, with CIE_DATABASE_URL set to the owner URL: .venv/bin/python -m alembic upgrade head   (0006 runs CREATE EXTENSION vector and adds memory; 0007 jobs; 0008 usage counters)
4. Then create the app role and grants (must come AFTER step 3: roles.sql grants on tables and functions the migrations create). Pass the password as a psql variable so it is not in the SQL file:
   docker exec -i cie-postgres psql -U cie -d cie -v app_password="'<app password>'" < backend/db/memory_store/roles.sql
   Re-run this after any later migration that adds a table.
5. In backend/.env set CIE_DATABASE_URL to the cie_app user and CIE_EMBEDDER=granite-r2-small, then restart the backend yourself (sudo systemctl restart cie-backend).
6. Check: docker exec cie-postgres psql -U cie -d cie -c "select extname from pg_extension where extname='vector'"
7. Optional, after the app runs as cie_app: index existing chats with backend/scripts/backfill_memory.py (try --dry-run first) and build the knowledge index with backend/scripts/build_knowledge_index.py (as the owner).
Rollback: restore the step 1 dump with infra/backup/restore.sh and set the image back to postgres:16.
