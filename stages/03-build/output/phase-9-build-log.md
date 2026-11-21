# Phase 9 Build Log: Hardening and online evals

Inputs: `phase-9-brief.md` (approved by default 2026-11-21). The design was folded into
the brief (no new agent).

| Area | Files |
|------|-------|
| Rate limits: fixed windows in Redis (memory in tests). 10 applications an hour per address, 120 call turns an hour per link, a burst of 5 a second. The recruiter's token is not limited (the demo seed). Answers 429 with Retry-After | `app/security/ratelimit.py`, `app/api/main.py`, `intake_api.py`, `calls_api.py`, `scripts/demo_seed.py` |
| Dead letter: a job failing its last try is recorded in `failed_jobs` (ids only); Retry re-queues it, Dismiss closes it | `app/workers/worker.py`, `app/ops/ops.py`, `app/api/ops_api.py`, `app/workflow/pipeline.py` |
| Call sweep (every 10 minutes): finishes a call that ended without moving its candidate, for a crash between the last turn and the move | `app/ops/ops.py`, `pipeline.sweep_calls`, worker cron |
| Retention (daily): erases applications 12 months after the job closed, through the normal erasure | `pipeline.retention`, worker cron |
| Insights: cost per stage, per candidate and per booked interview; agreement rate per stage; guardrail counts; weekly re-grades | `app/ops/insights.py`, `GET /insights`, `dashboard/app/(app)/insights/page.tsx`, nav |
| Weekly re-grade with the GPT judges (scores only), off unless `ONLINE_EVALS_ENABLED`; `make regrade` | `app/ops/regrade.py`, worker cron, `Makefile` |
| Tables `failed_jobs` and `online_evals` | `app/db/models.py`, `migrations/versions/0011_hardening.py` |
| Tests | `tests/test_hardening.py` (9): rate limits, the dead letter and retry, two kill tests, retention at 13 and 11 months, the idempotency audit of every side effect key, Insights |

## Found and fixed
- **Retrying a failed job didn't save its status.** The row was detached from the session
  before the commit, so a second retry was accepted. Fixed (test).

## Verified
- 420 backend tests pass.
- 13 of 13 browser tests pass against the rebuilt stack.
- Ruff and mypy are clean.

## Deviations
- **No real process kill in CI.** The kill tests simulate the crash in process (an
  exception at the exact point: after the model call, before the move; or after the
  call's last turn), then re-run the job or the sweep.
- **No alerting.** Failed jobs and the guardrail numbers are on the Insights page only.
