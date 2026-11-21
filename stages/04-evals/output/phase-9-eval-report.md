# Phase 9 Eval Report

Date 2026-11-21. Phase 9 adds no model step; its bars are tests (`tests/test_hardening.py`)
and the earlier suites stay as they were.

**Gate: PASS.** Accepted under Mani's 2026-11-19 rule.

| Bar (brief) | Test | Result |
|-------------|------|--------|
| Kill: duplicate moves, emails or bookings after a crash | a crash after the score model call, then re-run: one move, one score row. A call ended without the move: the sweep moves it once, and a second sweep does nothing. Earlier: the crash after the email provider accepted (phase 5) and the slot race (phase 8) | 0 duplicates |
| Dead letter: failed jobs not recorded | the last try is recorded, earlier tries are not; retry moves it on; a second retry is refused | 0 missed |
| Rate limit: requests over the limit served | applications and call turns over the limit get 429; the recruiter's token is not limited | 0 served |
| Idempotency audit | every side effect (outbox, audit, call links, call attempts, turns, reports, bookings, inbox messages) has a unique key in Postgres | all present |
| Earlier suites | the fast suite and 420 backend tests; 13 browser tests | unchanged, passing |
