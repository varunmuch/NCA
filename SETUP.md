# Setup: everything you need to run Claude Code on this repo

About 15 minutes the first time. Use macOS, Linux or WSL (on Windows, install and run inside WSL; the harness uses bash and Linux-style paths).

## 1. What you need

| Need | Notes |
| --- | --- |
| A Claude account that includes Claude Code | Pro, Max, Team, Enterprise or a Console account. The free claude.ai plan does not include Claude Code. |
| Python 3.11+ | The backend and every harness script. |
| Node 20+ | Next.js 16. |
| Docker | For the local pgvector database. Or your own local Postgres 16 with pgvector (see 4b). |
| git | Claude edits files; you commit. |
| uv (`uvx`) | Only for the free web search behind `/refresh-sources`. `curl -LsSf https://astral.sh/uv/install.sh \| sh` or `pip install uv`. |
| The vLLM model server | Only for the counselor evals and anything that calls the model. Everything else works without it. Phase 7 has you serve each candidate model in turn (docs/model-selection.md). |
| Tesseract | Only for reading scanned documents (phase 7): `sudo apt install tesseract-ocr`. |

## 2. Install and sign in to Claude Code

```bash
curl -fsSL https://claude.ai/install.sh | bash     # macOS, Linux, WSL (Homebrew: brew install --cask claude-code)
claude --version                                    # open a new terminal first; this should print a version
claude doctor                                       # checks the installation
```

The first time you run `claude` it asks you to sign in (or use `/login`). Native installs update themselves in the background.

## 3. Put the kit in your repo

From the repo root (the folder with `backend/` and `frontend/`):

```bash
git switch -c harness-work
unzip -o /path/to/nca-claude-code-kit.zip
git status --short            # review what changed
```

Two existing files are replaced: `backend/scripts/run_evals.py` (adds a `not_crisis` check) and `backend/requirements-dev.txt` (adds lint, coverage and security tools). Run `git diff` on them if you want to see exactly how. If you already have a `.claude/settings.json`, merge it by hand instead of overwriting.

## 4. Run the bootstrap

```bash
./bootstrap.sh                 # add --skip-frontend or --skip-db to leave a step out
```

It checks your tools, builds `backend/.venv`, installs the packages, keeps `backend/.env.dev` out of git, installs the frontend packages, starts the dev database in Docker, applies the migrations, and prints the harness status plus your existing test count. It is safe to re-run.

### 4b. No Docker? Use your own Postgres

Install Postgres 16 and pgvector, create a database named `cie_dev` with an owner role, then:

```bash
CIE_DEV_USE_EXISTING=1 python3 harness/dev/dev_db.py up    # writes backend/.env.dev; edit the URLs and passwords in it to match yours
python3 harness/dev/dev_db.py migrate
python3 harness/dev/dev_db.py status                      # should say: reachable; pgvector 0.8.x; migration 0006_knowledge_memory
```

The tool refuses to touch any database that is not on localhost and named `cie_dev*`, `cie_test*` or `cie_kit*`.

## 5. Start Claude Code and check it loaded the harness

```bash
claude
```

Accept the folder-trust prompt (project hooks only run in a trusted folder). Settings changes apply to **new** sessions, so if you unzipped the kit while Claude Code was open, quit and start it again. Then check:

- `/hooks` lists `PreToolUse`, `PostToolUse` and `SessionStart` hooks.
- `/help` lists `/phase`, `/review`, `/feature`, `/improve-counselor`, `/eval-code` and `/handoff`.
- Ask "which subagents do you have?" You should see nine: backend-dev, frontend-dev, infra-dev, counselor-tuner, eval-runner, reply-judge, code-evaluator, reviewer and source-researcher.

Then paste **Prompt A** from `PROMPT.md`.

## 6. The loop you will repeat

1. `/phase <n>`: Claude builds a first working pass, checks it, logs results and evals separately, and stops with a short report.
2. Open `harness/logs/dashboard.html` (or run `python3 harness/phase.py dashboard`). Read the report in `harness/logs/phase-<n>/report.md`.
3. Do what only you can: `python3 harness/phase.py attest <n> <id> --note "..."`, `record-eval`, or `waive <id> --reason "..."`.
4. Go deep on the parts you care about (Prompt C in `PROMPT.md`).
5. When satisfied: `python3 harness/phase.py close <n>`, then `git commit`.
6. End of day: `/handoff`, then `/clear`. The next session reloads your place from files.

## 7. Running the evals

The counselor evals need the vLLM server on port 8000 and Postgres. Run them through the harness (`python3 harness/phase.py check <n> --with-evals`, or `/phase` does it for you). If the model server is down they show NOT RUN, not a failure. Checks that need the dev database show NOT BUILT until you start it.

Phase 7 (model and documents) is the one that needs you at the keyboard: for each candidate model you run `./infra/run-vllm.sh <profile>` in your own terminal and wait until it is ready, then tell Claude "served <profile>". Claude cannot start or restart the model server. Each eval record in the report names the model it measured. The full loop is in `docs/model-selection.md`.

## 8. What Claude can and cannot do here

Enforced by hooks, not by asking nicely:

- It cannot edit phase specs, checks, logs, contracts, the hooks, `.env` files, or existing eval cases.
- It cannot push, run destructive SQL, restart services, or run alembic directly. It runs migrations only through `python3 harness/dev/dev_db.py migrate`, which only touches the local dev database.
- It cannot attest, waive, record evals or close a phase. If it asks you to, run the command yourself in your terminal.
- It cannot read eval results, logs or the big data files whole; it reads digests.
- After each edit, fast checks catch undefined names, unprotected student routes and raw HTML, and feed the problem straight back.

Do not use `--dangerously-skip-permissions` with this repo. The allow-list in `.claude/settings.json` already covers the commands the harness needs.

Cost: subagents count toward your usage limits. Their models are set in each file under `.claude/agents/`: Haiku for the eval runner, Sonnet for the builders and judge, Opus for the evaluator, reviewer and tuner. Change the `model:` line to economize.

## 9. Real-time updates with free web search

Deadlines move, programs end, scholarships open. The kit includes a free, keyless web-search server (the DuckDuckGo MCP server, MIT licensed, pinned to version 0.7.0) attached to **one** agent, `source-researcher`. It is defined inside that agent's file, so its tools never load into your main conversation and cost it no context.

**Use it:** type `/refresh-sources` (or `/refresh-sources deadlines`). Claude finds which entries in your data files are undated or older than 90 days, the researcher checks them against current official pages, and you get a table:

```bash
python3 harness/checks/proposals.py list
```

`high` means an official page states it plainly, `medium` means it is implied, `low` or `not_found` means it could not be confirmed. Nothing changes until you say which to apply. Claude (through `backend-dev`) then merges only those into the data file, with a source, a url and a date. Read the official page yourself for anything important, then record it: `python3 harness/phase.py attest 3 deadlines_verified --note "..."`.

**What keeps it safe** (enforced by `research_scope.py`, not by asking): it can read only the official domains in `harness/research/allowed_domains.txt` (government, `.edu`, and a few named organizations; add more yourself, Claude cannot); queries cannot contain emails or ID-like numbers; it can write only to `harness/research/proposals/`; page text is treated as untrusted. A search snippet is a lead, never a fact.

**First run:** the search tools load only after you trust the folder (the prompt you already accepted) and have `uvx` installed. If they are missing, install uv, restart Claude Code, and run `claude --debug` to see why.

**Limits you should know:**
- The server reads DuckDuckGo's HTML results page, which has no official free API. It can break or be rate-limited (the server limits itself to 30 searches and 20 page reads a minute). Alternatives, if it becomes unreliable: a self-hosted SearXNG, or key-based providers such as Brave or Tavily; I have not checked their current free limits.
- Claude Code also has built-in `WebSearch` and `WebFetch` tools whose availability depends on your plan. The kit does not rely on them.
- I could not run a live search from my environment, so I verified the server's tools and the safety hook, not real results.
- Want search in your main chat too? `claude mcp add duckduckgo --scope user -- uvx duckduckgo-mcp-server@0.7.0` (it will use main-conversation context).

Students do not get live search in the first release. They get reviewed, dated facts, flagged when something changed. An opt-in lookup tool exists as a phase 6 task if the school wants it.

## 10. When something goes wrong

| What you see | Likely cause | Fix |
| --- | --- | --- |
| `/phase` is not listed | Claude Code started before the kit was unzipped | Quit and start a new session |
| A subagent is missing | Its file has invalid YAML frontmatter, and Claude Code skips it silently | `claude plugin validate .claude/agents` to find it |
| No hooks in `/hooks`, or nothing is blocked | Folder not trusted, or an old session | Accept the trust prompt; start a new session |
| `Blocked by .claude/hooks/guard.py: ...` | The guard did its job | Read the reason. If it is a person-only command, run it yourself |
| Checks show NOT BUILT: "dev database" | The dev database is not running | `python3 harness/dev/dev_db.py up` then `migrate` |
| `permission denied for table ...` as `cie_app` | Tables were recreated, which drops the grants | `python3 harness/dev/dev_db.py migrate` (re-applies them) |
| Evals show NOT RUN | The vLLM server is not on port 8000 | Start it, then re-run with `--with-evals` |
| A check looks wrong | Spec or threshold error | Use Prompt E; fix the spec yourself in `harness/phases/` |
| Claude's context fills up | Long session | `/handoff`, then `/clear` |
| Docker is missing | | See 4b |
| The research agent has no search tools | `uvx` missing, or an old session | Install uv, restart Claude Code; `claude --debug` shows why |
| `Blocked by research_scope.py: ... not on the allow-list` | The page is not an official source you approved | Treat it as a lead; if you trust it, add the domain to `harness/research/allowed_domains.txt` yourself |
| Searches return errors or nothing | DuckDuckGo rate limit or page change | Wait and retry; see the alternatives in section 9 |
