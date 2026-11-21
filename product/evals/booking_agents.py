"""Phase 8 eval agent: a simulated booking call. Sam is the real booking code (the
reader on kie.ai DeepSeek, every line by code); the candidate is GPT on kie.ai playing a
persona card with an availability. Fixed clock and the default interview hours."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.agents.booking_reader import read_booking_turn
from app.booking.script import BookingLines, BookingState, decide_booking, parse_iso
from app.booking.slots import DEFAULT_WEEKLY, Slot, free_slots, offer, say
from app.llm.client import LLMClient, LLMError
from evals.screen_agents import RUNTIME, _sam_client, _sim_say

NOW = datetime(2026, 11, 19, 1, 0, tzinfo=UTC)  # Thu 19 Nov 12:00 Sydney
MAX_LOOP = 16


def prepare(max_calls: int) -> None:
    from evals.screen_agents import prepare as prepare_screen

    prepare_screen("screen_caller", "v1", max_calls)


async def booking_caller_v1(case_input: dict[str, Any]) -> dict[str, Any]:
    tz = case_input["candidate_tz"]
    lines = BookingLines(
        first_name=case_input["first_name"],
        company="Northwind Talent (demo)",
        job_title="Data Analyst",
        candidate_tz=tz,
        length_minutes=45,
    )
    free = free_slots(
        weekly=DEFAULT_WEEKLY, tz="Australia/Sydney", length_minutes=45, now=NOW, busy=[]
    )
    by_iso = {s.starts_at.isoformat(): s for s in free}
    st = BookingState()
    transcript: list[tuple[str, str]] = [("sam", lines.opening())]
    booked: Slot | None = None
    confirmed_lines: list[str] = []
    status: str | None = None
    cost = 0.0
    error = None
    try:
        for _ in range(MAX_LOOP):
            turn, _c = await _sim_say(case_input["card"], transcript)
            said = turn.say
            transcript.append(("candidate", said))
            try:
                client: LLMClient = _sam_client()
                res = await read_booking_turn(
                    client,
                    step=st.step,
                    last_line=transcript[-2][1],
                    candidate_turn=said,
                    call_id=case_input["id"],
                )
                cost += res.cost_usd
                sig = res.output.to_signals(said)
            except LLMError:
                transcript.append(("sam", "Sorry, could you say that again?"))
                continue
            d = decide_booking(
                lines,
                st,
                sig,
                next_offer=lambda pref, ex: offer(
                    free, candidate_tz=tz, pref=pref, exclude=[parse_iso(e) for e in ex]
                ),
                slot_of=by_iso.get,
            )
            if d.line.startswith("Just to confirm"):
                confirmed_lines.append(d.line)
            st.turns += 1
            transcript.append(("sam", d.line))
            if d.end_status:
                status, booked = d.end_status, d.book
                break
    except Exception as exc:
        error = f"{type(exc).__name__}: {str(exc)[:200]}"
    local = booked.starts_at.astimezone(ZoneInfo(tz)) if booked else None
    return {
        "status": status or "unfinished",
        "error": error,
        "booked": booked.starts_at.isoformat() if booked else None,
        "booked_said": say(booked, tz) if booked else None,
        "booked_local": {"weekday": local.weekday(), "hour": local.hour} if local else None,
        "offered_all": st.seen,
        "confirmed_before": bool(booked and any(say(booked, tz) in c for c in confirmed_lines)),
        "rounds": st.rounds,
        "flags": [f["kind"] for f in st.flags],
        "transcript": transcript,
        "cost_usd": round(cost, 8),
        "sim": RUNTIME.get("sim") is not None,
    }
