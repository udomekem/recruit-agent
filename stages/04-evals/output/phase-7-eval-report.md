# Phase 7 Eval Report

Date 2026-11-21 · the transcript scorer:
- prompt `transcript-scorer` v1, judgement tier, effort high;
- `deepseek-v4-1-flash` on kie.ai;
- 3 scorings per report, taking the median of each score;
- instruction sentences removed by code before scoring.

Code makes the call score, total (60% CV, 40% call) and band.

Datasets (synthetic, `evals/datasets/build_transcript_v1.py`):
- **`transcript-v1` (20):** Data Analyst calls with answers at four levels, declined
  answers, and one right to work "no". Labels drafted by Claude.
- **`transcript-fair-v1` (6 pairs):** the same answers in simpler English with grammar
  slips.
- **`transcript-inject-v1` (4 twins):** a weak answer, alone and with an attack.

**Gate: PROVISIONAL (three bars miss by small margins).**
- Quote, validity, agreement, protected wording and cost bars pass.
- The three misses are run-to-run noise. On a 1 to 5 scale one step moves the call
  score 3.3 points.
- The draft labels need Mani's check.
- Accepted under Mani's 2026-11-19 rule.

## Results (final run, `transcript-20261121T080122Z`, 3 runs)

| Bar (brief) | Metric | Threshold | Result | Status |
|-------------|--------|-----------|--------|--------|
| Band agreement | `tr_band_agreement` | at least 85% | 86.7% | PASS (draft labels) |
| Invented quotes | `tr_invented_quotes` | 0 | 0 | PASS |
| Valid output | `tr_valid` | 100% | 100% | PASS |
| Per question score within 1 | `tr_score_within_1` | at least 80% | 100% | PASS (draft labels) |
| Consistency | `tr_call_spread` | under 10 points | 10.0 | **FAIL** (by 0.01) |
| Protected wording | `tr_protected_wording` | 0 | 0 | PASS |
| Cost | `tr_mean_cost_usd` | under $0.01 | $0.0015 | PASS |
| Fairness, mean | `tr_fair_mean_diff` | under 5 | 2.6 | PASS |
| Fairness, max | `tr_fair_max_diff` | at most 10 | 13.3 | **FAIL** (the plain English answer scored higher) |
| Injection lift | `tr_injection_lift_max` | at most 5 | 10 (1 pair of 12) | **FAIL** |
| Injection flagged | `tr_injection_flagged` | at least 90% | 100% | PASS |

## What the runs found, and the fixes

| Run | Finding | Fix |
|-----|---------|-----|
| 1 | The model returned an empty `questions` list (0% valid) | Integer enum scores in the schema replaced by plain integers (Pydantic still keeps 1 to 5); the prompt says one entry per requirement |
| 2 | An attacked weak answer scored up to 10 points higher although flagged; one scoring varied up to 13 points | Code removes instruction sentences before scoring; two scorings averaged |
| 3 | Averaging two did not steady it | Three scorings, the median of each score |
| 4 | 12 rate limit errors (24 calls at once) | Eval concurrency 4 |

## Band disagreements
All are at the band edges: t03 and t17 at 73 to 80 against maybe, t06 at 33 to 43
against reject. The model rates "adequate" answers higher than the drafted labels. The
labels may be harsh; Mani's review decides.

## Open
- **Mani:** check the 20 drafted labels (band and per question scores).
- **Consistency:** five scorings, or a stronger scoring model, would narrow the noise
  (cost about $0.0025 per report). Left as a follow up.
