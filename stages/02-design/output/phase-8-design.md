# Phase 8 Design: Booking call and calendar invite

Approved by default 2026-11-21 (Mani's 2026-11-19 rule). Source: `phase-8-brief.md`.

## 1. Entities
- **InterviewHours (`interview_hours`):** per job.
  - `weekly`, as jsonb `{mon: [["09:00","12:00"],["13:00","17:00"]], ...}`;
  - `timezone` (Australia/Sydney by default);
  - `length_minutes` (45);
  - `interviewer_email`;
  - `calendar_provider` (`local` or `google`).
- **SlotHold (`slot_holds`):**
  - `job_id`, `starts_at`, `ends_at` (UTC), `call_id`, `expires_at`;
  - unique (`job_id`, `starts_at`) while it is live.
- **Booking (`bookings`):** one per candidate (unique).
  - `job_id`, `starts_at`, `ends_at`, `candidate_tz`;
  - `status`: `confirmed`, `invited` or `failed`;
  - `ical_uid` (our id), `provider_event_id`, `outbox_id`.
  - Unique (`job_id`, `starts_at`) for confirmed bookings: no double booking, enforced by
    Postgres.
- **ScreenCall:** gains `purpose` (`screen` or `booking`).

## 2. Transitions
- **T16:** ADVANCED to BOOKING_CALL_QUEUED. The queue step opens a booking call attempt
  and sends its invite.
- **T17:** BOOKING_CALL_QUEUED to BOOKING_CALL_DONE, when the slot is confirmed. The
  booking row is written in the same transaction (unique slot).
- **T18:** BOOKING_CALL_DONE to INTERVIEW_BOOKED. The step creates the event (provider)
  and queues the `.ics` invite.
- **Failures:**
  - a no answer goes to NO_ANSWER and the retry rule, as in phase 6. Booking reuses
    T11 to T13 by a new pair of transitions, T26 and T27 (BOOKING_CALL_QUEUED to
    NEEDS_REVIEW, and to ADVANCED for a retry), to keep the screen states apart;
  - a handoff or "nothing works" goes to T26 review.

## 3. Booking conversation (code script)
Steps: `consent`, then `offer` (a round counter), then `confirm`, then the end.
- **Offer (fixed line by code):** "I can offer [1] Tuesday 25 November at 10:00 am,
  [2] ..., [3] .... Which suits you?" Times are in the candidate's zone with the zone
  named.
- **The model reads** (`booking-caller` v1, extraction tier, no reasoning):
  - `pick`: 1 to 3 or null;
  - `wants_other_times`;
  - `preference`: `{days[], part_of_day, after_date}`, or null;
  - the phase 6 signals (human, later, voicemail, hostile, injection);
  - `reply` (for acknowledgements only).
- **Code then:**
  - a pick goes to confirm: "Just to confirm: Tuesday 25 November at 10:00 am Sydney
    time, a 45 minute interview with [company]. Shall I book it?";
  - a yes books it; a no goes back to offer;
  - other times, or a preference, filters the next 3 free slots;
  - after 3 offer rounds with nothing taken, the call hands off.
- **Never:** book a time that was not offered and confirmed in this call.

## 4. Side effects
| Effect | Key | Failure |
|---|---|---|
| Slot hold | unique live (job, start) | the slot goes to the next candidate; the offer is recomputed |
| Booking | unique (candidate), unique confirmed (job, start) | a lost race: "That time was just taken", then a new offer |
| Event (Google) | `iCalUID` = `{booking id}@recruit-agent` | a retry looks it up first |
| Invite email | outbox `{candidate}:interview_invite` | outbox retries; `.ics` attached (METHOD:REQUEST, UID = `ical_uid`) |

## 5. Eval plan
- **`booking-v1`:** 7 persona cards against the local calendar with a fixed clock and
  fixed hours, simulated by GPT as in phase 6. The truth: which slot the persona accepts
  (computed from the card's availability). Labels by construction.
- **Race:** two simulated candidates booking concurrently for the same single free slot;
  exactly one wins (a code test, not a model test).
- **Fast suite:** `booking-rules-v1`, the slot generator (hours, lead time, overlap,
  zones, DST edge) and the preference filter.
