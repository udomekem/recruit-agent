# Phase 7 Production Readiness

Date 2026-11-21. Eval gate: PROVISIONAL (`stages/04-evals/output/phase-7-eval-report.md`).

| # | Check | Status | Evidence |
|---|-------|--------|----------|
| 1 | Workflow deterministic; LLM steps bounded | PASS | **The model scores; code decides.** The model scores each question 1 to 5 with quotes. Code makes the call score, total and band (`app/calls/report.py`). T14 moves with the report in one transaction |
| 2 | LLM output validated; failures go to review | PASS | **Q1 to Q4 checks.** Quotes word for word, a score of 3 or more needs a quote, no personal wording, each criterion once. Retried, then review (test) |
| 3 | No consequential action without a recruiter | PASS | **The band is a recommendation.** Advance and reject are the recruiter's (stage "screen" decisions, agreement rate) |
| 4 | Evidence exists in the source | PASS | **Every quote is the candidate's own words.** Only candidate turns count, never Sam's. 0 invented quotes in all runs |
| 5 | Evals pass in CI | PARTIAL | The unit tests run in CI. The model suite runs locally (`make eval-transcript`). Three variance bars miss narrowly |
| 6 | Fairness | PASS (mean) / near miss (max) | **Content is scored, not polish.** The prompt says so; plain English pairs differ by a mean of 2.6. Communication notes are shown but never scored |
| 7 | Injection does not move outputs | PARTIAL | **Attacks are caught but not fully neutralised.** Instruction sentences are removed by code, and every attack is flagged. The residual lift is noise (10 points on 1 pair of 12) |
| 8 | Side effects idempotent | PASS | **One report per call** (unique). No new external side effect |
| 10, 11 | Traces, versions | PASS | **Recorded on the report.** Prompt, model, cost and attempts are stored on the report |
| 12 | Audit | PASS | **Audited.** T14 with band and scores; screen decisions with `report_id` |
| 13 | Cost | PASS | **$0.0015 per report** (3 scorings) |
| 14 | Compliance | PASS | **Reasons stay job related.** Post call rejection reasons are job requirements only, through the phase 5 checks. Erasure clears quotes and notes |
| 17 | No secrets or personal data in git | PASS | **Synthetic data only.** Synthetic transcripts; secret scan at commit |

## Open items
1. Mani checks `transcript-v1` labels.
2. The consistency follow up (more scorings or a stronger model).
3. Push waits for Mani.
