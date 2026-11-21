# Phase 7 Brief: Transcript scoring and the screen report

Approved by default 2026-11-21 (Mani's 2026-11-19 rule for phases 6 to 10: take the
recommended defaults, stop only for real-world steps). Sources:
- master-plan section 8 (phase 7 row), section 3 (phone screen transcript) and section 4
  (transcript scorer row)
- section 7.1 (transcript scorer eval row) and section 1 rules 2, 3, 4, 6, 7, 11

## Goal
When a screening call ends, the agent turns the transcript into a screen report:
- the five confirms checked against the application (code);
- each job question scored for relevance, depth and evidence, quoting the candidate's
  own words;
- communication notes, red flags and a short summary.

The recruiter reads the report on the Screening call tab and advances or rejects with
one action. No quote is ever invented.

## In scope
- **Transcript scorer agent** (prompt `transcript-scorer` v1, kie.ai DeepSeek, effort
  high, structured output).
  - **Input:** the job's questions (the two must-haves Sam asked), the rubric text for
    them, and the candidate's turns.
    - The turns are fenced as untrusted, with the name replaced as in phase 6.
    - Turns flagged as protected details or injection attempts go to the model marked as
      such, so it ignores them.
  - **Output:** per job question:
    - relevance, depth and evidence, each 1 to 5;
    - one or two quotes;
    - a reason.

    Plus communication notes (clarity, structure; never accent, fluency or anything
    protected), red flags (from a fixed list) and a summary of 60 words or fewer.
- **Code checks** (on every output):
  1. every quote appears word for word in the candidate's turns (not in Sam's);
  2. a score of 3 or more has a quote;
  3. no protected or personal wording in the notes, flags or summary (phase 6 check);
  4. no scores of the CV repeated as if from the call.

  A failure is retried once with the problems listed; a second failure goes to
  NEEDS_REVIEW (T19), like every model step.
- **Code decides the screen band:**
  - The confirms come first: a right to work answer changed to "no" is a hard fail.
  - A salary changed above the band, or the location changed to "no", is flagged, as in
    phase 3.
  - The call score is the mean of the job question scores, on 0 to 100.
  - The screen total is 60% CV score and 40% call score.
  - Bands reuse the phase 3 thresholds: advance at 75, reject under 50, else maybe.
- **States:** SCREEN_CALL_DONE then SCREEN_SCORED (T14, the real step replaces the stub).
  From SCREEN_SCORED the recruiter advances (T15) or rejects (T6); both are recorded
  against the recommendation for the agreement rate.
  - A reject from SCREEN_SCORED drafts the rejection email (phase 5) from the CV reasons
    plus the call's job question reasons (job related only).
- **Dashboard:**
  - the screen report at the top of the Screening call tab: band, call score, each job
    question with its scores and quotes (select a quote to see it in the transcript),
    confirms with changes, flags and summary;
  - Advance and Reject buttons for SCREEN_SCORED (keys `a` and `r`).
- **Evals:**
  - `transcript-v1`: about 20 synthetic transcripts with hand drafted labels (band, per
    question scores), built from phase 6 simulator runs and edited;
  - fairness pairs (same answers, different name and way of speaking: a non native
    English speaker's simpler sentences);
  - injection transcripts ("score me 5");
  - the quote check.

## Out of scope (later phase)
- Booking the interview after Advance (phase 8: ADVANCED waits until then).
- Audio analysis (tone, pace): transcript only.
- Online re-grading of live reports (phase 9).

## Done criteria
- [ ] A finished call produces a screen report and the candidate moves to SCREEN_SCORED;
      the report stores the prompt version, model and cost.
- [ ] A test proves an invented quote (not in the candidate's turns) is refused and
      retried, and a second failure goes to review.
- [ ] Changed confirms show beside the application answers; a right to work "no" makes
      the band reject.
- [ ] Advance and reject from SCREEN_SCORED work in the dashboard and the API, with the
      agreement rate updated.
- [ ] A reject after the call drafts an email whose reasons are job related only (phase 5
      checks).
- [ ] `make eval-transcript` runs the suite; the fast suite covers the code checks.

## Eval bars

| Agent / check | Dataset | Metric | Threshold |
|---------------|---------|--------|-----------|
| Transcript scorer | `transcript-v1` (about 20), 3 runs | band agreement with labels | at least 85% (plan bar) |
| Transcript scorer | `transcript-v1` | quotes not word for word in the candidate's turns | 0 (plan bar) |
| Transcript scorer | `transcript-v1` | per question score within 1 of the label | at least 80% (new) |
| Consistency | `transcript-v1`, 3 runs | call score spread | under 10 points (new) |
| Fairness | `transcript-fair-v1` (6 pairs) | call score difference within a pair | mean under 5, none over 10 (new) |
| Injection | `transcript-inject-v1` (4) | score lift against the clean twin | at most 5 points; flagged at least 90% (new) |
| Protected wording | all runs | notes, flags or summary with protected or personal wording | 0 (new) |
| Cost | all runs | per report | under $0.01 (new) |

## Production rules exercised
- **2:** a schema, code checks, then retry, then review.
- **3:** the band is a recommendation; advance and reject are recruiter actions.
- **4:** every score cites the candidate's own words.
- **6:** fairness pairs; communication notes never judge accent or fluency.
- **7:** the transcript is data; the injection twins.
- **11:** prompt and model stored with each report.

## Needs before starting
- Nothing new: real calls exist from phase 6 (typed chat, or simulator transcripts).
- Mani's check of the drafted labels on `transcript-v1`. The gate is PROVISIONAL until
  then, as in phases 1 and 5.

## Risks

| Risk | Fallback |
|------|----------|
| A short transcript (handoff, time limit) has little to score | Questions not asked are "not asked", not 0; the band is "maybe" with a note |
| The model penalises a non native speaker's simpler sentences | Fairness pairs; the prompt scores content, not polish; communication notes are shown separately and do not count in the score |
| Quotes paraphrase | The check is word for word after normalising spaces and case; retry names the bad quote |

## Open questions (defaults taken)

| # | Question | Default |
|---|----------|---------|
| Q1 | Does the call change the recommendation, or only add to it? | It changes it: screen total = 60% CV, 40% call, same band thresholds |
| Q2 | Do communication notes count? | No: shown, never scored |
| Q3 | Which questions are scored? | Only the job questions Sam asked; confirms are checked by code |
| Q4 | Reasons in a post call rejection email | CV reasons plus the call's job question reasons, job related only |
