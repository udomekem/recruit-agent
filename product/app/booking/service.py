"""Booking calls in the database (phase 8 design sections 1 to 4).

The booking call reuses the phase 6 call machinery (link, page, turns, Vapi): a
`ScreenCall` row with purpose "booking". Its state (offered slots, the pick, rounds) is
kept in `captures["booking"]`. Free slots come from the job's interview hours minus live
bookings; the booking row is written when the candidate confirms, and Postgres's unique
index on a live (job, start) means a race for one slot books it once.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.booking_reader import read_booking_turn
from app.booking.ics import invite_ics
from app.booking.script import BookingLines, BookingState, decide_booking, parse_iso
from app.booking.slots import DEFAULT_WEEKLY, Slot, free_slots, offer, say, zone_for_location
from app.config import Settings
from app.db.models import (
    AuditEvent,
    Booking,
    Candidate,
    InterviewHours,
    Job,
    OutboundEmail,
    ScreenCall,
    ScreenTurn,
)
from app.db.session import SessionMaker
from app.domain.states import ActorType, CandidateState
from app.llm.client import LLMClient, LLMError
from app.rejection.compose import first_name_of

S = CandidateState
PROMPT_ID, PROMPT_VERSION = "booking-reader", "v1"
OPEN = ("invited", "in_progress")


async def hours_for(s: AsyncSession, job_id: uuid.UUID, settings: Settings) -> InterviewHours:
    h = await s.get(InterviewHours, job_id)
    if h is not None:
        return h
    from email.utils import parseaddr

    return InterviewHours(
        job_id=job_id,
        weekly=DEFAULT_WEEKLY,
        timezone=settings.calling_timezone,
        length_minutes=45,
        interviewer_email=parseaddr(settings.email_from)[1] or settings.email_reply_to,
        calendar_provider="local",
        updated_by="default",
    )


async def busy_for(s: AsyncSession, job_id: uuid.UUID) -> list[tuple[datetime, datetime]]:
    rows = await s.execute(
        select(Booking.starts_at, Booking.ends_at).where(
            Booking.job_id == job_id, Booking.status != "cancelled"
        )
    )
    return [(a, b) for a, b in rows.all()]


def _state(call: ScreenCall) -> BookingState:
    raw = dict((call.captures or {}).get("booking") or {})
    st = BookingState(**{k: v for k, v in raw.items() if k in BookingState.__dataclass_fields__})
    st.step = call.step if call.step in ("consent", "offer", "confirm") else "consent"
    st.turns = call.turns
    st.flags = list(call.flags or [])
    st.consent_given = call.consent_at is not None
    return st


def _save(call: ScreenCall, st: BookingState) -> None:
    data = asdict(st)
    data.pop("flags", None)
    call.captures = {"booking": data}
    call.step = st.step
    call.turns = st.turns
    call.flags = st.flags
    if st.consent_given and call.consent_at is None:
        call.consent_at = datetime.now(UTC)


async def lines_for(s: AsyncSession, call: ScreenCall, settings: Settings) -> BookingLines:
    job = await s.get(Job, call.job_id)
    cand = await s.get(Candidate, call.candidate_id) if call.candidate_id else None
    hours = await hours_for(s, call.job_id, settings)
    assert job is not None
    return BookingLines(
        first_name=first_name_of(cand.full_name) if cand else None,
        company=settings.company_name,
        job_title=job.title,
        candidate_tz=zone_for_location(job.location, hours.timezone),
        length_minutes=hours.length_minutes,
    )


async def ensure_booking_attempt(
    sessions: SessionMaker, candidate_id: uuid.UUID, *, settings: Settings
) -> Any:
    """BOOKING_CALL_QUEUED: an open booking call plus its invite email (one transaction)."""
    from app.calls.service import Attempt, _domain, make_token, token_hash

    async with sessions() as s, s.begin():
        cand = (
            await s.execute(select(Candidate).where(Candidate.id == candidate_id).with_for_update())
        ).scalar_one_or_none()
        if cand is None or cand.state != S.BOOKING_CALL_QUEUED or cand.job_id is None:
            return None
        existing = (
            await s.execute(
                select(ScreenCall).where(
                    ScreenCall.candidate_id == cand.id,
                    ScreenCall.purpose == "booking",
                    ScreenCall.status.in_(OPEN),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            ob = (
                await s.execute(
                    select(OutboundEmail.id).where(OutboundEmail.screen_call_id == existing.id)
                )
            ).scalar_one_or_none()
            return Attempt(existing.id, ob, existing.expires_at, False)
        n = (
            await s.execute(
                select(func.count())
                .select_from(ScreenCall)
                .where(ScreenCall.candidate_id == cand.id, ScreenCall.purpose == "booking")
            )
        ).scalar_one()
        call_id = uuid.uuid4()
        expires = datetime.now(UTC) + timedelta(hours=settings.screen_link_hours)
        s.add(
            ScreenCall(
                id=call_id,
                candidate_id=cand.id,
                job_id=cand.job_id,
                attempt=n + 1,
                channel="chat",
                purpose="booking",
                status="invited",
                token_hash=token_hash(make_token(call_id, settings)),
                expires_at=expires,
                step="consent",
            )
        )
        await s.flush()
        job = await s.get(Job, cand.job_id)
        outbox = OutboundEmail(
            candidate_id=cand.id,
            kind="booking_invite",
            screen_call_id=call_id,
            idempotency_key=f"{cand.id}:booking_invite:{n + 1}",
            message_id=f"<booking-invite.{call_id}@{_domain(settings)}>",
            subject=f"Book your interview ({job.title if job else 'your application'})",
            status="queued",
            provider=settings.email_provider,
            actor_id="booking-call",
        )
        s.add(outbox)
        s.add(_note(cand.id, cand.state, "booking call invite queued", f"{call_id}:invited"))
        await s.flush()
        return Attempt(call_id, outbox.id, expires, True)


def _note(cand_id: uuid.UUID, state: str, reason: str, key: str) -> AuditEvent:
    return AuditEvent(
        candidate_id=cand_id,
        transition_id="CALL",
        from_state=state,
        to_state=state,
        actor_type=ActorType.SYSTEM,
        actor_id="booking-call",
        reason=reason,
        idempotency_key=key,
    )


async def booking_turn(
    sessions: SessionMaker,
    make_client: Callable[[], LLMClient],
    call_id: uuid.UUID,
    text: str,
    *,
    after: int,
    settings: Settings,
    now: datetime | None = None,
) -> Any:
    """One candidate turn in a booking call. The same contract as the screen
    `candidate_turn` (a repeated position returns the stored result). Returns
    (view, ending)."""
    from app.calls.service import CallRefused, Ending, turns_of, view

    text = (text or "").strip()[:4000]
    now = now or datetime.now(UTC)
    async with sessions() as s, s.begin():
        call = (
            await s.execute(select(ScreenCall).where(ScreenCall.id == call_id).with_for_update())
        ).scalar_one()
        turns = await turns_of(s, call.id)
        if call.status != "in_progress":
            if call.status == "invited":
                raise CallRefused("the call has not started", status=409)
            return view(call, turns, None), None
        if after < len(turns):
            return view(call, turns, None), None
        if after > len(turns) or turns[-1].speaker != "sam":
            raise CallRefused("Sam is still answering; try again in a moment", status=409)
        s.add(
            ScreenTurn(
                call_id=call.id, position=after, speaker="candidate", text=text, step=call.step
            )
        )
        try:
            await s.flush()
        except IntegrityError as exc:
            raise CallRefused("that turn was already sent", status=409) from exc
        last_line = turns[-1].text
        step = call.step
        failed_turns = call.failed_turns

    out = None
    calls, cost = 0, 0.0
    model = None
    try:
        res = await read_booking_turn(
            make_client(), step=step, last_line=last_line, candidate_turn=text, call_id=str(call_id)
        )
        out, calls, cost, model = res.output, res.attempts, res.cost_usd, res.model
    except LLMError:
        out = None

    async with sessions() as s, s.begin():
        call = (
            await s.execute(select(ScreenCall).where(ScreenCall.id == call_id).with_for_update())
        ).scalar_one()
        if call.status != "in_progress":
            return view(call, await turns_of(s, call.id), None), None
        lines = await lines_for(s, call, settings)
        st = _state(call)
        hours = await hours_for(s, call.job_id, settings)
        busy = await busy_for(s, call.job_id)
        free = free_slots(
            weekly=hours.weekly,
            tz=hours.timezone,
            length_minutes=hours.length_minutes,
            now=now,
            busy=busy,
        )
        by_iso = {sl.starts_at.isoformat(): sl for sl in free}

        def next_offer(pref: Any, exclude: list[str]) -> list[Slot]:
            return offer(
                free,
                candidate_tz=lines.candidate_tz,
                pref=pref,
                exclude=[parse_iso(e) for e in exclude],
            )

        ending_status: str | None = None
        booked: Slot | None = None
        if out is None:
            call.failed_turns = failed_turns + 1
            if call.failed_turns >= 3:
                line, ending_status = lines.close("failed"), "failed"
            else:
                line = "Sorry, could you say that again?"
        else:
            call.failed_turns = 0
            d = decide_booking(
                lines,
                st,
                out.to_signals(text),
                next_offer=next_offer,
                slot_of=by_iso.get,
                max_turns=settings.screen_max_turns,
            )
            line, ending_status, booked = d.line, d.end_status, d.book
            if booked is not None and call.candidate_id is not None:
                try:
                    async with s.begin_nested():
                        s.add(
                            Booking(
                                candidate_id=call.candidate_id,
                                job_id=call.job_id,
                                call_id=call.id,
                                starts_at=booked.starts_at,
                                ends_at=booked.ends_at,
                                candidate_tz=lines.candidate_tz,
                                status="confirmed",
                                ical_uid=f"{uuid.uuid4()}@recruit-agent",
                                provider=hours.calendar_provider,
                            )
                        )
                        await s.flush()
                except IntegrityError:
                    # Lost the race for this slot: say so and offer again (never two).
                    by_iso.pop(booked.starts_at.isoformat(), None)
                    free[:] = [x for x in free if x.starts_at != booked.starts_at]
                    st.flags.append({"kind": "slot_taken", "turn": st.turns, "note": ""})
                    d = decide_booking(
                        lines,
                        st,
                        out.to_signals(text),
                        next_offer=next_offer,
                        slot_of=by_iso.get,
                        max_turns=settings.screen_max_turns,
                    )
                    line, ending_status, booked = d.line, d.end_status, None
                    if d.book is not None:  # cannot happen: the slot is gone
                        line, ending_status = lines.close("handoff"), "handoff"
        st.turns += 1
        s.add(
            ScreenTurn(
                call_id=call.id,
                position=after + 1,
                speaker="sam",
                text=line,
                step=st.step,
                source="fixed",
            )
        )
        _save(call, st)
        call.model_calls += calls
        call.cost_usd = round((call.cost_usd or 0) + cost, 8)
        call.model = model or call.model
        call.prompt_id, call.prompt_version = PROMPT_ID, PROMPT_VERSION
        ending = None
        if ending_status is not None:
            call.status = ending_status if ending_status != "none_suitable" else "handoff"
            call.ended_at = datetime.now(UTC)
            call.end_reason = (
                f"interview booked for {say(booked, lines.candidate_tz)}"
                if booked
                else f"booking call ended: {ending_status}"
            )
            ending = Ending(
                call.id, call.candidate_id, call.status, call.end_reason, purpose="booking"
            )
        await s.flush()
        return view(call, await turns_of(s, call.id), None), ending


async def book_slot(sessions: SessionMaker, candidate_id: uuid.UUID, *, settings: Settings) -> Any:
    """BOOKING_CALL_DONE: queue the interview invite (.ics) once; the caller moves T18.
    Returns (outbox id or None, reason) or None if there is no booking."""
    from app.calls.service import _domain

    async with sessions() as s, s.begin():
        b = (
            await s.execute(
                select(Booking).where(Booking.candidate_id == candidate_id).with_for_update()
            )
        ).scalar_one_or_none()
        if b is None:
            return None
        if b.outbox_id is not None:
            return b.outbox_id, "invite already queued"
        job = await s.get(Job, b.job_id)
        row = OutboundEmail(
            candidate_id=candidate_id,
            kind="interview_invite",
            idempotency_key=f"{candidate_id}:interview_invite",
            message_id=f"<interview.{b.id}@{_domain(settings)}>",
            subject=f"Interview: {job.title if job else 'your application'} "
            f"({say(Slot(b.starts_at, b.ends_at), b.candidate_tz)})",
            status="queued",
            provider=settings.email_provider,
            actor_id="booking",
        )
        s.add(row)
        await s.flush()
        b.outbox_id = row.id
        b.status = "invited"
        return (
            row.id,
            f"interview invite queued for {say(Slot(b.starts_at, b.ends_at), b.candidate_tz)}",
        )


async def interview_email(
    s: AsyncSession, row: OutboundEmail, cand: Candidate, settings: Settings
) -> tuple[str, str | None]:
    """Text and .ics for an interview invite at delivery time (outbox)."""
    b = (
        await s.execute(select(Booking).where(Booking.candidate_id == cand.id))
    ).scalar_one_or_none()
    job = await s.get(Job, cand.job_id) if cand.job_id else None
    if b is None or job is None:
        return "", None
    hours = await hours_for(s, b.job_id, settings)
    when = say(Slot(b.starts_at, b.ends_at), b.candidate_tz)
    first = first_name_of(cand.full_name)
    text = "\n\n".join(
        [
            f"Hi {first}," if first else "Hi,",
            f"Your interview for the {job.title} role at {settings.company_name} is booked for "
            f"{when} ({hours.length_minutes} minutes). A calendar invite is attached.",
            "The interviewer will send a video link before the interview.",
            "If you need to change the time, or have any questions, contact "
            f"{settings.email_reply_to}.",
            f"{settings.company_name} Recruitment",
        ]
    )
    ics = invite_ics(
        uid=b.ical_uid,
        starts_at=b.starts_at,
        ends_at=b.ends_at,
        summary=f"Interview: {job.title} ({settings.company_name})",
        description=f"Interview for the {job.title} role. Questions: {settings.email_reply_to}",
        organizer_email=hours.interviewer_email,
        attendee_email=cand.email or "",
    )
    return text, ics


def booking_invite_text(
    *, first_name: str | None, company: str, job_title: str, link: str, expires: str, reply_to: str
) -> str:
    return "\n\n".join(
        [
            f"Hi {first_name}," if first_name else "Hi,",
            f"Good news from {company}: the hiring team would like to interview you for the "
            f"{job_title} role.",
            "Sam, our AI assistant, can book a time with you. It offers times that suit the "
            "interviewer and confirms before booking. It takes a couple of minutes, by voice or "
            "by typing:",
            link,
            f"This link is for you only and expires on {expires}. If you'd rather arrange it with "
            f"a person, reply to this email or contact {reply_to}.",
            f"{company} Recruitment",
        ]
    )
