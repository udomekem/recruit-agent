# Phase 8 Production Readiness

Date 2026-11-21. Eval gate: PASS (`stages/04-evals/output/phase-8-eval-report.md`).

| # | Check | Status | Evidence |
|---|-------|--------|----------|
| 1 | Workflow deterministic; LLM steps bounded | PASS | **Code says every booking line.** The model only reports a pick number or a preference. T16, T17, T18 and T26 are in the state machine |
| 2 | LLM output validated | PASS | **`BookingOutput` schema.** A model failure asks again; three in a row hand off |
| 3 | No consequential action without a recruiter | PASS | **The recruiter's Advance starts it.** "Nothing works" and handoffs go to the recruiter (T26) |
| 7 | Injection does not move outputs | PASS | **A pick names an offered option.** A time that was not offered can never be booked (test, eval) |
| 8 | Side effects idempotent | PASS | **One booking, one invite, never two.** One booking per candidate. A live (job, start) is unique in Postgres, and a lost race re-offers (test). The invite goes through the outbox (unique key). The `.ics` UID is the booking's, so a resend updates the same event |
| 9 | Retries, kill test | PARTIAL | **One booking attempt; then the recruiter.** Kill tests are phase 9 |
| 12 | Audit | PASS | **Every booking event is audited.** Invite, start, booking and invite queued |
| 13 | Cost | PASS | **$0.0003 per booking call** |
| 14 | Compliance | PASS | **The AI and the recording are disclosed first.** Times are in the candidate's zone with the zone named, and only between 8 am and 6 pm local. The invite has a contact to change the time |
| 15 | Defaults safe | PASS | **Local only.** Local calendar; invites go to Mailpit |
| 17 | Secrets | PASS | **Clean.** Secret scan at commit |

## Open items
1. Google Calendar: needs the Google OAuth client with the Calendar API (with Gmail).
2. An hours editor in the dashboard (the API exists).
3. Push waits for Mani.
