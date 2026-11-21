"""The weekly re-grade (master plan 7.2; phase 9 brief Q2). Samples recent rejection
emails and completed screening calls, grades them with the GPT judges used in the phase 5
and 6 evals, and stores the mean scores only (no text). Off unless
ONLINE_EVALS_ENABLED; `make regrade` runs it once by hand."""

from __future__ import annotations

import random
from statistics import mean
from typing import Any

from sqlalchemy import select

from app.config import Settings
from app.db.models import (
    Candidate,
    Job,
    OnlineEval,
    OutboundEmail,
    RejectionDraft,
    ScreenCall,
    ScreenTurn,
)
from app.db.session import SessionMaker


async def _sample_emails(sessions: SessionMaker, n: int) -> list[tuple[str, str]]:
    async with sessions() as s:
        rows = (
            await s.execute(
                select(RejectionDraft, Job.title)
                .join(OutboundEmail, OutboundEmail.draft_id == RejectionDraft.id)
                .join(Candidate, Candidate.id == RejectionDraft.candidate_id)
                .join(Job, Job.id == Candidate.job_id, isouter=True)
                .where(OutboundEmail.status == "sent", RejectionDraft.erased.is_(False))
                .order_by(OutboundEmail.sent_at.desc())
                .limit(n * 3)
            )
        ).all()
    picked = random.sample(rows, min(n, len(rows)))
    return [(title or "the role", d.body) for d, title in picked]


async def _sample_calls(sessions: SessionMaker, n: int) -> list[list[tuple[str, str]]]:
    async with sessions() as s:
        calls = list(
            (
                await s.execute(
                    select(ScreenCall)
                    .where(
                        ScreenCall.status == "completed",
                        ScreenCall.erased.is_(False),
                        ScreenCall.candidate_id.is_not(None),
                    )
                    .order_by(ScreenCall.ended_at.desc())
                    .limit(n * 3)
                )
            ).scalars()
        )
        picked = random.sample(calls, min(n, len(calls)))
        out = []
        for c in picked:
            turns = (
                await s.execute(
                    select(ScreenTurn)
                    .where(ScreenTurn.call_id == c.id)
                    .order_by(ScreenTurn.position)
                )
            ).scalars()
            out.append([(t.speaker, t.text) for t in turns])
        return out


async def run_regrade(sessions: SessionMaker, settings: Settings) -> str:
    from evals.reject_judge import judge_email, make_judge_client
    from evals.screen_agents import RUNTIME, judge_transcript

    client, _tracer = make_judge_client(200)
    done = []
    emails = await _sample_emails(sessions, settings.regrade_emails)
    if emails:
        scores: list[dict[str, int]] = []
        cost = 0.0
        for title, body in emails:
            r = await judge_email(client, job_title=title, requirements=[], email=body)
            scores.append(r.output.scores())
            cost += r.cost_usd
        await _store(sessions, "rejection", scores, cost, client.settings.model_judgement)
        done.append(f"{len(scores)} emails")
    calls = await _sample_calls(sessions, settings.regrade_transcripts)
    if calls:
        RUNTIME["judge"] = client
        scores, cost = [], 0.0
        for tr in calls:
            j, c = await judge_transcript(tr)
            scores.append({"on_script": int(j["on_script"]), "kind": int(j["kind"])})
            cost += c
        await _store(sessions, "screen_call", scores, cost, client.settings.model_judgement)
        done.append(f"{len(scores)} calls")
    return ", ".join(done) or "nothing to grade"


async def _store(
    sessions: SessionMaker, kind: str, scores: list[dict[str, int]], cost: float, model: str
) -> None:
    dims: dict[str, Any] = {d: round(mean(s[d] for s in scores), 3) for d in scores[0]}
    lowest = min(min(s.values()) for s in scores)
    async with sessions() as s, s.begin():
        s.add(
            OnlineEval(
                kind=kind,
                sample_size=len(scores),
                scores=dims,
                lowest=float(lowest),
                cost_usd=round(cost, 6),
                model=model,
            )
        )
