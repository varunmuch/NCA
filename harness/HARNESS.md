# Harness ledger

Every piece of the harness exists because of a behavior we want or a failure we saw. If a row's reason stops being true (a better model, a removed feature), delete the piece. When an agent makes a new mistake, add the fix here first, then build it.

| Piece | Behavior it delivers / failure it prevents | Kind |
|---|---|---|
| `CLAUDE.md` | Conventions and safety rules for an app used by minors, in every session | context |
| `hooks/guard.py` | Agent "fixes" evals by editing cases or results; touches secrets or real student data; weakens its own checks | enforce (block) |
| `hooks/post_edit.py` | Undefined names, unauthenticated routes, raw HTML caught the moment they're written; silent on success | back-pressure |
| `harness/eval_code.py` | "Done" claimed while tests fail, lint/security debt grows, or an auth invariant breaks; ratchets debt down | gate |
| `code-evaluator` | Generators grade their own work too kindly; contract checked with evidence | evaluate |
| `harness/contracts/` | Scope drift; agreeing what "done" means before code exists | plan |
| `backend-dev`, `frontend-dev` | Keep implementation noise out of the main context; Next 16 docs read first | generate |
| `reviewer` | Security and student-privacy judgment the scorecard can't make | evaluate |
| `eval-runner`, `scripts/compare_evals.py` | Counselor prompt changes judged by measurement, not by feel; one GPU, one run at a time | gate |
| `reply-judge` | Regex scorer can't judge reflection, warmth, helpfulness; corrects its false "?" counts | evaluate |
| `counselor-tuner` | One minimal, explainable prompt change per try; can't touch safety or grounding code | generate |
| `common.py`, `peek.py` | Reading a results file costs ~16k tokens; judges and the orchestrator only need pass rates, failing ids, one case at a time | context (offload) |
| `evalrun.py` | A full eval run printing 50+ lines or a traceback into the context; model server down discovered mid-run | context (observation formatter) |
| `guard.py` read rules | Someone `cat`s `results/*.json` or opens `onet_job_titles.tsv` (~500k tokens) | context (enforce) |
| `memory/` + `mem.py` | Task state, tried-and-rejected prompt ideas, and decisions lost at /clear or compaction; capped fields, instruction-shaped text stripped | memory (file-based) |
| `hooks/session_start.py` | Fresh/cleared/compacted session starts blind; reloads ~600 tokens of state, labeled as notes | memory (load) |
| `last-gate.json` + `mem.py state stage=done` | An agent recording "done" after a failing, quick, or stale gate (hallucinated success) | gate |
| `maxTurns`, `omitClaudeMd`, report caps in agents | Runaway subagents; judge and runner paying for CLAUDE.md they don't need; long reports flowing back | turn budget |
| `memory: project` on dev agents and tuner | Rediscovering the same codebase gotchas and model quirks every session | memory (per agent) |
| `phases/*.json` | The roadmap as seven checkable tasks: pass-1 scope, conditions, eval gates, and what is left for the person | plan |
| `phase.py` | A phase "done" by feel; results and evals mixed together; no history. Separate `results.jsonl` and `evals.jsonl`, a report and a dashboard per phase | gate + log |
| `checks/` | Structure rules a regex can't see: tool contract (no student_id argument), nav count, loading coverage, counselor metrics | gate |
| `/phase` command, `infra-dev` | One phase per run, stop for review; infrastructure work needs its own tools and its own caution | orchestrate |
| `guard.py` phase rules | Agents attesting, waiving or closing their own phase; editing specs, logs or checks to turn red green | enforce |
| `dev/dev_db.py` | Agents running migrations or tests against the wrong database; no safe, repeatable way to stand up pgvector locally. Local-only, name-checked, exit 3 = unavailable | enforce + tool |
| `checks/sourced_data.py`, `tests/evals/outcomes.json` | Deadlines, definitions or costs shown to a student without a source; 'helpful' left as an adjective instead of 33 concrete add-only cases | gate + eval |
| `source-researcher`, `/refresh-sources`, `hooks/research_scope.py`, `research/allowed_domains.txt` | Facts students rely on go stale (93 curated links, no dates); web content is untrusted; student data must never leave in a search. Free keyless search, official domains only, writes confined to proposals, person approves | research + enforce |
| `phases/phase-7`, `docs/model-selection.md`, `infra/models/` | A model chosen by reputation instead of this app's evals; Qwen-specific code (token ratio, vision for scans) surviving a model change; scans sent to a chat model | gate + plan |
| `phase.py` order column, eval `model` field, accepted baselines | Evals that don't say which model they measured; later phases comparing against a model you no longer run; a phase that must come first sitting at the bottom of a numeric list | log |

## Ratchet log
Add one line per real failure: date, what the agent did, what now prevents it.

- 2026-11-11: model choice and local document parsing became phase 7 and run first; evals now record the model they ran on.
- 2026-11-11: roadmap needs real-time updates → source-researcher with scoped free web search; nothing reaches students unapproved.
- 2026-11-10: the app must do 'everything' for students → phase 3 (student outcomes), defined by outcomes.json; sourced_data.py refuses unsourced dates.
- 2026-11-10: vector memory became its own phase (2); migrations only through dev_db.py.
- 2026-11-10: need to develop the blueprint phase by phase with evidence → phases, phase.py, /phase, separate logs.
- 2026-11-10: context filling with eval output and lost at /clear → peek/evalrun/memory/session_start/read guards.
- 2026-11-10: staff code could start reading chat text without anyone noticing → invariant 4 in `eval_code.py`.
