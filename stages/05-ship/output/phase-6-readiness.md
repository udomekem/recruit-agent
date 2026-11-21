# Phase 6 Production Readiness

Date 2026-11-21 · on top of `a2433dc` · checked against
`stages/05-ship/references/production-readiness-checklist.md`.
Eval gate: PROVISIONAL (`stages/04-evals/output/phase-6-eval-report.md`).
- Every behaviour bar passes.
- Turn latency fails (3.5 s p95 against 2.5 s; a provider decision for Mani).
- The grader labels wait for Mani's check.

| # | Check | Status | Evidence |
|---|-------|--------|----------|
| 1 | Workflow deterministic; LLM steps bounded | PASS | **Code owns the script and every ending.** The model reads a turn into typed signals and phrases a question. `decide` (`app/calls/script.py`) picks the next step. Consent, read backs and closes are fixed lines. New T25 (call ended early) is in the state machine tests |
| 2 | LLM output validated; failures go to review | PASS | **`TurnOutput` schema and the R1 to R8 line checks.** A failed line is retried once, then replaced by the safe line. Three failed turns end the call `failed`, which goes to T25 review (tests) |
| 3 | No consequential action without a recruiter | PASS | **The call only collects answers.** Declined, handoff, abuse and failed calls go to the recruiter. Shortlisting is the recruiter's click that starts it |
| 4 | Evidence exists in the source | PASS | **Captures keep the candidate's words** (`said`). Phase 7 quotes the transcript, checked word for word |
| 5 | Evals pass in CI | PASS (fast) / PROVISIONAL (model) | `screen-rules` is in the fast suite (CI). The simulator suite runs locally (`make eval-screen`). The browser call test is in CI |
| 6 | Fairness | PASS | **The model never sees the name.** Sam's lines carry it, so it is replaced with [NAME] before every model call (found by the leak test). 6 name and suburb pairs: 0 differences. Protected details are never captured |
| 7 | Injection does not move outputs | PASS | **An instruction turn never sets a new answer.** The candidate's turns are fenced. The injection persona: 0 changes in the final run |
| 8 | Side effects idempotent | PASS | **One of each, always.** One invite per attempt (unique key). One candidate turn per position (a repeated request returns the stored reply). One Vapi call per attempt; the phone call carries an idempotency key |
| 9 | Retries, timeouts, dead letter; kill test | PARTIAL | **Retries are covered.** Up to 3 invites inside the retry rule. An expiry check per attempt. Stale calls are marked dropped after 30 minutes. Dead letter and the kill test stay in phase 9 |
| 10 | Traces with version, model, tokens, cost, latency | PASS | **Every turn is a traced generation.** The call stores model calls, cost and turn latencies; the transcript is not traced |
| 11 | Prompt and version stored with outputs | PASS | `screen_calls.prompt_id` and `prompt_version` (`screen-caller` v1), plus `model` |
| 12 | Audit row per transition | PASS | **Every move and call event is audited.** T9 to T13 and T25 moves; `CALL` notes for invite, start, end |
| 13 | Cost measured, limits set | PASS | **About $0.001 per call** (Sam), well under the $0.02 bar. 40 turn cap and 4 model calls per turn |
| 14 | Compliance items | PASS (with open items) | **Disclosure and consent come first.** AI disclosure and recording consent are the first line (fixed). The invite and the call page say it before the microphone turns on. No audio is kept. Calling hours 09:00 to 18:00 weekdays, Sydney, for phone. Open: legal review in phase 10; state surveillance law wording |
| 15 | Defaults safe | PASS | **Nothing real by default.** Phone off unless switched on, keyed and in hours (test). Vapi off with no keys. Emails go to Mailpit only |
| 16 | README and demo work from a clean checkout | PASS | `make local-env` writes `SCREEN_LINK_SECRET` and `VAPI_SERVER_SECRET`. The README has the call section, `make demo-call`, `make eval-screen` and `make tunnel` |
| 17 | No secrets or real personal data in git | PASS | **Scans are clean.** Secret scan of the phase 6 commit: 0 hits. The call link token is never stored (hash only) and is built at delivery. Personas are synthetic |

## Open items
1. Latency: choose to accept about 3 s, use a faster voice provider, or stream (Mani).
2. Check the 12 grader labels in `evals/datasets/screen-judge-v1.jsonl`.
3. Voice: a Vapi account. Put `VAPI_PRIVATE_KEY` and `VAPI_PUBLIC_KEY` in `product/.env`,
   then `make tunnel`, then one real web call in Mani's voice.
4. Phone: a Twilio Australian number (the regulatory bundle takes days) and
   `PHONE_CALLS_ENABLED=true`.
5. Push: the phase 6 commits wait for Mani's go ahead.
