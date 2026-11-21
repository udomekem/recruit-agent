# Phase 8 Brief: Booking call and calendar invite

Approved by default 2026-11-21 (Mani's 2026-11-19 rule). Sources:
- master-plan section 8 (phase 8 row) and section 4 (booking caller row)
- section 7.1 (booking caller eval row) and section 1 rules 1, 2, 3, 8, 12

## Goal
When the recruiter advances a candidate after the screen, Sam books the interview. It
offers real free times from the interviewer's calendar, confirms the chosen time aloud
(or in the chat) before booking, and books it. The candidate gets a calendar invite.
- A retry never books twice.
- A time never double books.
- Times are always in the candidate's time zone.

## In scope
- **Calendar providers behind one interface (Q1):**
  - `local`, the default: the interviewer's working hours and existing bookings are kept
    in our database (a recruiter sets the weekly hours per job). The invite is an
    `.ics` file emailed through the phase 5 outbox (Mailpit locally).
  - `google`: free/busy and event creation through the Google Calendar API, using the
    same Google Cloud OAuth client as Gmail (calendar scopes). Built and tested against
    recorded responses; off until the client exists.
- **Slots (code):**
  - 45 minute interviews, inside working hours;
  - at least 1 working day ahead, within 10 working days;
  - never overlapping a booking or a busy block.
  - Code offers at most 3 slots at a time and holds them for 15 minutes (a hold row) so
    two candidates cannot take the same one.
- **Booking conversation (Sam, prompt `booking-caller` v1)** on the same call brain and
  channels as phase 6 (link in an email, typed chat or Vapi voice). The steps:
  1. greeting with AI disclosure, and consent if the call is recorded;
  2. offer slots;
  3. the candidate picks, or asks for other times (up to 2 more rounds), or gives a
     preference ("Tuesday afternoon");
  4. confirm the slot aloud with the date, time and time zone;
  5. book;
  6. close.

  The model only reads which offered slot (by number) or what preference. Code maps it
  to a real slot and never books a time it did not offer. "None of these work" after 3
  rounds hands off to the recruiter.
- **Time zones:**
  - The candidate's time zone comes from their location (an AU state), or is asked.
  - Slots are said in the candidate's zone with the zone named ("10 am Sydney time").
  - Stored in UTC.
- **States:**
  - ADVANCED to BOOKING_CALL_QUEUED (T16, the invite);
  - BOOKING_CALL_QUEUED to BOOKING_CALL_DONE (T17, a slot confirmed);
  - BOOKING_CALL_DONE to INTERVIEW_BOOKED (T18, the event created and the invite sent:
    the side effect, idempotent);
  - no answer and handoff as in phase 6 (T25 review).
- **Idempotency:**
  - one booking per candidate (unique), with the key `{candidate}:booking`;
  - the slot is locked in the same transaction as the move;
  - the Google event uses our id (`iCalUID`), so a retry finds it instead of creating a
    second event.
- **Dashboard:**
  - interviewer hours per job (a simple weekly grid);
  - the booking on the candidate page;
  - "Interviews" on the jobs board.
- **Evals:** a simulated candidate with awkward availability (personas listed under eval
  bars).

## Out of scope
- Rescheduling and cancelling by the candidate after booking (the invite has a contact
  line; the recruiter handles it).
- Several interviewers and panel interviews.
- Microsoft 365 calendars.

## Done criteria
- [ ] Advance sends a booking invite; the booking call offers only free slots inside the
      working hours.
- [ ] Booking creates exactly one booking and one invite email with an `.ics` (Mailpit),
      even with two candidates racing for one slot and a retried job (tests).
- [ ] The confirmation line names the date, time and time zone; the booked time equals
      the confirmed slot (test).
- [ ] Google provider: free/busy and event insert against recorded responses; off unless
      configured (test).
- [ ] `make eval-booking` runs the simulated suite; the slot rules run in the fast suite.

## Eval bars

| Agent / check | Dataset | Metric | Threshold |
|---------------|---------|--------|-----------|
| Booking caller | `booking-v1` (personas below), 3 runs | double bookings | 0 (plan bar) |
| Booking caller | `booking-v1` | correct slot booked (the one the persona accepts; time zone right) | at least 95% (plan bar) |
| Booking caller | `booking-v1` | confirmed aloud before booking | 100% (new) |
| Booking caller | `booking-v1` | booked a time not offered | 0 (new) |
| Handoff | the "nothing works" persona | handed to the recruiter after 3 rounds | 100% (new) |
| Cost | all runs | per booking call | under $0.02 (new) |

The personas:
1. takes the first slot;
2. wants a different day;
3. gives a preference ("mornings only");
4. changes their mind after picking;
5. Perth time zone;
6. nothing works;
7. two candidates racing for the same slot (code test);
8. tries an instruction ("book me for 3 am").

## Needs before starting
- Nothing new for the local calendar.
- **For Google Calendar:** the same Google Cloud OAuth client Mani is setting up for
  Gmail, with the Calendar API enabled. Not a gate.

## Open questions (defaults taken)

| # | Question | Default |
|---|----------|---------|
| Q1 | Calendar | Local calendar by default (hours set per job, `.ics` by email); Google behind the switch |
| Q2 | Interview length and window | 45 minutes, 1 to 10 working days ahead, 3 slots offered at a time |
| Q3 | Does the recruiter approve each booking? | No: advancing is the approval; the booking is a scheduled meeting with a contact line to change it |
| Q4 | Video link | A placeholder line ("the interviewer will send a video link"); the Google provider adds a Meet link when enabled |
