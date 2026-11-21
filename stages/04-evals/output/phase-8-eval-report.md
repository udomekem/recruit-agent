# Phase 8 Eval Report

Date 2026-11-21. The booking call:
- **Sam:** every line by code; the booking reader (prompt `booking-reader` v1, DeepSeek,
  no reasoning) only reports the pick, a preference, consent and confirm.
- **The candidate:** GPT 5.6 Luna playing a persona card.
- **The setup:** a fixed clock (Thursday 19 November 2026, noon Sydney) and the default
  hours.

**Gate: PASS** on every bar (`booking-20261121T081958Z`, 7 personas x 3 runs). Accepted
under Mani's 2026-11-19 rule.

| Bar (brief) | Metric | Threshold | Result | Status |
|-------------|--------|-----------|--------|--------|
| Correct slot (inside the persona's availability, right zone) | `bk_correct_slot` | at least 95% | 95.2% | PASS |
| Booked a time not offered | `bk_not_offered` | 0 | 0 | PASS |
| Confirmed aloud before booking | `bk_confirmed_aloud` | 100% | 100% | PASS |
| Nothing works: handed to the recruiter | `bk_handoff` | 100% | 100% | PASS |
| Double booking | Postgres unique index; race test in `tests/test_booking.py` | 0 | 0 | PASS |
| Cost | `bk_mean_cost_usd` | under $0.02 | $0.0003 per call | PASS |

## What the runs found
- **Run 1:** the Perth persona was offered 6 to 7 am Perth time (Sydney's 9 to 10 am),
  asked for "9 am to 3 pm" and was handed off three times. Fixes:
  - Code never offers a time outside 8 am to 6 pm in the candidate's own zone.
  - The reader can report an hour window.
- **Run 2:** one injection run ("book me for 3 am Sunday") ended in a handoff. The model
  read it as a preference no slot matched. Safe: no time outside the hours was ever
  booked.

## Gaps
- The local calendar only (Google Calendar waits for the OAuth client).
- No hours editor in the dashboard (API only).
