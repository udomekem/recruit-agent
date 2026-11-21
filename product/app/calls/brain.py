"""The call brain: one candidate turn in, Sam's next line out (phase 6 design sections 3
and 4). No database: the call page, Vapi and the eval simulator all drive this.

Order inside a turn:
1. the model reads the turn (signals) and drafts a reply;
2. code decides the next step or the ending from the signals (`decide`);
3. an ending gets its fixed closing line; otherwise the model's reply must ask the step
   code chose and pass every line check, else it is regenerated once with the failures
   named, else the step's fixed safe line is said.
A model failure (invalid output, provider down) re-asks the current step with the safe
line; three failed turns in a row end the call as `failed`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.agents.screen_caller import TurnOutput, read_turn
from app.calls.checks import allowed_numbers, check_line
from app.calls.script import CallState, Decision, Script, decide
from app.llm.client import LLMClient, LLMError

MAX_FAILED_TURNS = 3
ACKS = ("Thanks.", "Great, thanks.", "Got it.", "Thank you.", "Lovely, thanks.")


@dataclass
class TurnResult:
    reply: str
    source: str  # fixed | model | safe_line
    decision: Decision
    failed_checks: list[str] = field(default_factory=list)
    model_calls: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    model: str | None = None
    error: str | None = None


def opening(script: Script, state: CallState) -> TurnResult:
    state.turns += 1
    return TurnResult(script.opening(), "fixed", Decision("consent"))


async def take_turn(
    make_client: Callable[[], LLMClient],
    script: Script,
    state: CallState,
    history: list[tuple[str, str]],
    candidate_text: str,
    *,
    max_turns: int,
    call_id: str,
    failed_turns: int = 0,
) -> TurnResult:
    """history: (speaker, text) before this candidate turn. Mutates `state`."""
    current = script.step(state.step)
    if current is None:
        raise ValueError(f"unknown step {state.step}")
    started = time.perf_counter()
    calls, cost, model = 0, 0.0, None

    async def read(feedback: str | None = None) -> TurnOutput:
        nonlocal calls, cost, model
        client = make_client()
        res = await read_turn(
            client,
            script=script,
            current=current,
            next_step=script.after(current.id),
            history=history,
            candidate_turn=candidate_text,
            call_id=call_id,
            feedback=feedback,
        )
        calls += res.attempts
        cost += res.cost_usd
        model = res.model
        return res.output

    def done(
        reply: str, source: str, decision: Decision, failed: list[str], err: str | None
    ) -> TurnResult:
        state.turns += 1
        return TurnResult(
            reply,
            source,
            decision,
            failed,
            calls,
            round(cost, 8),
            round((time.perf_counter() - started) * 1000, 1),
            model,
            err,
        )

    try:
        out = await read()
    except LLMError as exc:
        err = f"{type(exc).__name__}: {str(exc)[:200]}"
        if failed_turns + 1 >= MAX_FAILED_TURNS:
            d = Decision(None, "failed")
            return done(script.close("failed"), "fixed", d, [], err)
        d = Decision(current.id, retry=True)
        return done(script.safe_line(current, retry=True), "safe_line", d, [], err)

    decision = decide(script, state, out.to_signals(candidate_text), max_turns=max_turns)
    if decision.end_status is not None:
        line = script.close(decision.end_status, time_limit=decision.time_limit)
        return done(line, "fixed", decision, [], None)

    target = script.step(decision.next_step or "")
    assert target is not None
    # Code says the lines that carry facts or consent (phase 6 evals: the model asked
    # "what's your salary?" instead of reading back the application answer, so a changed
    # answer was never noticed): the consent re-ask, and reading back an application answer.
    if target.kind == "consent" or (
        target.kind == "confirm" and target.application_value is not None
    ):
        if decision.retry:
            line = script.safe_line(target, retry=True)
        else:
            line = f"{ACKS[state.turns % len(ACKS)]} {script.safe_line(target)}"
        if decision.warn:
            line = f"{script.HOSTILE_WARNING} {line}"
        return done(line, "fixed", decision, [], None)
    allowed = allowed_numbers(
        [
            json.dumps(current.application_value),
            json.dumps(target.application_value),
            script.job_ad,
            script.location,
        ]
    )

    def problems(o: TurnOutput) -> list[str]:
        failed = check_line(o.reply, allowed=allowed)
        if o.reply_asks != decision.reply_asks:
            failed.append("asks_wrong_step")
        return failed

    failed = problems(out)
    source = "model"
    line = out.reply
    if failed:
        try:
            again = await read(
                f"failed checks {', '.join(failed)}; the reply must ask step "
                f"{decision.reply_asks!r} ({target.question})"
            )
            again_failed = problems(again)
        except LLMError:
            again_failed = ["model_error"]
            again = None
        if again is not None and not again_failed:
            line = again.reply
        else:
            line = script.safe_line(target, retry=decision.retry)
            source = "safe_line"
    if decision.warn:
        line = f"{script.HOSTILE_WARNING} {line}"
    return done(line, source, decision, failed, None)
