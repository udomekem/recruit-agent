# Phase 9 Brief: Hardening and online evals

Approved by default 2026-11-21 (Mani's 2026-11-19 rule). Sources:
- master-plan section 8 (phase 9 row) and section 7.2 (online evals)
- section 1 rules 8, 9, 10, 13
- the open items left in phases 5 to 8 (dead letter, kill test, rate limits)

## Goal
The pipeline survives crashes and abuse:
- A worker killed mid step, or mid call, recovers without losing or repeating work.
- Failed jobs land in a dead letter list a recruiter can retry.
- Public endpoints are rate limited.
- The dashboard shows cost per hire and the live quality numbers: agreement rate,
  guardrail hit rates and weekly re-grading.

## In scope
- **Dead letter queue:**
  - a `failed_jobs` table: job kind, the arguments (ids only), error, attempts, first
    and last seen;
  - written when arq gives up on a job (max tries) or a step raises past its retries;
  - a "Failed jobs" list on the To do page with Retry (re-queues the same job id
    scheme) and Dismiss; audited.
- **Kill tests (CI):**
  - a test kills the worker process in the middle of a step (after the model call,
    before the move) and restarts it. The candidate moves exactly once and nothing is
    sent twice.
  - the same for an email delivery and an expiry check.
- **Idempotency audit:** a test that lists every side effect (outbox kinds, calls,
  bookings) and asserts each has a unique key, with a duplicate test per kind.
- **Rate limits** (Redis, fixed window) on the public routes: the apply page, the call
  page and its turns, and the Vapi route. Per IP and per call token.
  - The limits are 10 applies an hour per IP, 120 turns an hour per call, and a burst of
    5 a second.
  - A limit answers 429 with a plain message.
- **Cost per hire** (dashboard): model cost per candidate summed across every stage
  (parse, score, match, rejection, calls, report, booking), per job, per stage, and per
  interview booked. All numbers already stored; a new API endpoint and an Insights page.
- **Online evals:**
  - agreement rate per stage (cv and screen);
  - guardrail hit rates: redaction counts, injection flags, reply check failures and
    safe lines used, rejection check failures, signals ignored;
  - a weekly re-grade job (arq cron, Monday 6 am Sydney). It samples 20 recent rejection
    emails and 10 call transcripts, grades them with the GPT judges (phases 5 and 6),
    stores the results, and shows the trend.
  - The cron is off unless `ONLINE_EVALS_ENABLED=true` (it spends money).
- **Data deletion by retention:** a daily job erases candidates 12 months after their
  job closed (the collection notice promise), reusing the erasure path; audited.

## Out of scope
- Public hosting, a sandbox tenant and OTP for strangers (phase 10).
- Alerting to external services (pager, email to the team): the numbers are on the
  dashboard.

## Done criteria
- [ ] Kill tests pass in CI: exactly one move, one email and one booking after a kill at
      each point.
- [ ] A failing job ends in `failed_jobs`; Retry moves it on; both are audited.
- [ ] The rate limits answer 429 and reset (tests with a fixed clock).
- [ ] The Insights page shows cost per stage and per booked interview, the agreement
      rates and the guardrail rates.
- [ ] `make regrade` runs the weekly re-grade once by hand; results are stored and shown.
- [ ] The retention job erases a candidate whose job closed 12 months ago, and keeps one
      at 11 months (test).

## Eval bars

| Check | Metric | Threshold |
|-------|--------|-----------|
| Kill tests | duplicate moves, emails or bookings after a kill | 0 |
| Dead letter | failed jobs not recorded | 0 |
| Rate limit | requests over the limit that are served | 0 |
| All earlier suites | bars | unchanged |

## Production rules exercised
- **Rule 8:** the idempotency audit.
- **Rule 9:** the dead letter queue and the kill tests.
- **Rule 10:** the online metrics.
- **Rule 13:** cost per hire and rate limits.

## Needs before starting
Nothing new. The weekly re-grade spends a little on kie.ai when switched on.

## Open questions (defaults taken)

| # | Question | Default |
|---|----------|---------|
| Q1 | Rate limits | 10 applies an hour per IP; 120 turns an hour per call; a burst of 5 a second |
| Q2 | Re-grade sample | 20 emails and 10 transcripts a week, off by default |
| Q3 | Retention | 12 months after the job closes (as the notice says) |
