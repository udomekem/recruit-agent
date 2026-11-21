"""Operations (phase 9 brief).

- Dead letter: a job that fails its last try is recorded in `failed_jobs` (ids only) and
  can be retried or dismissed by a recruiter (audited in the job's own audit trail where
  there is one).
- Call sweep: a call that ended but whose candidate did not move (a crash between the
  call's last turn and the move) is finished on the next sweep: the kill test.
- Retention: applications are erased `retention_months` after their job closed (the
  collection notice promise), through the normal erasure path.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.db.models import Candidate, FailedJob, Job, ScreenCall
from app.db.session import SessionMaker
from app.domain.states import CandidateState

S = CandidateState
QUEUED_FOR = {"screen": S.SCREEN_CALL_QUEUED, "booking": S.BOOKING_CALL_QUEUED}


async def record_failure(
    sessions: SessionMaker, *, kind: str, args: list[Any], error: str, tries: int
) -> uuid.UUID:
    async with sessions() as s, s.begin():
        row = FailedJob(kind=kind, args=[str(a) for a in args], error=error[:2000], tries=tries)
        s.add(row)
        await s.flush()
        return row.id


async def open_failures(sessions: SessionMaker) -> list[dict[str, Any]]:
    async with sessions() as s:
        rows = (
            await s.execute(
                select(FailedJob)
                .where(FailedJob.status == "open")
                .order_by(FailedJob.first_seen.desc())
                .limit(200)
            )
        ).scalars()
        return [
            {
                "id": str(r.id),
                "kind": r.kind,
                "args": r.args,
                "error": r.error[:300],
                "tries": r.tries,
                "first_seen": r.first_seen.isoformat(),
            }
            for r in rows
        ]


async def resolve_failure(
    sessions: SessionMaker, failure_id: uuid.UUID, *, action: str, actor_id: str
) -> FailedJob | None:
    async with sessions() as s, s.begin():
        row = (
            await s.execute(select(FailedJob).where(FailedJob.id == failure_id).with_for_update())
        ).scalar_one_or_none()
        if row is None or row.status != "open":
            return None
        row.status = "retried" if action == "retry" else "dismissed"
        row.resolved_by, row.resolved_at = actor_id, datetime.now(UTC)
        # a detached copy for the caller (expunging the row itself lost the update: a
        # second retry was accepted, found by the phase 9 test)
        return FailedJob(
            id=row.id,
            kind=row.kind,
            args=list(row.args),
            error=row.error,
            tries=row.tries,
            status=row.status,
        )


async def ended_calls_not_moved(sessions: SessionMaker) -> list[Any]:
    """Endings to apply again: the call ended, the candidate still waits for that call."""
    from app.calls.script import ENDED
    from app.calls.service import Ending

    out = []
    async with sessions() as s:
        for purpose, state in QUEUED_FOR.items():
            rows = await s.execute(
                select(ScreenCall)
                .join(Candidate, Candidate.id == ScreenCall.candidate_id)
                .where(
                    ScreenCall.purpose == purpose,
                    ScreenCall.status.in_(ENDED | {"none_suitable"}),
                    Candidate.state == state,
                    Candidate.erased_at.is_(None),
                )
            )
            for call in rows.scalars():
                # only the latest attempt counts (an older ended attempt is history)
                latest = (
                    await s.execute(
                        select(ScreenCall.id)
                        .where(
                            ScreenCall.candidate_id == call.candidate_id,
                            ScreenCall.purpose == purpose,
                        )
                        .order_by(ScreenCall.attempt.desc())
                        .limit(1)
                    )
                ).scalar_one()
                if latest == call.id:
                    out.append(
                        Ending(
                            call.id,
                            call.candidate_id,
                            call.status,
                            call.end_reason or call.status,
                            purpose=purpose,
                        )
                    )
    return out


async def due_for_retention(
    sessions: SessionMaker, *, months: int, now: datetime | None = None
) -> list[uuid.UUID]:
    cutoff = (now or datetime.now(UTC)) - timedelta(days=round(months * 30.44))
    async with sessions() as s:
        rows = await s.execute(
            select(Candidate.id)
            .join(Job, Job.id == Candidate.job_id)
            .where(
                Job.closed_at.is_not(None), Job.closed_at < cutoff, Candidate.erased_at.is_(None)
            )
        )
        return list(rows.scalars())
