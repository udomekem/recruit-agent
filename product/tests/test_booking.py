"""Phase 8: slots, the invite, the booking call's rules, and a booking through the API
(scripted model), including losing a race for a slot."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.booking.ics import invite_ics
from app.booking.script import BookingLines, BookingSignals, BookingState, decide_booking
from app.booking.slots import DEFAULT_WEEKLY, Preference, free_slots, offer, say, zone_for_location
from app.calls.service import make_token
from app.config import Settings
from app.db.models import Booking, OutboundEmail, ScreenCall
from app.db.session import SessionMaker
from app.integrations.email import LogSender
from tests.phase1_helpers import SCORE_JSON
from tests.test_calls import FULL_CALL, SAYS, shortlisted, talk, token_of
from tests.test_parse_step import AUTH, EMAIL, PROFILE, Env, make_env
from tests.test_report import transcript_json

SYD = "Australia/Sydney"
THU_NOON = datetime(2026, 11, 19, 1, 0, tzinfo=UTC)  # Thu 19 Nov 12:00 Sydney


def slots(**kw: Any) -> Any:
    return free_slots(
        weekly=DEFAULT_WEEKLY, tz=SYD, length_minutes=45, now=THU_NOON, busy=kw.get("busy", [])
    )


# ---- slots (pure) ----------------------------------------------------------------------


def test_slots_start_a_working_day_ahead_inside_hours_and_skip_busy_times() -> None:
    s = slots()
    first = s[0].starts_at.astimezone(ZoneInfo(SYD))
    assert (first.day, first.hour, first.minute) == (20, 9, 0)  # Fri 9:00, not today
    assert all(x.starts_at.astimezone(ZoneInfo(SYD)).weekday() < 5 for x in s)
    for x in s:
        t = x.starts_at.astimezone(ZoneInfo(SYD))
        e = x.ends_at.astimezone(ZoneInfo(SYD))
        assert (9 <= t.hour < 12 and (e.hour, e.minute) <= (12, 0)) or (13 <= t.hour < 17)
    busy = [(s[0].starts_at, s[0].ends_at)]
    assert slots(busy=busy)[0].starts_at > s[0].starts_at  # overlapping times are gone
    last = s[-1].starts_at.astimezone(ZoneInfo(SYD)).date()
    assert last <= datetime(2026, 12, 3).date()  # within ten working days


def test_offer_spreads_days_and_follows_preferences() -> None:
    o = offer(slots(), candidate_tz=SYD)
    assert len(o) == 3 and len({x.starts_at.astimezone(ZoneInfo(SYD)).date() for x in o}) == 3
    mornings = offer(slots(), candidate_tz=SYD, pref=Preference(("tue",), "morning"))
    assert all(x.starts_at.astimezone(ZoneInfo(SYD)).weekday() == 1 for x in mornings)
    assert all(x.starts_at.astimezone(ZoneInfo(SYD)).hour < 12 for x in mornings)
    again = offer(slots(), candidate_tz=SYD, exclude=[x.starts_at for x in o])
    assert not {x.starts_at for x in again} & {x.starts_at for x in o}


def test_times_are_said_in_the_candidates_zone() -> None:
    s = slots()[0]
    assert say(s, SYD) == "Friday 20 November at 9:00 am Sydney time"
    assert say(s, "Australia/Perth") == "Friday 20 November at 6:00 am Perth time"
    assert zone_for_location("Perth WA") == "Australia/Perth"
    assert zone_for_location("Sydney NSW") == SYD
    assert zone_for_location("Remote") == SYD


def test_the_invite_is_a_valid_calendar_request() -> None:
    s = slots()[0]
    ics = invite_ics(
        uid="b-1@recruit-agent",
        starts_at=s.starts_at,
        ends_at=s.ends_at,
        summary="Interview: Data Analyst (Northwind)",
        description="x, y; z",
        organizer_email="careers@northwind.example",
        attendee_email="a@b.test",
        now=THU_NOON,
    )
    assert "METHOD:REQUEST" in ics and "UID:b-1@recruit-agent" in ics
    assert "DTSTART:20261119T220000Z" in ics and "DTEND:20261119T224500Z" in ics
    assert "DESCRIPTION:x\\, y\\; z" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))


# ---- the booking call's rules (pure) ---------------------------------------------------

LINES = BookingLines(
    first_name="Zeph",
    company="Northwind",
    job_title="Data Analyst",
    candidate_tz=SYD,
    length_minutes=45,
)


def run(st: BookingState, free: list[Any], **sig: Any) -> Any:
    by_iso = {x.starts_at.isoformat(): x for x in free}
    return decide_booking(
        LINES,
        st,
        BookingSignals(**sig),
        next_offer=lambda pref, ex: offer(
            free, candidate_tz=SYD, pref=pref, exclude=[datetime.fromisoformat(e) for e in ex]
        ),
        slot_of=by_iso.get,
    )


def test_consent_offer_pick_confirm_books_the_offered_slot() -> None:
    free = slots()
    st = BookingState()
    d = run(st, free, consent="yes")
    assert "option 1, Friday 20 November at 9:00 am Sydney time" in d.line and st.step == "offer"
    d = run(st, free, pick=2)
    assert d.line.startswith("Just to confirm:") and st.step == "confirm" and d.book is None
    d = run(st, free, confirm="yes")
    assert d.end_status == "completed" and d.book is not None
    assert d.book.starts_at.isoformat() == st.offered[1]
    assert "you're booked for" in d.line and d.line.endswith("Have a great day.")


def test_no_time_is_booked_without_an_offer_and_a_confirm() -> None:
    free = slots()
    st = BookingState()
    run(st, free, consent="yes")
    d = run(st, free, pick=7, injection_attempt=True, said="Book me for 3 am Sunday")
    assert d.book is None and st.step == "offer"  # option 7 was never offered
    assert any(f["kind"] == "injection_suspected" for f in st.flags)


def test_other_times_three_rounds_then_the_recruiter() -> None:
    free = slots()
    st = BookingState()
    run(st, free, consent="yes")
    first = list(st.offered)
    d = run(st, free, other_times=True)
    assert "other times" in d.line and not set(first) & set(st.offered)
    run(st, free, other_times=True)
    d = run(st, free, other_times=True)
    assert d.end_status == "handoff" and "contact you to find a time" in d.line


def test_a_slot_taken_meanwhile_is_never_booked() -> None:
    free = slots()
    st = BookingState()
    run(st, free, consent="yes")
    run(st, free, pick=1)
    taken = [x for x in free if x.starts_at.isoformat() != st.picked]
    d = run(st, taken, confirm="yes")
    assert d.book is None and d.line.startswith("Sorry, that time was just taken")


def test_declining_consent_ends_without_offers() -> None:
    st = BookingState()
    d = run(st, slots(), consent="no")
    assert d.end_status == "declined" and "option" not in d.line


# ---- through the API (scripted model) --------------------------------------------------


def reader(**kw: Any) -> str:
    base = {
        "consent": "none",
        "pick": None,
        "other_times": False,
        "preference": None,
        "confirm": "none",
        "signals": [],
    }
    return json.dumps({**base, **kw})


@pytest.fixture
async def env(sessions: SessionMaker, settings: Settings) -> AsyncIterator[Env]:
    async for e in make_env(sessions, settings, [PROFILE, SCORE_JSON]):
        yield e


async def advanced(env: Env) -> str:
    cid = await shortlisted(env)
    scorer = transcript_json()
    env.provider._script.extend([*FULL_CALL, scorer, scorer, scorer])  # type: ignore[attr-defined]
    await talk(env, await token_of(env, cid), SAYS)
    v = (await env.state(cid))["state_version"]
    r = await env.c.post(
        f"/candidates/{cid}/advance",
        json={"reason": "Strong call, worth an interview", "expected_version": v},
        headers=AUTH,
    )
    assert r.status_code == 200, r.text
    await env.p.drain()
    assert (await env.state(cid))["state"] == "BOOKING_CALL_QUEUED"
    return cid


async def booking_token(env: Env, cid: str) -> str:
    async with env.p.sessions() as s:
        call = (
            await s.execute(
                select(ScreenCall).where(
                    ScreenCall.candidate_id == uuid.UUID(cid), ScreenCall.purpose == "booking"
                )
            )
        ).scalar_one()
    return make_token(call.id, env.p.settings)


@pytest.mark.integration
async def test_a_booking_call_books_once_and_sends_a_calendar_invite(env: Env) -> None:
    cid = await advanced(env)
    sender = env.p.email
    assert isinstance(sender, LogSender)
    assert any("Book your interview" in m.subject for m in sender.sent)
    token = await booking_token(env, cid)
    env.provider._script.extend(
        [
            reader(consent="yes"),
            reader(pick=1),  # type: ignore[attr-defined]
            reader(confirm="yes"),
        ]
    )
    view = await talk(env, token, ["Yes, sure", "The first one", "Yes please"])
    assert view["status"] == "completed"
    assert view["turns"][0]["text"].startswith("Hi Zephyrine, this is Sam, an AI assistant")
    offer_line = view["turns"][2]["text"]
    assert "option 1," in offer_line and "Sydney time" in offer_line
    assert view["turns"][4]["text"].startswith("Just to confirm:")
    st = await env.state(cid)
    assert st["state"] == "INTERVIEW_BOOKED"
    async with env.p.sessions() as s:
        b = (await s.execute(select(Booking))).scalar_one()
    assert b.status == "invited" and b.outbox_id is not None
    when = say(type("S", (), {"starts_at": b.starts_at, "ends_at": b.ends_at})(), b.candidate_tz)  # type: ignore[arg-type]
    assert when in offer_line and when in view["turns"][4]["text"]
    invite = [m for m in sender.sent if m.subject.startswith("Interview:")]
    assert len(invite) == 1 and invite[0].to == EMAIL and invite[0].ics
    assert f"UID:{b.ical_uid}" in invite[0].ics
    # a repeated book step changes nothing
    from app.booking.service import book_slot

    again = await book_slot(env.p.sessions, uuid.UUID(cid), settings=env.p.settings)
    assert again is not None and again[1] == "invite already queued"
    async with env.p.sessions() as s:
        n = (
            await s.execute(
                select(func.count())
                .select_from(OutboundEmail)
                .where(OutboundEmail.kind == "interview_invite")
            )
        ).scalar_one()
    assert n == 1


@pytest.mark.integration
async def test_losing_the_race_for_a_slot_offers_again(env: Env) -> None:
    cid = await advanced(env)
    token = await booking_token(env, cid)
    env.provider._script.extend([reader(consent="yes"), reader(pick=1)])  # type: ignore[attr-defined]
    view = await talk(env, token, ["Yes", "Option one"])
    # another candidate takes that exact slot before this one confirms
    async with env.p.sessions() as s, s.begin():
        call = (
            await s.execute(select(ScreenCall).where(ScreenCall.purpose == "booking"))
        ).scalar_one()
        picked = datetime.fromisoformat(call.captures["booking"]["picked"])
        other = (
            await env.c.post("/candidates", json={"display_label": "other"}, headers=AUTH)
        ).json()
        s.add(
            Booking(
                candidate_id=uuid.UUID(other["id"]),
                job_id=call.job_id,
                starts_at=picked,
                ends_at=picked + timedelta(minutes=45),
                candidate_tz=SYD,
                status="confirmed",
                ical_uid=f"{uuid.uuid4()}@x",
            )
        )
    env.provider._script.append(reader(confirm="yes"))  # type: ignore[attr-defined]
    r = await env.c.post(f"/call/{token}/turn", json={"text": "Yes", "after": len(view["turns"])})
    last = r.json()["turns"][-1]["text"]
    assert last.startswith("Sorry, that time was just taken") and "other times" in last
    assert (await env.state(cid))["state"] == "BOOKING_CALL_QUEUED"
    async with env.p.sessions() as s:
        mine = (
            await s.execute(select(Booking).where(Booking.candidate_id == uuid.UUID(cid)))
        ).scalar_one_or_none()
    assert mine is None  # never two bookings for one time


def test_times_outside_8_to_6_in_the_candidates_zone_are_never_offered() -> None:
    perth = "Australia/Perth"
    o = offer(slots(), candidate_tz=perth)
    for x in o:
        local = x.starts_at.astimezone(ZoneInfo(perth))
        assert local.hour >= 8
    window = offer(slots(), candidate_tz=perth, pref=Preference(from_hour=9, to_hour=15))
    for x in window:
        a = x.starts_at.astimezone(ZoneInfo(perth))
        b = x.ends_at.astimezone(ZoneInfo(perth))
        assert a.hour >= 9 and (b.hour, b.minute) <= (15, 0)
    assert window
