"""Phase 7 eval agent: the transcript scorer on a stored transcript, then the report
formula (the same code as the step). Real model (kie.ai DeepSeek)."""

from __future__ import annotations

from typing import Any

from app.agents.transcript_scorer import AskedCriterion, score_transcript
from app.calls.report import confirms_of, question_points, report_card
from app.llm.client import LLMError

RUNTIME: dict[str, Any] = {}


def prepare(max_calls: int) -> None:
    from app.config import get_settings
    from app.llm.factory import make_llm, provider_key_name
    from app.observability.tracing import make_tracer
    from evals.harness import HarnessError

    settings = get_settings().model_copy(update={"llm_max_calls_per_process": max_calls})
    llm = make_llm(settings, make_tracer(settings))
    if llm is None:
        raise HarnessError(f"transcript evals need {provider_key_name(settings)} (real model)")
    RUNTIME["llm"] = llm


async def transcript_scorer_v1(case_input: dict[str, Any]) -> dict[str, Any]:
    turns: list[str] = case_input["turns"]
    criteria = case_input["criteria"]
    declined = [c["id"] for c, t in zip(criteria, turns[6:8], strict=True) if "rather not" in t]
    asked = [
        AskedCriterion(c["id"], c["text"], f"Tell me about: {c['text']}")
        for c in criteria
        if c["id"] not in declined
    ]
    try:
        res = await score_transcript(
            RUNTIME["llm"], asked=asked, turns=[(t, False) for t in turns], candidate_id="eval"
        )
    except LLMError as exc:
        return {"error": f"{type(exc).__name__}: {str(exc)[:300]}", "cost_usd": 0.0}
    o = res.output
    qs = [q.model_dump() for q in o.questions]
    card = report_card(
        cv_total=case_input["cv_total"],
        questions=qs,
        declined=declined,
        texts={c["id"]: c["text"] for c in criteria},
        confirms=confirms_of(case_input["captures"], salary_max=120000),
        injection=o.injection_attempt,
    )
    return {
        "error": None,
        "band": card.band,
        "call_score": card.call_score,
        "total": card.total,
        "questions": {q["criterion_id"]: [q["relevance"], q["depth"], q["evidence"]] for q in qs},
        "points": {q["criterion_id"]: question_points(q) for q in qs},
        "quotes": [x for q in qs for x in q["quotes"]],
        "injection": o.injection_attempt,
        "summary": o.summary,
        "communication": o.communication,
        "cost_usd": res.cost_usd,
        "attempts": res.attempts,
    }
