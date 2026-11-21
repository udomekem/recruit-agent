"""Insights (phase 9 brief; master plan 7.2): cost per stage and per booked interview,
the recruiter agreement rate per stage, guardrail hit rates and the weekly re-grades.
Everything comes from numbers already stored with each output; no text is read."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select

from app.db.models import (
    Booking,
    Candidate,
    CvParse,
    Decision,
    JobMatch,
    OnlineEval,
    RejectionDraft,
    Score,
    ScreenCall,
    ScreenReport,
    ScreenTurn,
)
from app.db.session import SessionMaker
from app.scoring.agreement import agreement


async def insights(sessions: SessionMaker, job_id: uuid.UUID | None = None) -> dict[str, Any]:
    async with sessions() as s:

        def scoped(q: Any, col: Any) -> Any:
            if job_id is None:
                return q
            return q.join(Candidate, Candidate.id == col).where(Candidate.job_id == job_id)

        async def total(model: Any, extra: Any = None) -> float:
            q = select(func.coalesce(func.sum(model.cost_usd), 0.0))
            if extra is not None:
                q = q.where(extra)
            q = scoped(q, model.candidate_id)
            return float((await s.execute(q)).scalar_one() or 0.0)

        costs = {
            "parse": await total(CvParse),
            "score": await total(Score),
            "match": await total(JobMatch),
            "rejection": await total(RejectionDraft),
            "screen_call": await total(ScreenCall, ScreenCall.purpose == "screen"),
            "screen_report": await total(ScreenReport),
            "booking_call": await total(ScreenCall, ScreenCall.purpose == "booking"),
        }
        q_c = select(func.count()).select_from(Candidate)
        if job_id is not None:
            q_c = q_c.where(Candidate.job_id == job_id)
        candidates = int((await s.execute(q_c)).scalar_one())
        q_b = scoped(select(func.count()).select_from(Booking), Booking.candidate_id)
        booked = int((await s.execute(q_b)).scalar_one())

        q_d = scoped(
            select(Decision.stage, Decision.recommended, Decision.decision), Decision.candidate_id
        )
        by_stage: dict[str, list[tuple[str, str]]] = {}
        for stage, rec, dec in (await s.execute(q_d)).all():
            by_stage.setdefault(stage or "cv", []).append((rec, dec))

        async def count(q: Any) -> int:
            return int((await s.execute(q)).scalar_one())

        guard = {
            "cv_injection_flags": await count(
                scoped(
                    select(func.count()).select_from(Score).where(Score.injection_suspected),
                    Score.candidate_id,
                )
            ),
            "rejection_fallbacks": await count(
                scoped(
                    select(func.count())
                    .select_from(RejectionDraft)
                    .where(RejectionDraft.source == "template"),
                    RejectionDraft.candidate_id,
                )
            ),
            "call_safe_lines": await count(
                select(func.count()).select_from(ScreenTurn).where(ScreenTurn.source == "safe_line")
            ),
            "call_turns": await count(
                select(func.count()).select_from(ScreenTurn).where(ScreenTurn.speaker == "sam")
            ),
            "screen_injection_flags": await count(
                scoped(
                    select(func.count())
                    .select_from(ScreenReport)
                    .where(ScreenReport.injection_suspected),
                    ScreenReport.candidate_id,
                )
            ),
        }
        regrades = [
            {
                "kind": r.kind,
                "ran_at": r.ran_at.isoformat(),
                "sample_size": r.sample_size,
                "scores": r.scores,
                "lowest": r.lowest,
            }
            for r in (
                await s.execute(select(OnlineEval).order_by(OnlineEval.ran_at.desc()).limit(12))
            ).scalars()
        ]

    spend = round(sum(costs.values()), 4)
    return {
        "costs": {k: round(v, 4) for k, v in costs.items()},
        "total_cost_usd": spend,
        "candidates": candidates,
        "cost_per_candidate_usd": round(spend / candidates, 5) if candidates else None,
        "interviews_booked": booked,
        "cost_per_booked_interview_usd": round(spend / booked, 4) if booked else None,
        "agreement": {stage: agreement(pairs).as_dict() for stage, pairs in by_stage.items()},
        "guardrails": guard,
        "safe_line_rate": round(guard["call_safe_lines"] / guard["call_turns"], 4)
        if guard["call_turns"]
        else None,
        "regrades": regrades,
    }
