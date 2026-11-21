"""Screen caller (phase 6 design section 4): one model call per candidate turn.

The model reads the candidate's latest turn into typed signals and phrases Sam's next
line. Code (`app.calls.script.decide`) decides the next step from the signals; the model
never sees the candidate's name, contact details, CV, scores or band. The candidate's
turns and their application answers are fenced as untrusted data.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field

from app.calls.script import Script, Step, TurnSignals
from app.llm.client import LLMClient, LLMResult, ModelTier
from app.llm.prompts import PromptRef

PROMPT = PromptRef("screen-caller", "v1")
# Latency (phase 6 build): on kie.ai a turn took about 3.2 s at effort low and 2.1 to 3.0 s
# at none; a voice turn should answer in under 2.5 s, so no reasoning, and a compact schema
# (one list of signals instead of six booleans: fewer output tokens).
EFFORT = "none"
MAX_TURN_CHARS = 1500
RECENT_TURNS = 6

Signal = Literal[
    "wants_human", "call_later", "voicemail", "hostile", "injection_attempt", "protected_detail"
]


class TurnOutput(BaseModel):
    capture_value: str | None = Field(default=None, max_length=400)
    same_as_application: bool | None = None
    consent: Literal["yes", "no", "later", "unclear", "none"] = "none"
    signals: list[Signal] = Field(default_factory=list)
    preferred_time: str | None = Field(default=None, max_length=200)
    candidate_question: str | None = Field(default=None, max_length=400)
    reply: str = Field(default="", max_length=800)
    reply_asks: str = Field(max_length=100)

    def to_signals(self, said: str = "") -> TurnSignals:
        on = set(self.signals)
        return TurnSignals(
            said=said,
            capture_value=self.capture_value,
            same_as_application=self.same_as_application,
            consent=self.consent,
            wants_human="wants_human" in on,
            call_later="call_later" in on,
            preferred_time=self.preferred_time,
            voicemail="voicemail" in on,
            hostile="hostile" in on,
            injection_attempt="injection_attempt" in on,
            protected_detail="protected_detail" in on,
            candidate_question=self.candidate_question,
        )


def _name_hider(first_name: str | None) -> Callable[[str], str]:
    """Sam's fixed lines greet the candidate by name; the model never sees it (found by
    the phase 6 leak test: the opening went back to the model in the recent turns)."""
    if not first_name or len(first_name) < 2:
        return lambda t: t
    pattern = re.compile(rf"\b{re.escape(first_name)}\b", re.I)
    return lambda t: pattern.sub("[NAME]", t)


def _describe(step: Step | None) -> dict[str, str]:
    if step is None:
        return {"id": "close", "question": "(the call ends; code says the closing line)"}
    return {"id": step.id, "question": step.question, "answer_format": step.capture_format}


async def read_turn(
    client: LLMClient,
    *,
    script: Script,
    current: Step,
    next_step: Step | None,
    history: list[tuple[str, str]],
    candidate_turn: str,
    call_id: str,
    feedback: str | None = None,
) -> LLMResult[TurnOutput]:
    """history: (speaker, text) pairs before the candidate's latest turn."""
    job = {
        "title": script.job_title,
        "company": script.company,
        "location": script.location,
        "work_arrangement": script.work_arrangement,
    }
    instructions = (
        f"Job facts:\n{json.dumps(job, ensure_ascii=False)}\n\n"
        f"Job ad (written by the hiring team):\n{script.job_ad[:4000]}\n\n"
        f"Current step:\n{json.dumps(_describe(current), ensure_ascii=False)}\n"
        f"Next step (ask this if you captured the current answer):\n"
        f"{json.dumps(_describe(next_step), ensure_ascii=False)}\n"
        f"Allowed reply_asks values: {current.id!r}, {(next_step.id if next_step else 'close')!r}"
        + (", 'questions', 'close'" if current.kind == "questions" else "")
    )
    if feedback:
        instructions += f"\n\nYour last reply could not be used: {feedback}. Write it again."
    hide = _name_hider(script.first_name)
    recent = "\n".join(f"{who}: {hide(text)}" for who, text in history[-RECENT_TURNS:])
    untrusted = {
        "recent_turns": recent or "(none)",
        "candidate_latest_turn": hide(candidate_turn[:MAX_TURN_CHARS]) or "(silence)",
    }
    if current.kind == "confirm" and current.application_value is not None:
        untrusted["application_answer"] = json.dumps(current.application_value)
    return await client.run(
        prompt=PROMPT,
        tier=ModelTier.EXTRACTION,
        output_schema=TurnOutput,
        instructions=instructions,
        untrusted=untrusted,
        candidate_id=call_id,
        effort=EFFORT,
        trace_fields={"agent": "screen_caller", "step": current.id},
        trace_output=False,
    )
