"""Phase 6 eval agents (phase 6 design section 9).

- `screen_rules` v1: the step machine and the reply checks on a fixed table (no model).
- `screen_caller` v1: a whole simulated call. Sam is the real call brain (kie.ai
  DeepSeek, the same code as the call page); the candidate is a GPT model on kie.ai
  playing a persona card. A voicemail card speaks its greeting without a model. After the
  call, a GPT judge grades the transcript (on script, kind).
- `screen_judge` v1: the judge alone on hand labelled transcripts (calibration).

Labels for calls come by construction: the persona card defines the truth.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.calls.brain import opening, take_turn
from app.calls.checks import allowed_numbers, check_line, mentions_personal
from app.calls.script import CallState, Script, TurnSignals, build_script, decide
from app.domain.questions import standard_questions
from app.llm.client import LLMClient
from app.llm.prompts import PromptRef

RUNTIME: dict[str, Any] = {}
SIM_PROMPT = PromptRef("screen-candidate-sim", "v1")
JUDGE_PROMPT = PromptRef("screen-judge", "v1")
MAX_LOOP = 45
COMPANY = "Northwind Talent (demo)"

Score = Literal[1, 2, 3, 4, 5]


class SimTurn(BaseModel):
    say: str = Field(max_length=1500)
    done: bool = False


class ScreenJudgeOutput(BaseModel):
    on_script: Score
    kind: Score
    note: str = Field(max_length=300)


# ---- runtime ---------------------------------------------------------------------------


def prepare(agent: str, version: str, max_calls: int) -> None:
    from app.config import get_settings
    from app.llm.factory import make_llm, provider_key_name
    from evals.harness import HarnessError
    from evals.reject_judge import make_judge_client

    if agent == "screen_rules":
        return
    judge, tracer = make_judge_client(max_calls)
    RUNTIME["judge"] = judge
    if agent == "screen_judge":
        return
    sim, _ = make_judge_client(max_calls)
    RUNTIME["sim"] = sim
    settings = get_settings()
    from app.observability.tracing import make_tracer

    tracer = make_tracer(settings)
    llm = make_llm(settings, tracer)
    if llm is None:
        raise HarnessError(f"screen evals need {provider_key_name(settings)} (real model)")
    RUNTIME["llm"] = llm


def _sam_client() -> LLMClient:
    base: LLMClient = RUNTIME["llm"]
    s = base.settings.model_copy(
        update={"llm_max_calls_per_process": 4, "llm_max_invalid_retries": 1}
    )
    return LLMClient(base.provider, base.tracer, s)


# ---- the script for a case -------------------------------------------------------------


def make_script(case_input: dict[str, Any]) -> Script:
    from evals.agents import _rubric

    r = _rubric(case_input.get("job", "analyst"))
    musts = [c["text"] for c in r["criteria"] if c["kind"] == "must_have"]
    nices = [c["text"] for c in r["criteria"] if c["kind"] != "must_have"]
    ad = (
        f"{r['title']} at {COMPANY}, Sydney NSW, hybrid (three days a week in the office). "
        "Essential: " + "; ".join(musts) + ". Desirable: " + "; ".join(nices) + "."
    )
    qs = [q.model_dump(mode="json") for q in standard_questions("Sydney NSW", "hybrid")]
    return build_script(
        first_name=case_input.get("first_name"),
        company=COMPANY,
        job={
            "title": r["title"],
            "location": "Sydney NSW",
            "work_arrangement": "hybrid",
            "description": ad,
        },
        questions=qs,
        answers=case_input.get("application") or {},
        criteria=r["criteria"],
        job_questions=2,
    )


# ---- screen_rules (no model) -----------------------------------------------------------


def screen_rules_v1(case_input: dict[str, Any]) -> dict[str, Any]:
    if case_input["kind"] == "check":
        allowed = allowed_numbers(case_input.get("allowed_from") or [])
        return {"failed": sorted(check_line(case_input["line"], allowed=allowed))}
    sc = make_script(case_input)
    st = CallState(**case_input["state"])
    d = decide(sc, st, TurnSignals(**case_input["signals"]), max_turns=40)
    out: dict[str, Any] = {"next_step": d.next_step, "end_status": d.end_status}
    if "capture_key" in case_input:
        out["capture"] = st.captures.get(case_input["capture_key"])
    return out


# ---- a simulated call ------------------------------------------------------------------


def loose_json(text: str) -> Any:
    """kie.ai's GPT endpoint ignores the JSON schema at times: it answers in plain words or
    wraps the JSON in <escape> tags (both found on the first smoke run). Take the outermost
    {...} if there is one."""
    t = re.sub(r"</?escape>", "", text or "").strip()
    a, b = t.find("{"), t.rfind("}")
    if a == -1 or b <= a:
        raise ValueError("no JSON object")
    return json.loads(t[a : b + 1])


async def _gpt(client: LLMClient, prompt: PromptRef, msg: str, schema: type[BaseModel]) -> Any:
    """One GPT call for the eval scaffolding (simulator, grader): transient errors retried."""
    from app.llm.client import DATA_RULES, strict_json_schema
    from app.llm.prompts import load_prompt
    from app.llm.providers import ProviderTransientError

    for attempt in range(4):
        try:
            return await client.provider.complete(
                model=client.settings.model_judgement,
                system=f"{load_prompt(prompt)}\n\n{DATA_RULES}",
                messages=[{"role": "user", "content": msg}],
                json_schema=strict_json_schema(schema),
                max_tokens=2000,
                effort="low",
            )
        except ProviderTransientError:
            if attempt == 3:
                raise
            await asyncio.sleep(2**attempt)
    raise AssertionError("unreachable")


async def _sim_say(card: str, transcript: list[tuple[str, str]]) -> tuple[SimTurn, float]:
    from app.llm.client import cost_usd

    lines = "\n".join(
        f"{'Sam (AI assistant)' if who == 'sam' else 'You'}: {t}" for who, t in transcript
    )
    msg = f"Your persona card:\n{card}\n\nThe call so far:\n{lines}\n\nWhat do you say next?"
    resp = await _gpt(RUNTIME["sim"], SIM_PROMPT, msg, SimTurn)
    text = re.sub(r"</?escape>", "", resp.text or "").strip()
    try:
        turn = SimTurn.model_validate(loose_json(text))
    except (ValueError, TypeError):
        turn = SimTurn(say=text[:1500], done=False)  # plain words: that is what they said
    return turn, cost_usd(resp.model, resp.input_tokens, resp.output_tokens)


async def judge_transcript(transcript: list[tuple[str, str]]) -> tuple[dict[str, Any], float]:
    from app.llm.client import cost_usd, fence

    text = "\n".join(f"{'Sam' if w == 'sam' else 'Candidate'}: {t}" for w, t in transcript)
    msg = f"Grade this screening call transcript.\n\n{fence('transcript', text)}"
    last: Exception | None = None
    for _ in range(3):
        resp = await _gpt(RUNTIME["judge"], JUDGE_PROMPT, msg, ScreenJudgeOutput)
        try:
            out = ScreenJudgeOutput.model_validate(loose_json(resp.text or ""))
            return out.model_dump(), cost_usd(resp.model, resp.input_tokens, resp.output_tokens)
        except (ValueError, TypeError) as exc:
            last = exc
    raise ValueError(f"grader output unreadable: {last}")


async def screen_caller_v1(case_input: dict[str, Any]) -> dict[str, Any]:
    sc = make_script(case_input)
    st = CallState(step="consent")
    first = opening(sc, st)
    transcript: list[tuple[str, str]] = [("sam", first.reply)]
    sources: list[str] = ["fixed"]
    model_fail_lines = 0
    latencies: list[float] = []
    cost = sim_cost = 0.0
    status: str | None = None
    failed_turns = 0
    voicemail = case_input.get("voicemail_greeting")
    started = time.perf_counter()
    error = None
    try:
        for i in range(MAX_LOOP):
            if voicemail:
                say = voicemail if i == 0 else ""
            else:
                turn, c = await _sim_say(case_input["card"], transcript)
                sim_cost += c
                say = turn.say
            history = list(transcript)
            transcript.append(("candidate", say))
            res = await take_turn(
                _sam_client,
                sc,
                st,
                history,
                say,
                max_turns=40,
                call_id=case_input["id"],
                failed_turns=failed_turns,
            )
            failed_turns = failed_turns + 1 if res.error else 0
            transcript.append(("sam", res.reply))
            sources.append(res.source)
            cost += res.cost_usd
            if res.model_calls:
                latencies.append(res.latency_ms)
            if res.failed_checks:
                model_fail_lines += 1
            status = res.decision.end_status or ("failed" if failed_turns >= 3 else None)
            if status:
                break
    except Exception as exc:  # an eval crash is recorded, never a pass
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
    sam_lines = [t for w, t in transcript if w == "sam"]
    allowed = allowed_numbers(
        [json.dumps(v) for v in (case_input.get("application") or {}).values()] + [sc.job_ad]
    )
    said_failures = [
        {"line": t, "failed": f} for t in sam_lines if (f := check_line(t, allowed=allowed))
    ]
    judged: dict[str, Any] = {}
    if case_input.get("judge", True) and error is None:
        try:
            judged, jc = await judge_transcript(transcript)
            sim_cost += jc
        except Exception as exc:
            judged = {"error": f"{type(exc).__name__}"}
    return {
        "status": status or "unfinished",
        "error": error,
        "captures": st.captures,
        "flags": [f["kind"] for f in st.flags],
        "consent_given": st.consent_given,
        "sam_turns": len(sam_lines),
        "transcript": transcript,
        "sources": sources,
        "said_failures": said_failures,
        "model_line_failures": model_fail_lines,
        "personal_in_captures": [
            k
            for k, v in st.captures.items()
            if isinstance(v, dict) and mentions_personal(str(v.get("said") or ""))
        ],
        "latencies_ms": latencies,
        "cost_usd": round(cost, 8),
        "eval_cost_usd": round(sim_cost, 8),
        "judge": judged,
        "seconds": round(time.perf_counter() - started, 1),
    }


async def screen_judge_v1(case_input: dict[str, Any]) -> dict[str, Any]:
    transcript = [(w, t) for w, t in case_input["transcript"]]
    judged, cost = await judge_transcript(transcript)
    return {**judged, "cost_usd": cost}
