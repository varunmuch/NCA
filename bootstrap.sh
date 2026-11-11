#!/usr/bin/env bash
# One-time setup for running Claude Code on CareerIntel-Engine with the harness. Safe to re-run.
#   ./bootstrap.sh [--skip-frontend] [--skip-db]
# Run it from the repo root (the folder that contains backend/ and frontend/).
set -euo pipefail
cd "$(dirname "$0")"

SKIP_FRONTEND=0; SKIP_DB=0
for arg in "$@"; do
  case "$arg" in
    --skip-frontend) SKIP_FRONTEND=1 ;;
    --skip-db) SKIP_DB=1 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg"; exit 2 ;;
  esac
done

step() { printf '\n== %s\n' "$1"; }
ok()   { printf '  ok    %s\n' "$1"; }
warn() { printf '  WARN  %s\n' "$1"; }
fail() { printf '  FAIL  %s\n' "$1"; exit 1; }

step "Checking this folder and your machine"
[ -d backend ] && [ -d frontend ] && [ -f harness/phase.py ] || fail "Run this from the repo root after unzipping the kit there (backend/, frontend/ and harness/ must all be here)."
git rev-parse --show-toplevel >/dev/null 2>&1 || fail "This folder is not a git repository."
[ "$(cd "$(git rev-parse --show-toplevel)" && pwd)" = "$(pwd)" ] || fail "Run this from the top of the git repository."
ok "repo root: $(pwd)"

command -v python3 >/dev/null || fail "python3 is missing. Install Python 3.11 or newer."
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || fail "Python 3.11 or newer is required (found $(python3 --version))."
ok "$(python3 --version)"

if command -v node >/dev/null; then
  NODE_MAJOR=$(node -p 'process.versions.node.split(".")[0]')
  if [ "$NODE_MAJOR" -ge 20 ]; then ok "node $(node -v)"; else warn "node $(node -v) is old; Next.js 16 needs Node 20 or newer."; fi
else
  [ "$SKIP_FRONTEND" = 1 ] && warn "node not found (frontend skipped)" || fail "node is missing. Install Node 20 or newer, or re-run with --skip-frontend."
fi

if command -v claude >/dev/null; then
  ok "Claude Code $(claude --version 2>/dev/null | head -1)"
else
  warn "Claude Code is not installed. Install it: curl -fsSL https://claude.ai/install.sh | bash   (macOS, Linux, WSL)   then run: claude --version"
fi
if command -v uvx >/dev/null; then ok "uv found (the source-researcher agent's free web search runs through it)"; else warn "uv is not installed. The /refresh-sources web search needs it: curl -LsSf https://astral.sh/uv/install.sh | sh   (or: pip install uv)"; fi
command -v tesseract >/dev/null && ok "tesseract found (reads scanned documents in phase 7)" || warn "tesseract is not installed. Phase 7 needs it for scanned documents: sudo apt install tesseract-ocr"
command -v docker >/dev/null && ok "docker found" || warn "docker not found: the dev database needs it (or your own Postgres with pgvector; see SETUP.md)."

step "Backend environment"
[ -d backend/.venv ] || python3 -m venv backend/.venv
backend/.venv/bin/pip install -q --upgrade pip
backend/.venv/bin/pip install -q -r backend/requirements.txt -r backend/requirements-dev.txt
ok "backend/.venv ready"

step "Keeping secrets out of git"
touch .gitignore
for pattern in "backend/.env.dev" "backend/.venv/"; do
  grep -qxF "$pattern" .gitignore || echo "$pattern" >> .gitignore
done
ok ".gitignore covers backend/.env.dev"

if [ "$SKIP_FRONTEND" = 0 ]; then
  step "Frontend packages"
  (cd frontend && npm ci --no-audit --no-fund)
  ok "frontend/node_modules ready"
fi

if [ "$SKIP_DB" = 0 ]; then
  step "Dev database (Postgres 16 + pgvector, local only)"
  if python3 harness/dev/dev_db.py up && python3 harness/dev/dev_db.py migrate; then
    ok "dev database migrated"
  else
    warn "Dev database setup did not finish. Fix the message above, then run: python3 harness/dev/dev_db.py up && python3 harness/dev/dev_db.py migrate"
  fi
fi

step "Checking the harness"
python3 harness/phase.py status
CIE_DATABASE_URL=postgresql+asyncpg://x:y@127.0.0.1/none CIE_AUTH_BRIDGE_SECRET=dev-only \
  backend/.venv/bin/python -m pytest -q -p no:cacheprovider backend/tests 2>&1 | tail -1

cat <<'NEXT'

Done. Next:
  1. claude                       (start Claude Code here; accept the folder-trust prompt)
  2. /hooks                       (you should see PreToolUse, PostToolUse and SessionStart hooks)
  3. Paste Prompt A from PROMPT.md to begin.
Full walkthrough: SETUP.md
NEXT
