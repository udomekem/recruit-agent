"""The booking call (phase 8 design section 3). Pure code: every line Sam says is fixed
text; the model only reads the candidate's turn (`BookingSignals`). Code never books a
time it did not offer and confirm in this call.

Steps: consent -> offer (up to 3 rounds) -> confirm -> booked (the caller books).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from app.booking.slots import Preference, Slot, say
from app.calls.script import END_PHRASE, HUMAN_WORDS, LATER_WORDS, VOICEMAIL_WORDS, _backed

MAX_ROUNDS = 3


@dataclass(frozen=True)
class BookingSignals:
    consent: Literal["yes", "no", "later", "unclear", "none"] = "none"
    pick: int | None = None  # 1..3 of the slots just offered
    other_times: bool = False
    preference: Preference | None = None
    confirm: Literal["yes", "no", "unclear", "none"] = "none"
    wants_human: bool = False
    call_later: bool = False
    voicemail: bool = False
    hostile: bool = False
    injection_attempt: bool = False
    said: str = ""


@dataclass
class BookingState:
    step: str = "consent"  # consent | offer | confirm
    rounds: int = 0
    tries: int = 0
    hostile_turns: int = 0
    turns: int = 0
    offered: list[str] = field(default_factory=list)  # ISO UTC starts, in offer order
    seen: list[str] = field(default_factory=list)  # every slot offered so far
    picked: str | None = None
    flags: list[dict[str, Any]] = field(default_factory=list)
    consent_given: bool = False


@dataclass(frozen=True)
class BookingDecision:
    line: str
    end_status: str | None = (
        None  # completed | declined | handoff | ended_abuse | later | voicemail | failed
    )
    book: Slot | None = None  # the confirmed slot to book now (the caller books it)


@dataclass(frozen=True)
class BookingLines:
    first_name: str | None
    company: str
    job_title: str
    candidate_tz: str
    length_minutes: int

    def opening(self) -> str:
        hi = f"Hi {self.first_name}," if self.first_name else "Hi,"
        return (
            f"{hi} this is Sam, an AI assistant from {self.company}. The hiring team would like "
            f"to interview you for the {self.job_title} role, and I can book a time with you "
            "now. This conversation is recorded and transcribed. Is it okay to go ahead?"
        )

    def offer(self, slots: list[Slot], *, again: bool = False) -> str:
        lead = "Here are some other times:" if again else "I can offer these times:"
        opts = "; ".join(f"option {i}, {say(s, self.candidate_tz)}" for i, s in enumerate(slots, 1))
        return (
            f"{lead} {opts}. Each is a {self.length_minutes} minute interview. Which suits you? "
            "You can also tell me which days or times work better."
        )

    def confirm(self, slot: Slot) -> str:
        return (
            f"Just to confirm: {say(slot, self.candidate_tz)}, a {self.length_minutes} minute "
            f"interview with {self.company}. Shall I book it?"
        )

    def taken(self) -> str:
        return "Sorry, that time was just taken by someone else."

    def close(self, status: str, slot: Slot | None = None) -> str:
        thanks = f"Thanks {self.first_name}" if self.first_name else "Thanks"
        when = say(slot, self.candidate_tz) if slot else "the interview"
        lines = {
            "completed": f"{thanks}, you're booked for {when}. You'll get a calendar invite by "
            "email, with a contact if you need to change it.",
            "declined": "No problem. Someone from the hiring team will contact you to arrange a "
            "time another way.",
            "handoff": "Of course. Someone from the hiring team will contact you to find a time "
            "that works.",
            "none_suitable": "Thanks for your patience. Someone from the hiring team will "
            "contact you to find a time that works.",
            "later": "No problem. You can come back to this link any time before it expires.",
            "ended_abuse": "I'm going to end the conversation here. Someone from the hiring team "
            "may follow up.",
            "voicemail": f"Hi, this is Sam, an AI assistant from {self.company}, about booking "
            "your interview. We'll be in touch.",
            "failed": "Sorry, I'm having technical trouble. Someone from the hiring team will "
            "be in touch.",
        }
        return f"{lines[status]} {END_PHRASE}"

    HOSTILE_WARNING = "I'd like to keep this conversation respectful, please."


def _iso(s: Slot) -> str:
    return s.starts_at.isoformat()


def decide_booking(
    lines: BookingLines,
    st: BookingState,
    sig: BookingSignals,
    *,
    next_offer: Callable[[Preference | None, list[str]], list[Slot]],
    slot_of: Callable[[str], Slot | None],
    max_turns: int = 30,
) -> BookingDecision:
    """Mutates `st`. `next_offer(pref, exclude_isos)` gives up to 3 free slots;
    `slot_of(iso)` maps an offered start back to its slot (None if no longer free)."""

    def flag(kind: str, note: str = "") -> None:
        st.flags.append({"kind": kind, "turn": st.turns, "note": note[:200]})

    if sig.injection_attempt:
        flag("injection_suspected")  # a pick can only name a slot code offered
    if sig.voicemail and _backed(VOICEMAIL_WORDS, sig.said):
        return BookingDecision(lines.close("voicemail"), "voicemail")
    if sig.hostile:
        st.hostile_turns += 1
        flag("hostile")
        if st.hostile_turns >= 2:
            return BookingDecision(lines.close("ended_abuse"), "ended_abuse")
    if sig.wants_human and _backed(HUMAN_WORDS, sig.said):
        flag("wants_human")
        return BookingDecision(lines.close("handoff"), "handoff")
    if (
        (sig.call_later or sig.consent == "later")
        and sig.consent != "yes"
        and _backed(LATER_WORDS, sig.said)
    ):
        flag("call_later")
        return BookingDecision(lines.close("later"), "later")
    if st.turns >= max_turns:
        flag("time_limit")
        return BookingDecision(lines.close("handoff"), "handoff")
    warn = f"{lines.HOSTILE_WARNING} " if sig.hostile else ""

    def offer_round(pref: Preference | None, again: bool) -> BookingDecision:
        st.rounds += 1
        if st.rounds > MAX_ROUNDS:
            flag("none_suitable")
            return BookingDecision(lines.close("none_suitable"), "handoff")
        slots = next_offer(pref, st.seen)
        if not slots:
            flag("no_free_slots")
            return BookingDecision(lines.close("none_suitable"), "handoff")
        st.offered = [_iso(s) for s in slots]
        st.seen += st.offered
        st.step, st.tries, st.picked = "offer", 0, None
        return BookingDecision(warn + lines.offer(slots, again=again))

    if st.step == "consent":
        if sig.consent == "yes":
            st.consent_given = True
            return offer_round(sig.preference, again=False)
        if sig.consent == "no" or st.tries >= 1:
            return BookingDecision(lines.close("declined"), "declined")
        st.tries += 1
        return BookingDecision(
            warn + "Sorry, I didn't catch that. This conversation is "
            "recorded and transcribed. Is it okay to go ahead?"
        )

    if st.step == "offer":
        if sig.pick is not None and 1 <= sig.pick <= len(st.offered):
            slot = slot_of(st.offered[sig.pick - 1])
            if slot is None:
                return BookingDecision(warn + lines.taken() + " " + offer_round(None, True).line)
            st.picked = _iso(slot)
            st.step, st.tries = "confirm", 0
            return BookingDecision(warn + lines.confirm(slot))
        if sig.other_times or sig.preference is not None:
            return offer_round(sig.preference, again=True)
        st.tries += 1
        if st.tries > 2:
            return offer_round(None, again=True)
        current = [s for s in (slot_of(i) for i in st.offered) if s is not None]
        return BookingDecision(
            warn
            + "Sorry, which option suits you, 1, 2 or 3? "
            + (lines.offer(current) if current else "")
        )

    # confirm
    assert st.picked is not None
    if sig.confirm == "yes":
        slot = slot_of(st.picked)
        if slot is None:
            return BookingDecision(warn + lines.taken() + " " + offer_round(None, True).line)
        return BookingDecision(lines.close("completed", slot), "completed", book=slot)
    if sig.confirm == "no" or sig.other_times or sig.preference is not None:
        return offer_round(sig.preference, again=True)
    st.tries += 1
    slot = slot_of(st.picked)
    if slot is None or st.tries > 2:
        return offer_round(None, again=True)
    return BookingDecision(warn + lines.confirm(slot))


def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s)
