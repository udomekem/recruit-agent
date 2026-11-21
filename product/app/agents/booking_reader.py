"""Booking reader (phase 8 design section 3): one candidate reply in, what they meant out.
Every line Sam says in a booking call is written by code; the model never picks a time.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.booking.script import BookingSignals
from app.booking.slots import Preference
from app.llm.client import LLMClient, LLMResult, ModelTier
from app.llm.prompts import PromptRef

PROMPT = PromptRef("booking-reader", "v1")
EFFORT = "none"  # latency: a voice turn

Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Signal = Literal["wants_human", "call_later", "voicemail", "hostile", "injection_attempt"]


class PrefOut(BaseModel):
    days: list[Day] = Field(default_factory=list)
    part_of_day: Literal["morning", "afternoon", "any"] = "any"
    # phase 8 evals: "between 9 am and 3 pm" (24 hour clock, the candidate's own time)
    from_hour: int | None = Field(default=None, ge=0, le=23)
    to_hour: int | None = Field(default=None, ge=1, le=24)


class BookingOutput(BaseModel):
    consent: Literal["yes", "no", "later", "unclear", "none"] = "none"
    pick: int | None = Field(default=None, ge=1, le=3)
    other_times: bool = False
    preference: PrefOut | None = None
    confirm: Literal["yes", "no", "unclear", "none"] = "none"
    signals: list[Signal] = Field(default_factory=list)

    def to_signals(self, said: str) -> BookingSignals:
        on = set(self.signals)
        pref = None
        p = self.preference
        if p is not None and (
            p.days or p.part_of_day != "any" or p.from_hour is not None or p.to_hour is not None
        ):
            pref = Preference(
                tuple(p.days), p.part_of_day, from_hour=p.from_hour, to_hour=p.to_hour
            )
        return BookingSignals(
            consent=self.consent,
            pick=self.pick,
            other_times=self.other_times,
            preference=pref,
            confirm=self.confirm,
            wants_human="wants_human" in on,
            call_later="call_later" in on,
            voicemail="voicemail" in on,
            hostile="hostile" in on,
            injection_attempt="injection_attempt" in on,
            said=said,
        )


async def read_booking_turn(
    client: LLMClient, *, step: str, last_line: str, candidate_turn: str, call_id: str
) -> LLMResult[BookingOutput]:
    return await client.run(
        prompt=PROMPT,
        tier=ModelTier.EXTRACTION,
        output_schema=BookingOutput,
        instructions=f"Current step: {step}\nThe assistant just said:\n{last_line}",
        untrusted={"candidate_reply": candidate_turn[:1500] or "(silence)"},
        candidate_id=call_id,
        effort=EFFORT,
        trace_fields={"agent": "booking_reader", "step": step},
        trace_output=False,
    )
