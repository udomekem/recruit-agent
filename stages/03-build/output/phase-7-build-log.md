# Phase 7 Build Log: Transcript scoring and the screen report

Inputs: `phase-7-brief.md`, `phase-7-design.md` (both approved by default 2026-11-21
under Mani's 2026-11-19 rule). Built 2026-11-21.

## What was built

| Area | Files |
|------|-------|
| `screen_reports` table; `decisions.stage` (cv or screen) and `report_id` | `app/db/models.py`, `migrations/versions/0009_screen_reports.py` |
| Transcript scorer (prompt `transcript-scorer` v1, judgement tier, effort high). The code checks Q1 to Q4: quotes word for word from the candidate's turns (4 words or more), a score of 3 or more needs a quote, no personal wording, each asked criterion once | `app/agents/transcript_scorer.py`, `app/prompts/transcript-scorer/v1.md` |
| Report code: the confirms checked against the application, question points, call score, total (60% CV, 40% call), band, reasons, flags | `app/calls/report.py` |
| The step SCREEN_CALL_DONE to SCREEN_SCORED (T14) with the report in the same transaction; review after two failures | `app/calls/report_step.py`, `app/workflow/pipeline.py` |
| Advance and reject after the call, recorded against the report's band (stage "screen"); "advance" counts like "shortlist" for overrides. Real candidates wait at ADVANCED for phase 8 (no stub booking) | `app/api/main.py`, `app/workflow/decisions.py`, `app/scoring/agreement.py`, `app/workflow/pipeline.py` |
| A reject after the call names the weakly evidenced requirements first (the phase 5 checks unchanged) | `app/rejection/step.py` |
| Erasure clears quotes, notes and summary; the numbers stay | `app/calls/service.py` |
| Recruiter view: the report in the Screening call tab; Advance (`a`) and Reject (`r`) for screened candidates | `call-panel.tsx`, `review-panel.tsx`, `workbench.tsx`, `actions.ts`, `lib/api.ts` |
| Evals: datasets (20 calls, 6 plain English pairs, 4 injection twins), agent, metrics, suite `make eval-transcript` | `evals/datasets/build_transcript_v1.py`, `evals/transcript_agents.py`, `evals/transcript_metrics.py`, `evals/suites.toml` |
| Tests | `tests/test_report.py` (10) |

Phase 6 fixes made alongside:
- A yes to going ahead beats a "later" signal in the same turn (final phase 6 eval run).
- An instruction turn may confirm the application answer.

## Verified
- Ruff and mypy are clean.
- 394 backend tests pass.
- The dashboard type check, unit tests and secret check pass.
- The scorer sees only the candidate's turns, never Sam's lines or the name (test).

## Deviations
- No fast suite rule set for phase 7: the quote and band rules are covered by the unit
  tests, which run in CI.
- No browser test for the report. CI has no model key, so a call can't be scored there;
  the backend tests cover the report and the advance.
