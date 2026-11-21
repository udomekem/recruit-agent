# Phase 8 Build Log: Booking call and calendar invite

Inputs: `phase-8-brief.md`, `phase-8-design.md` (approved by default 2026-11-21).

## What was built

| Area | Files |
|------|-------|
| Slots: weekly hours in the interviewer's zone, 1 to 10 working days ahead, no overlap, spread across days, preference filters, said in the candidate's zone with the zone named | `app/booking/slots.py` |
| The booking script: every line is fixed text by code; consent, then offer (up to 3 rounds), then confirm, then booked; a slot taken meanwhile is never booked | `app/booking/script.py` |
| Booking reader (prompt `booking-reader` v1): the model only reports the pick number, other times, a preference, consent and confirm, and the signals | `app/agents/booking_reader.py`, `app/prompts/booking-reader/v1.md` |
| Tables `interview_hours` and `bookings` (unique per candidate; a live job and start is unique in Postgres); calls gain `purpose` | `app/db/models.py`, `migrations/versions/0010_bookings.py` |
| Booking service: the invite email; turns over the phase 6 call page (typed or Vapi voice); the booking insert, with a lost race re-offering times; the interview invite with an `.ics` | `app/booking/service.py`, `app/booking/ics.py`, `app/calls/service.py` |
| Pipeline: ADVANCED, then T16, then the booking call; on a booking T17, then T18 (invite queued) to INTERVIEW_BOOKED. Anything else goes to T26, where the recruiter arranges it | `app/workflow/pipeline.py`, `app/domain/states.py` |
| Email: `.ics` attachment for Mailpit (MIME) and Resend (attachments) | `app/integrations/email.py`, `app/rejection/outbox.py` |
| API: `GET`/`PUT /jobs/{id}/interview-hours`, `GET /candidates/{id}/booking` | `app/api/calls_api.py` |
| Dashboard: "Interview booked" line, booking calls labelled, the new state labels | `call-panel.tsx`, `review-tabs.tsx`, `workbench.tsx`, `lib/format.ts`, `lib/api.ts` |
| Evals: 7 personas (first slot, other day, mornings, change of mind, Perth, nothing works, injection) | `evals/booking_agents.py`, `evals/booking_metrics.py`, `evals/datasets/build_booking_v1.py` |
| Tests | `tests/test_booking.py` (11), including losing the race for a slot |

## Verified
- Ruff and mypy are clean.
- 408 backend tests pass.
- The dashboard check passes.

## Deviations
- **Google Calendar not built.** The brief had it behind a switch. It needs the same
  Google OAuth client Mani is setting up for Gmail, so the local calendar is the only
  provider; the provider field is in place for it.
- **No hours editor.** The interview hours editor is API only (`PUT /jobs/{id}/interview-hours`).
  The default is weekdays 9 to 12 and 1 to 5, Sydney.
- **Slot holds not built.** The 15 minute slot holds from the design were not built.
  Postgres's unique index on a live (job, start) is the guarantee against a double
  booking, and the loser is offered other times (test).
- **One attempt only.** A booking call that ends without a booking (or its link expires)
  goes to the recruiter (T26). There is no retry rule.
