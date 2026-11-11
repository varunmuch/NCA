# Blueprint (condensed)

The full blueprint lives in claude.ai; this is the version Claude Code reads. The phases in `harness/phases/*.json` are the executable form. When this file and a phase spec disagree, the spec wins.

## Goals, in priority order

1. Every student gets their own vector memory (pgvector) that records conversations, keeps history, and is retrieved with RAG every turn.
2. The app does everything a student needs, starting with knowing exactly what to do next; careers that fit; college and costs; getting unstuck (`docs/student-outcomes.md`).
3. Production readiness before real students use it.
4. A simpler, smoother UI: remove decorative and duplicate widgets.
5. An agentic backend: a bounded loop of typed tools with create, read, update and delete.

## Where the code is today

- The counselor makes one structured model call per message and gets a list of requests (`add_step`, `save_career`, `set_goal`, `update_profile`, ...). An `if/elif` block in `counselor_service.py` runs them. Arguments are strings. What to look up is decided before the model speaks (regex in `info_needs.py`, keyword matching for careers). Background jobs live in memory (`agent.py` `_running`).
- Retrieval is Postgres full-text over the student's own document chunks plus keyword matching over the career catalog. No embeddings.
- The model server has a 16,384-token window (`--max-model-len`), one GPU (A100 40 GB). Guided JSON works; tool-call parsing is not enabled. Today's model is Qwen2.5-VL-32B (AWQ), served as `cie-vl`; scanned PDFs are transcribed by sending page images to it (`document_service._vision_transcribe_pdf`), and `llm.py` assumes Qwen's characters-per-token ratio.
- Frontend: Home stacks seven blocks including a spinning cube and an animated landscape; the counselor has three entry points; no `loading.tsx` files.

## Phases (one task each; see `harness/phases/`)

| # | Name | Gate (summary) |
| --- | --- | --- |
| 7 | Model and documents | Choose the model by measurement (one model for everything students see: Gemma 3 12B first, Mistral Small 3.2 24B if the evals demand it, Qwen as fallback); a model probe; a local document parser (Docling with Tesseract, no network) that replaces the vision path; grades confirmed by the student; optional background-only second model. Run first |
| 0 | Foundation | CI, per-student limits and GPU queue, durable jobs, observability, backups with a restore drill, pinned versions, secrets guard, load test |
| 1 | Simpler UI | 4-item navigation, one Next Step card, one chat, Profile tabs, loading skeletons on every route, reduced-motion rule, axe scan, Lighthouse targets |
| 2 | Memory store | Vector memory wired into the counselor (write path, worker, read path), backfill, memory API and UI, knowledge index, retrieval evals |
| 3 | Student outcomes | Next Step engine (one clear, small, sourced step; chat and Home agree), "why this fits you" reasons, sourced college cost ranges, stuck handling and a glossary, and a living roadmap (you are here, sourced and reviewed updates, refresh that keeps progress); 41 seed eval cases |
| 4 | Agent core and tools | Typed tool framework, first 20 tools, bounded loop behind `CIE_AGENT_LOOP`, confirm and Undo, taint rule, routing and write-safety evals; tools wrap the phase 2 and 3 engines |
| 5 | Supervised pilot | Kill switch, export and delete, crisis escalation per school policy, pilot metrics, runbook, school sign-off |
| 6 | More tools | Remaining tool groups (about 60 in total), reminders, allow-listed official sources, an opt-in `web_lookup` tool, optional isolated staff assistant |

Recommended order: 7, 2, 0, 1, 3, 4, 5, 6 (`phase.py status` shows it). Phases 7, 0, 1 and 2 can start now; 3 needs 1 and 2; 4 needs 2 and 3.

## Vector memory (phase 2) in one paragraph

`messages`, `conversations` and `student_facts` stay the source of truth. `memory_chunks` holds derived turns, summaries and confirmed facts as vectors plus full-text, one logical store per student, isolated by an explicit student ID in every query and by row-level security (the app connects as `cie_app`; owners and superusers bypass RLS). Old summaries and fact values become `superseded` history; forgetting deletes. No approximate index on this table: exact search over one student's rows measured about 10 ms. `knowledge_chunks` is shared, read-only to the app, and the only table with HNSW. Search is hybrid (vector plus full-text, reciprocal rank fusion) and requires the current embedding model name. Details: `backend/db/memory_store/README.md`.

## Agent loop (phase 4)

Per message: (1) crisis check in code, tools off if flagged; (2) stable context: rules, short profile and plan summary; (3) a router exposes 6 to 10 tool schemas, because the window is small; (4) loop of at most 5 steps and a time budget: validate arguments, the server injects the student ID, reads in parallel, writes by tier, errors returned as observations; (5) grounding check on the answer; (6) stream events and store a compact trace. Start with a guided-JSON step schema (`tool_call`, `ask_student`, `final`); trial native tool calling behind a flag later.

## Tool tiers

| Tier | Covers | Behavior |
| --- | --- | --- |
| T0 | Reads, searches, navigation | Runs at once |
| T1 | Add or tick a step, save a career, log hours, propose a memory fact | Runs at once, appears in Updates, has Undo |
| T2 | Set a goal or target college, overwrite or restore a plan, change grades or tests, delete a document | Saved as `proposed`; confirm card with before and after; runs only on the student's tap |
| T3 | Delete account, export data, share with staff or parents, send email or text | Never an agent tool; Settings with a fresh sign-in |

Tool contract: no student ID argument; typed arguments, unknown fields rejected; one result shape `{ok, summary, data, ui_action?, undo_token?, error?}`; errors are observations; idempotency keys and soft delete; at most 3 writes per turn; logs carry no text. Tools live in `backend/app/agent/tools/` as `@tool(name=..., tier=..., group=...)`; `harness/checks/tool_contract.py` enforces it.

First 20 tools: `get_profile`, `update_profile_field`, `search_careers`, `get_career`, `get_pay_outlook`, `save_career`, `set_goal`, `search_colleges`, `get_college`, `find_scholarships`, `get_plan`, `add_step`, `update_step`, `complete_step`, `remove_step`, `revise_plan`, `search_knowledge`, `search_my_documents`, `ask_student`, `open_page`. Full catalog (about 70 in 15 groups) grows in phase 5: profile and memory, documents, academic record, careers, saved careers and goal, colleges and aid, plan and steps, service hours, courses and majors, quiz, deep dives, retrieval, conversation and UI, reminders, official sources.

## Safety (enforced in code)

- Text from documents, retrieved pages or memory can never authorize a write; if such text is in the context of a step proposing a write, raise that write's tier by one.
- The crisis path runs before the loop; tools are off.
- Claims of action come from code: say something was done only when the tool returned `ok: true`.
- Every agent write is visible in Updates and either reversible or confirmed; memory facts stay "suggested" until the student confirms; students can pause, view, correct and delete their memory.
- Logs, traces and retrieval records hold no message or document text.
- Staff tools are a separate registry and never read chat messages.

## UI target (phase 1)

Four destinations: Home, Explore, My Path, Profile (Settings, Help and the staff dashboard in an account menu; five tabs on phones). Home: one Next Step card, a five-stage stepper, an Updates drawer, one "pick up where you left off" row. One docked chat. Profile tabs: About me, Grades and tests, Documents, Interest quiz, What your counselor remembers. Remove: the cube, the landscape, the hero confetti, the pop-up bubble, the sidebar promo card, duplicate cards. Every route gets a loading skeleton; one global reduced-motion rule.

## Real-time information (free web search)

The free, keyless DuckDuckGo MCP server (`duckduckgo-mcp-server`, MIT, pinned to 0.7.0) is attached to one agent only: `source-researcher` (inline `mcpServers` in its frontmatter, so its tools never load into the main conversation). Page reads are limited to the official domains in `harness/research/allowed_domains.txt`; queries cannot contain emails or ID-like numbers; the agent can write only to `harness/research/proposals/`. `/refresh-sources` runs it, shows a table of proposals, and applies only what the person approves, through `backend-dev`, into data files that carry `source`, `url` and `as_of` (`harness/checks/sourced_data.py` enforces it). Web content is untrusted data. The server scrapes DuckDuckGo's HTML endpoint, so it can break or be rate-limited, and snippets are leads, never facts. In the app, live lookup is an opt-in phase 6 tool; the local model has no MCP client of its own, so the tool connects to the same search server through an MCP client library.

## Decisions still open (the person's)

Embedding model and dimension (default 384); the chat model (decided in phase 7 by measurement, one model for everything students see; keep it local); tool calling method (start with guided JSON); crisis escalation with the school; retention period and parent notice; one school or several (decide before row-level-security migrations); reminders channel (in-app only first).
