"""The real transcript score step (phase 7 design sections 2 to 4): SCREEN_CALL_DONE to
SCREEN_SCORED with a screen report, or NEEDS_REVIEW if the scorer fails twice.

Returns a decision; the pipeline applies it (state move and report row in one
transaction). The scorer sees only the candidate's turns (name replaced; turns flagged as
a protected detail or an instruction attempt marked "(ignore)") and the job criteria Sam
asked about.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from app.agents.screen_caller import _name_hider
from app.agents.transcript_scorer import AskedCriterion, score_transcript
from app.calls.report import confirms_of, question_points, report_card
from app.calls.service import load_script
from app.config import Settings
from app.db.models import Candidate, Job, Score, ScreenCall, ScreenTurn
from app.db.session import SessionMaker
from app.domain.states import CandidateState
from app.llm.client import LLMClient, LLMError

S = CandidateState
IGNORE_FLAGS = {"protected_detail", "injection_suspected"}


@dataclass
class ReportDecision:
    to_state: CandidateState
    reason: str
    row: dict[str, Any] | None = None
    trace: dict[str, Any] = field(default_factory=dict)
    use_stub: bool = False


async def run_transcript_score(
    sessions: SessionMaker,
    llm: LLMClient | None,
    candidate_id: uuid.UUID,
    *,
    settings: Settings,
) -> ReportDecision:
    async with sessions() as s:
        cand = await s.get(Candidate, candidate_id)
        if cand is None or cand.job_id is None:
            return ReportDecision(S.SCREEN_SCORED, "", use_stub=True)  # phase 0 test candidates
        call = (
            await s.execute(
                select(ScreenCall)
                .where(ScreenCall.candidate_id == candidate_id, ScreenCall.status == "completed")
                .order_by(ScreenCall.attempt.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if call is None:
            return ReportDecision(S.SCREEN_SCORED, "", use_stub=True)  # stub call (tests)
        if call.erased:
            return ReportDecision(S.NEEDS_REVIEW, "the call transcript was erased")
        job = await s.get(Job, cand.job_id)
        score = (
            await s.execute(
                select(Score)
                .where(Score.candidate_id == candidate_id)
                .order_by(Score.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if job is None or score is None:
            return ReportDecision(S.NEEDS_REVIEW, "no CV score to combine the call with")
        script = await load_script(s, call, settings)
        turns = list(
            (
                await s.execute(
                    select(ScreenTurn)
                    .where(ScreenTurn.call_id == call.id, ScreenTurn.speaker == "candidate")
                    .order_by(ScreenTurn.position)
                )
            ).scalars()
        )
        captures = dict(call.captures or {})
        flags = list(call.flags or [])
        call_id, score_id, cv_total, salary_max = call.id, score.id, score.total, job.salary_max

    # Which job questions were asked (their step was reached), declined, or answered.
    job_steps = [st for st in script.steps if st.kind == "job"]
    asked = [st for st in job_steps if st.key in captures]
    answered = [st for st in asked if captures[st.key].get("answered")]
    declined = [st.key for st in asked if not captures[st.key].get("answered")]
    ignore_turns = {int(f.get("turn", -1)) for f in flags if f.get("kind") in IGNORE_FLAGS}
    hide = _name_hider(script.first_name)
    numbered = [(hide(t.text), i in ignore_turns) for i, t in enumerate(turns, 1)]
    confirms = confirms_of(captures, salary_max=salary_max)
    texts = {st.key: st.question for st in job_steps}

    out_questions: list[dict[str, Any]] = []
    llm_fields: dict[str, Any] = {}
    communication = summary = ""
    red_flags: list[dict[str, Any]] = []
    injection = any(f.get("kind") == "injection_suspected" for f in flags)
    if answered:
        if llm is None:
            return ReportDecision(
                S.NEEDS_REVIEW, "no language model configured (provider key not set)"
            )
        crit = {c.get("id"): c for c in await _criteria(sessions, cand_job=job.id)}
        try:
            result = await score_transcript(
                llm,
                asked=[
                    AskedCriterion(
                        st.key, str(crit.get(st.key, {}).get("text", st.question)), st.question
                    )
                    for st in answered
                ],
                turns=numbered,
                candidate_id=str(candidate_id),
            )
        except LLMError as exc:
            return ReportDecision(
                S.NEEDS_REVIEW,
                f"transcript scorer failed: {type(exc).__name__}",
                trace={"outcome": "scorer_failed", "error": type(exc).__name__},
            )
        o = result.output
        out_questions = [q.model_dump() for q in o.questions]
        communication, summary = o.communication, o.summary
        red_flags = [f.model_dump() for f in o.red_flags]
        injection = injection or o.injection_attempt
        llm_fields = {
            "prompt_id": result.prompt_id,
            "prompt_version": result.prompt_version,
            "model": result.model,
            "cost_usd": result.cost_usd,
            "attempts": result.attempts,
        }
    card = report_card(
        cv_total=cv_total,
        questions=out_questions,
        declined=declined,
        texts=texts,
        confirms=confirms,
        injection=injection,
    )
    questions = [
        {**q, "points": question_points(q), "asked": True, "declined": False} for q in out_questions
    ] + [{"criterion_id": cid, "asked": True, "declined": True, "points": 0.0} for cid in declined]
    questions += [
        {"criterion_id": st.key, "asked": False} for st in job_steps if st.key not in captures
    ]
    call_txt = "no call score" if card.call_score is None else f"call {card.call_score:.0f}"
    return ReportDecision(
        S.SCREEN_SCORED,
        f"screen report: {card.band}, {call_txt}, total {card.total:.1f} (recommendation only)",
        row={
            "call_id": call_id,
            "score_id": score_id,
            "questions": questions,
            "confirms": confirms,
            "communication": communication,
            "red_flags": red_flags,
            "summary": summary,
            "flags": card.flags,
            "call_score": card.call_score,
            "cv_score": cv_total,
            "total": card.total,
            "band": card.band,
            "reasons": card.reasons,
            "injection_suspected": injection,
            **llm_fields,
        },
        trace={
            "outcome": "reported",
            "band": card.band,
            "call_score": card.call_score,
            "questions": len(answered),
            **{k: v for k, v in llm_fields.items() if k != "prompt_id"},
        },
    )


async def _criteria(sessions: SessionMaker, *, cand_job: uuid.UUID) -> list[dict[str, Any]]:
    from app.db.models import Rubric

    async with sessions() as s:
        job = await s.get(Job, cand_job)
        if job is None or job.approved_rubric_version is None:
            return []
        r = (
            await s.execute(
                select(Rubric).where(
                    Rubric.job_id == cand_job, Rubric.version == job.approved_rubric_version
                )
            )
        ).scalar_one_or_none()
        return list(r.criteria) if r is not None else []
