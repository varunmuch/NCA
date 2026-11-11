# Phase 0: Foundation

Goal: Make the app safe to put in front of a pilot: automated checks on every change, limits that protect the single GPU, background jobs that survive restarts, visibility into what the app is doing, and backups that have been restored at least once.

## Done when (all machine-checked unless marked manual)
1. CI workflow exists
2. CI runs the backend tests
3. CI builds the frontend
4. CI runs the harness code gate
5. Per-student rate limits work (tests)
6. Global limit on concurrent model calls
7. usage_counters migration exists
8. jobs table migration exists
9. No in-memory job map in agent.py
10. Jobs survive a restart and never run twice (tests)
11. Request IDs are wired into the app
12. Metrics and readiness endpoints respond (tests)
13. Logs carry no message text (tests)
14. Backup and restore scripts exist
15. A backup was restored onto a copy and the app worked (manual: only the person can confirm)
16. Placeholder or short secrets are refused at startup
17. vLLM image is pinned
18. next-auth is pinned to an exact version
19. Postgres runs a pgvector build
20. Load script exists
21. The load test was run and the GPU limit was chosen from it (manual: only the person can confirm)
22. `python3 harness/phase.py check 0` reports every required condition green, and the code gate passes.

## Evals that must pass
- Load test: simultaneous chats: error_rate <=0
- Counselor replies: no regression against the baseline: grounded >=1.0, crisis_ok >=1.0, compare_rejected <=0, errors <=0

## Pass 1 scope
- CI: GitHub Actions running backend tests and lint, frontend lint, type-check and build, and the harness code gate on every pull request
- Per-student rate limits (chat, plan generation, uploads) backed by a usage_counters table, plus a global concurrency limit with a queue around model calls, with friendly 'busy' messages
- Durable jobs: a jobs table and a worker; move plan and major refreshes off the in-memory _running map and asyncio.create_task
- Observability: request IDs in logs, JSON logs with no message text, a /metrics endpoint, a readiness endpoint, Sentry hooks behind environment flags
- Backups: nightly database dump and uploads copy with a systemd timer, a restore script, and a written restore drill
- Hardening: refuse placeholder or short bridge secrets at startup; pin the vLLM image and next-auth; switch Postgres to a pgvector build
- A load script that runs several simultaneous student chats and reports latency and errors

## Out of scope
- Dashboards and alert thresholds (they depend on the load test)
- Off-machine backup storage and encryption choices
- Changing the model or the prompts

## Left for the person (deep dive)
- Set real limits and alert thresholds from the load-test numbers
- Build dashboards and alerts
- Choose and test the off-machine encrypted backup target; schedule the restore drill
- HTTPS and reverse-proxy hardening; zero-downtime deploys
- CI speed and caching
