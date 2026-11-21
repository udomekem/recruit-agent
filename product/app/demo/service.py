"""Demo mode (phase 10 brief): a visitor plays the recruiter on one synthetic application.

Safety by design:
- Only demo jobs (`jobs.demo`) and only our synthetic sample CVs: a visitor never
  uploads a CV or types personal details, so no real personal data enters the demo.
- The visitor's session is a signed token bound to one demo candidate; actions on it can
  only touch that candidate, and only the moves a recruiter could make.
- A daily model spend cap: when the demo candidates of the day have cost
  DEMO_DAILY_USD, new demos pause until tomorrow (existing ones carry on).
- Demo candidates are erased after DEMO_RETENTION_HOURS (the retention job).
- Calls are the typed chat or a Vapi web call; never a phone call.
"""

from __future__ import annotations

import hashlib
import hmac
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.config import Settings
from app.db.models import (
    Candidate,
    CvParse,
    Job,
    JobMatch,
    RejectionDraft,
    Score,
    ScreenCall,
    ScreenReport,
)
from app.db.session import SessionMaker

DATASETS = Path(__file__).resolve().parents[2] / "evals" / "datasets"
SAMPLES_PER_JOB = 3
# some eval CVs have no screening answers (a bulk upload case); the demo applies with these
DEFAULT_ANSWERS = {
    "right_to_work": "yes",
    "expected_salary": "100000",
    "notice_period": "3 to 4 weeks",
    "location_fit": "yes",
    "current_role": "see CV",
}


class DemoRefused(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Sample:
    id: str
    job_kind: str
    label: str  # e.g. "Strong match", described without personal details
    file: str
    answers: dict[str, Any]


def samples() -> list[Sample]:
    """Synthetic CVs from the phase 3 eval set: a strong, a middle and a weak one per job."""
    import json

    rows = [json.loads(x) for x in (DATASETS / "score-v1.jsonl").read_text().splitlines()]
    out = []
    for kind in ("analyst", "nurse", "site"):
        mine = [r for r in rows if r["input"]["job"] == kind]
        mine.sort(key=lambda r: -float(r["expected"].get("total", 0)))
        picks = [mine[0], mine[len(mine) // 2], mine[-1]][:SAMPLES_PER_JOB]
        for r, label in zip(
            picks, ("A strong match", "A partial match", "A weak match"), strict=False
        ):
            out.append(
                Sample(
                    r["id"],
                    kind,
                    label,
                    r["input"]["file"],
                    r["input"].get("answers") or DEFAULT_ANSWERS,
                )
            )
    return out


def _secret(settings: Settings) -> bytes:
    from app.calls.service import _secret as call_secret

    return b"demo:" + call_secret(settings)


def demo_token(candidate_id: uuid.UUID, settings: Settings) -> str:
    mac = hmac.new(_secret(settings), candidate_id.bytes, hashlib.sha256).hexdigest()[:40]
    return f"{candidate_id.hex}.{mac}"


def candidate_of(token: str, settings: Settings) -> uuid.UUID:
    try:
        hex_id, _ = token.split(".", 1)
        cid = uuid.UUID(hex=hex_id)
    except (ValueError, TypeError) as exc:
        raise DemoRefused("this demo link is not valid", 404) from exc
    if not hmac.compare_digest(demo_token(cid, settings), token):
        raise DemoRefused("this demo link is not valid", 404)
    return cid


async def demo_jobs(sessions: SessionMaker) -> list[Job]:
    async with sessions() as s:
        return list(
            (
                await s.execute(
                    select(Job).where(Job.demo.is_(True), Job.state == "OPEN").order_by(Job.title)
                )
            ).scalars()
        )


async def spent_today(sessions: SessionMaker, *, now: datetime | None = None) -> float:
    start = (now or datetime.now(UTC)) - timedelta(hours=24)
    total = 0.0
    async with sessions() as s:
        for model in (CvParse, Score, JobMatch, RejectionDraft, ScreenCall, ScreenReport):
            q = (
                select(func.coalesce(func.sum(model.cost_usd), 0.0))
                .join(Candidate, Candidate.id == model.candidate_id)
                .where(Candidate.demo.is_(True), Candidate.created_at >= start)
            )
            total += float((await s.execute(q)).scalar_one() or 0.0)
    return round(total, 6)


async def start_demo(
    pipeline: Any, storage: Any, *, job_id: uuid.UUID, sample_id: str, settings: Settings
) -> uuid.UUID:
    """A new demo application: the sample CV, a made up name, and our test inbox address."""
    from app.intake.service import Application, submit

    if await spent_today(pipeline.sessions) >= settings.demo_daily_usd:
        raise DemoRefused("The demo has reached today's limit. Please try again tomorrow.", 503)
    jobs = {j.id: j for j in await demo_jobs(pipeline.sessions)}
    if job_id not in jobs:
        raise DemoRefused("pick one of the demo jobs", 404)
    sample = next((x for x in samples() if x.id == sample_id), None)
    if sample is None:
        raise DemoRefused("pick one of the sample CVs", 404)
    n = random.randint(1000, 9999)
    result = await submit(
        pipeline,
        storage,
        Application(
            job_id=job_id,
            source="apply_page",
            full_name=f"Demo Visitor {n}",
            email=f"demo-{uuid.uuid4().hex[:12]}@demo.example",
            phone=None,
            cv_bytes=(DATASETS / sample.file).read_bytes(),
            cv_filename=Path(sample.file).name,
            answers={k: str(v) for k, v in sample.answers.items()},
            candidate_consented=True,
        ),
        cv_max_bytes=settings.cv_max_bytes,
    )
    async with pipeline.sessions() as s, s.begin():
        c = await s.get(Candidate, result.candidate_id)
        assert c is not None
        c.demo = True
    return result.candidate_id


async def status(pipeline: Any, candidate_id: uuid.UUID, settings: Settings) -> dict[str, Any]:
    from app.calls.service import call_url

    async with pipeline.sessions() as s:
        c = await s.get(Candidate, candidate_id)
        if c is None or not c.demo or c.erased_at is not None:
            raise DemoRefused("this demo has ended", 410)
        score = (
            await s.execute(
                select(Score)
                .where(Score.candidate_id == c.id)
                .order_by(Score.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        calls = list(
            (
                await s.execute(
                    select(ScreenCall)
                    .where(ScreenCall.candidate_id == c.id)
                    .order_by(ScreenCall.created_at)
                )
            ).scalars()
        )
        report = (
            await s.execute(select(ScreenReport).where(ScreenReport.candidate_id == c.id))
        ).scalar_one_or_none()
        draft = (
            await s.execute(
                select(RejectionDraft)
                .where(RejectionDraft.candidate_id == c.id)
                .order_by(RejectionDraft.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        state, version = c.state, c.state_version
    open_calls = {
        x.purpose: call_url(x.id, settings) for x in calls if x.status in ("invited", "in_progress")
    }
    booking = None
    if state in ("BOOKING_CALL_DONE", "INTERVIEW_BOOKED"):
        from app.booking.slots import Slot, say
        from app.db.models import Booking

        async with pipeline.sessions() as s:
            b = (
                await s.execute(select(Booking).where(Booking.candidate_id == candidate_id))
            ).scalar_one_or_none()
        booking = say(Slot(b.starts_at, b.ends_at), b.candidate_tz) if b else None
    return {
        "state": state,
        "version": version,
        "score": None
        if score is None
        else {
            "total": score.total,
            "band": score.band,
            "reasons": score.reasons[:4],
            "criteria": [
                {"id": j["criterion_id"], "verdict": j["verdict"], "quote": j.get("quote", "")}
                for j in score.judgements
            ],
        },
        "screen_call_url": open_calls.get("screen"),
        "booking_call_url": open_calls.get("booking"),
        "report": None
        if report is None
        else {
            "band": report.band,
            "call_score": report.call_score,
            "total": report.total,
            "summary": report.summary,
            "reasons": report.reasons,
        },
        "rejection_email": draft.body if draft is not None else None,
        "booking": booking,
    }


DEMO_MOVES = {
    "shortlist": ("SCORED", "SHORTLISTED"),
    "reject": ("SCORED", "REJECTED"),
    "advance": ("SCREEN_SCORED", "ADVANCED"),
    "reject_after_call": ("SCREEN_SCORED", "REJECTED"),
}


async def decide(pipeline: Any, candidate_id: uuid.UUID, choice: str, *, version: int) -> None:
    """The visitor's recruiter decision, recorded like a real one (stage, agreement)."""
    from app.domain.states import ActorType, CandidateState
    from app.workflow.decisions import decision_extra
    from app.workflow.machine import apply_transition, get_candidate

    if choice not in DEMO_MOVES:
        raise DemoRefused("unknown choice", 400)
    want_from, to = DEMO_MOVES[choice]
    cand = await get_candidate(pipeline.sessions, candidate_id)
    if cand.state.value != want_from:
        raise DemoRefused(f"not possible now (the candidate is {cand.state.value})", 409)
    stage = "screen" if want_from == "SCREEN_SCORED" else "cv"
    reason = "Demo visitor's decision (acting as the recruiter)"
    extra = await decision_extra(
        pipeline.sessions,
        candidate_id,
        choice={"shortlist": "shortlist", "advance": "advance"}.get(choice, "reject"),
        reason=reason,
        actor_id="demo-visitor",
        stage=stage,
    )
    moved = await apply_transition(
        pipeline.sessions,
        candidate_id=candidate_id,
        to_state=CandidateState(to),
        actor_type=ActorType.RECRUITER,
        actor_id="demo-visitor",
        reason=reason,
        expected_state=cand.state,
        expected_version=version,
        extra=extra,
    )
    await pipeline.schedule(moved)


async def expired_demo_candidates(sessions: SessionMaker, *, hours: int) -> list[uuid.UUID]:
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sessions() as s:
        rows = await s.execute(
            select(Candidate.id).where(
                Candidate.demo.is_(True),
                Candidate.erased_at.is_(None),
                Candidate.created_at < cutoff,
            )
        )
        return list(rows.scalars())
