"""Screening calls in the database (phase 6 design sections 2, 5 and 6).

- Links: the token is `<call id hex>.<keyed hash>`, built from the call id with
  SCREEN_LINK_SECRET; only its sha256 is stored, so the database holds no usable link.
- A turn is two short transactions around the model call: the candidate's turn is
  written first (its position is unique, so a repeated request cannot add a second one),
  then Sam's reply. No row lock is held while the model runs.
- An ending moves the candidate (T10, T11 or T25) in the same transaction as the call's
  final status, through `apply_transition`'s `extra` hook.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.calls.brain import MAX_FAILED_TURNS, TurnResult, opening, take_turn
from app.calls.script import (
    ENDED,
    CallState,
    Script,
    build_script,
    end_status_group,
)
from app.config import Settings
from app.db.models import (
    Answer,
    AuditEvent,
    Candidate,
    Job,
    OutboundEmail,
    Rubric,
    ScreenCall,
    ScreeningQuestion,
    ScreenTurn,
)
from app.db.session import SessionMaker
from app.domain.questions import STANDARD_KEYS
from app.domain.states import ActorType, CandidateState
from app.llm.client import LLMClient
from app.rejection.compose import first_name_of

S = CandidateState
PROMPT_ID, PROMPT_VERSION = "screen-caller", "v1"
OPEN = ("invited", "in_progress")
STALE_AFTER = timedelta(minutes=30)  # an in progress call with no turn for this long dropped


class CallRefused(Exception):
    """The link is unknown, expired, finished or busy (the API maps `status`)."""

    def __init__(self, message: str, status: int = 410) -> None:
        super().__init__(message)
        self.status = status


# ---- links -----------------------------------------------------------------------------


def _secret(settings: Settings) -> bytes:
    if settings.screen_link_secret is None:
        if settings.environment == "production":
            raise RuntimeError("SCREEN_LINK_SECRET is not set")
        return b"dev-only-screen-link-secret"
    return settings.screen_link_secret.get_secret_value().encode()


def make_token(call_id: uuid.UUID, settings: Settings) -> str:
    mac = hmac.new(_secret(settings), call_id.bytes, hashlib.sha256).hexdigest()[:40]
    return f"{call_id.hex}.{mac}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def call_url(call_id: uuid.UUID, settings: Settings) -> str:
    return f"{settings.public_base_url.rstrip('/')}/call/{make_token(call_id, settings)}"


def _valid_shape(token: str, settings: Settings) -> bool:
    try:
        hex_id, _mac = token.split(".", 1)
        return hmac.compare_digest(make_token(uuid.UUID(hex=hex_id), settings), token)
    except (ValueError, TypeError):
        return False


# ---- script and state ------------------------------------------------------------------


async def load_script(s: AsyncSession, call: ScreenCall, settings: Settings) -> Script:
    job = await s.get(Job, call.job_id)
    assert job is not None
    qs = list(
        (
            await s.execute(
                select(ScreeningQuestion)
                .where(
                    ScreeningQuestion.job_id == job.id,
                    ScreeningQuestion.key.in_(STANDARD_KEYS),
                )
                .order_by(ScreeningQuestion.position)
            )
        ).scalars()
    )
    answers: dict[str, Any] = {}
    first: str | None = None
    if call.candidate_id is not None:
        cand = await s.get(Candidate, call.candidate_id)
        first = first_name_of(cand.full_name) if cand is not None else None
        rows = await s.execute(
            select(ScreeningQuestion.key, Answer.value)
            .join(Answer, Answer.question_id == ScreeningQuestion.id)
            .where(Answer.candidate_id == call.candidate_id)
        )
        answers = {k: v for k, v in rows.all() if v is not None}
    criteria: list[dict[str, Any]] = []
    if job.approved_rubric_version is not None:
        rubric = (
            await s.execute(
                select(Rubric).where(
                    Rubric.job_id == job.id, Rubric.version == job.approved_rubric_version
                )
            )
        ).scalar_one_or_none()
        criteria = list(rubric.criteria) if rubric is not None else []
    return build_script(
        first_name=first,
        company=settings.company_name,
        job={
            "title": job.title,
            "location": job.location,
            "work_arrangement": job.work_arrangement,
            "description": job.description,
        },
        questions=[
            {"key": q.key, "prompt": q.prompt, "answer_type": q.answer_type, "choices": q.choices}
            for q in qs
        ],
        answers=answers,
        criteria=criteria,
        job_questions=settings.screen_job_questions,
    )


def state_of(call: ScreenCall) -> CallState:
    return CallState(
        step=call.step,
        step_tries=call.step_tries,
        hostile_turns=call.hostile_turns,
        turns=call.turns,
        captures=dict(call.captures or {}),
        flags=list(call.flags or []),
        candidate_questions=list(call.candidate_questions or []),
        consent_given=call.consent_at is not None,
        preferred_time=call.preferred_time,
    )


def _save_state(call: ScreenCall, st: CallState) -> None:
    call.step = st.step
    call.step_tries = st.step_tries
    call.hostile_turns = st.hostile_turns
    call.turns = st.turns
    call.captures = st.captures
    call.flags = st.flags
    call.candidate_questions = st.candidate_questions
    call.preferred_time = st.preferred_time
    if st.consent_given and call.consent_at is None:
        call.consent_at = datetime.now(UTC)


async def turns_of(s: AsyncSession, call_id: uuid.UUID) -> list[ScreenTurn]:
    return list(
        (
            await s.execute(
                select(ScreenTurn)
                .where(ScreenTurn.call_id == call_id)
                .order_by(ScreenTurn.position)
            )
        ).scalars()
    )


def _note(cand_id: uuid.UUID, state: str, reason: str, key: str) -> AuditEvent:
    return AuditEvent(
        candidate_id=cand_id,
        transition_id="CALL",
        from_state=state,
        to_state=state,
        actor_type=ActorType.SYSTEM,
        actor_id="screen-call",
        reason=reason,
        idempotency_key=key,
    )


# ---- creating attempts -----------------------------------------------------------------


@dataclass(frozen=True)
class Attempt:
    call_id: uuid.UUID
    outbox_id: uuid.UUID | None
    expires_at: datetime
    created: bool


async def ensure_attempt(
    sessions: SessionMaker, candidate_id: uuid.UUID, *, settings: Settings, channel: str = "chat"
) -> Attempt | None:
    """An open attempt for a SCREEN_CALL_QUEUED candidate: the existing open one, or a new
    call row plus its invite email in one transaction. None if the candidate moved on."""
    async with sessions() as s, s.begin():
        cand = (
            await s.execute(select(Candidate).where(Candidate.id == candidate_id).with_for_update())
        ).scalar_one_or_none()
        if cand is None or cand.state != S.SCREEN_CALL_QUEUED or cand.job_id is None:
            return None
        if cand.erased_at is not None:
            return None
        open_call = (
            await s.execute(
                select(ScreenCall)
                .where(ScreenCall.candidate_id == cand.id, ScreenCall.status.in_(OPEN))
                .order_by(ScreenCall.attempt.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if open_call is not None:
            ob = (
                await s.execute(
                    select(OutboundEmail.id).where(OutboundEmail.screen_call_id == open_call.id)
                )
            ).scalar_one_or_none()
            return Attempt(open_call.id, ob, open_call.expires_at, False)
        n = (
            await s.execute(
                select(func.count())
                .select_from(ScreenCall)
                .where(ScreenCall.candidate_id == cand.id)
            )
        ).scalar_one()
        call_id = uuid.uuid4()
        expires = datetime.now(UTC) + timedelta(hours=settings.screen_link_hours)
        call = ScreenCall(
            id=call_id,
            candidate_id=cand.id,
            job_id=cand.job_id,
            attempt=n + 1,
            channel=channel,
            status="invited",
            token_hash=token_hash(make_token(call_id, settings)),
            expires_at=expires,
            step="consent",
        )
        s.add(call)
        await s.flush()
        outbox = OutboundEmail(
            candidate_id=cand.id,
            kind="screen_invite",
            screen_call_id=call_id,
            idempotency_key=f"{cand.id}:screen_invite:{n + 1}",
            message_id=f"<screen-invite.{call_id}@{_domain(settings)}>",
            subject=f"A few quick questions about your application ({await _title(s, cand)})",
            status="queued",
            provider=_provider(settings),
            actor_id="screen-call",
        )
        s.add(outbox)
        s.add(
            _note(
                cand.id,
                cand.state,
                f"screen call invite {n + 1} queued (link valid {settings.screen_link_hours} h)",
                f"{call_id}:invited",
            )
        )
        await s.flush()
        return Attempt(call_id, outbox.id, expires, True)


async def _title(s: AsyncSession, cand: Candidate) -> str:
    job = await s.get(Job, cand.job_id) if cand.job_id else None
    return job.title if job else "your application"


def _domain(settings: Settings) -> str:
    from email.utils import parseaddr

    addr = parseaddr(settings.email_from)[1]
    return addr.split("@", 1)[1] if "@" in addr else "recruit-agent.local"


def _provider(settings: Settings) -> str:
    return settings.email_provider


async def create_test_call(
    sessions: SessionMaker, job_id: uuid.UUID, *, settings: Settings, actor_id: str
) -> uuid.UUID:
    """A recruiter's practice call for a job: no candidate, nothing moves (design 5)."""
    async with sessions() as s, s.begin():
        job = await s.get(Job, job_id)
        if job is None:
            from app.workflow.jobs import JobNotFound

            raise JobNotFound(str(job_id))
        if job.approved_rubric_version is None:
            raise CallRefused("approve the job's rubric first", status=409)
        call_id = uuid.uuid4()
        s.add(
            ScreenCall(
                id=call_id,
                candidate_id=None,
                job_id=job_id,
                attempt=1,
                channel="test",
                status="invited",
                token_hash=token_hash(make_token(call_id, settings)),
                expires_at=datetime.now(UTC) + timedelta(hours=24),
                step="consent",
                end_reason=f"test call by {actor_id}",
            )
        )
    return call_id


# ---- running a call --------------------------------------------------------------------


@dataclass
class CallView:
    call_id: uuid.UUID
    status: str
    channel: str
    turns: list[dict[str, Any]]
    ended: bool
    job_title: str
    company: str
    expires_at: datetime


def view(call: ScreenCall, turns: list[ScreenTurn], script: Script | None) -> CallView:
    return CallView(
        call.id,
        call.status,
        call.channel,
        [{"position": t.position, "speaker": t.speaker, "text": t.text} for t in turns],
        call.status in ENDED,
        script.job_title if script else "",
        script.company if script else "",
        call.expires_at,
    )


async def find_call(s: AsyncSession, token: str, settings: Settings) -> ScreenCall:
    if not _valid_shape(token, settings):
        raise CallRefused("this link is not valid", status=404)
    call = (
        await s.execute(select(ScreenCall).where(ScreenCall.token_hash == token_hash(token)))
    ).scalar_one_or_none()
    if call is None or call.erased:
        raise CallRefused("this link is not valid", status=404)
    return call


async def get_view(sessions: SessionMaker, token: str, settings: Settings) -> CallView:
    async with sessions() as s:
        call = await find_call(s, token, settings)
        script = await load_script(s, call, settings)
        return view(call, await turns_of(s, call.id), script)


async def start(
    sessions: SessionMaker, token: str, *, settings: Settings, channel: str | None = None
) -> CallView:
    """Open the call: the first time, Sam's fixed opening is written. Reopening an open call
    (a page reload) returns the turns so far."""
    async with sessions() as s, s.begin():
        call = await find_call(s, token, settings)
        call = (
            await s.execute(select(ScreenCall).where(ScreenCall.id == call.id).with_for_update())
        ).scalar_one()
        script = await load_script(s, call, settings)
        if call.status in ENDED:
            raise CallRefused("this call has finished. Thank you.", status=410)
        if datetime.now(UTC) >= call.expires_at:
            raise CallRefused("this link has expired", status=410)
        if call.status == "invited" and call.purpose == "booking":
            from app.booking.service import lines_for

            lines = await lines_for(s, call, settings)
            call.status, call.started_at, call.turns = "in_progress", datetime.now(UTC), 1
            if channel:
                call.channel = channel
            s.add(
                ScreenTurn(
                    call_id=call.id,
                    position=0,
                    speaker="sam",
                    text=lines.opening(),
                    step="opening",
                    source="fixed",
                )
            )
        elif call.status == "invited":
            st = state_of(call)
            res = opening(script, st)
            call.status = "in_progress"
            call.started_at = datetime.now(UTC)
            if channel:
                call.channel = channel
            call.prompt_id, call.prompt_version = PROMPT_ID, PROMPT_VERSION
            _save_state(call, st)
            s.add(
                ScreenTurn(
                    call_id=call.id,
                    position=0,
                    speaker="sam",
                    text=res.reply,
                    step="opening",
                    source="fixed",
                )
            )
            if call.candidate_id is not None:
                s.add(
                    _note(
                        call.candidate_id,
                        S.SCREEN_CALL_QUEUED,
                        f"screen call {call.attempt} started ({call.channel})",
                        f"{call.id}:started",
                    )
                )
        elif channel and call.channel != channel and channel in ("web", "phone"):
            call.channel = channel
        await s.flush()
        return view(call, await turns_of(s, call.id), script)


@dataclass(frozen=True)
class Ending:
    call_id: uuid.UUID
    candidate_id: uuid.UUID | None
    status: str
    reason: str
    purpose: str = "screen"  # phase 8: "booking"


async def candidate_turn(
    sessions: SessionMaker,
    make_client: Callable[[], LLMClient],
    token: str,
    text: str,
    *,
    after: int,
    settings: Settings,
) -> tuple[CallView, Ending | None]:
    """Add the candidate's turn at position `after` and Sam's reply. A repeat of the same
    request (same position) returns the stored result without a model call."""
    text = (text or "").strip()[:4000]
    async with sessions() as s:
        found = await find_call(s, token, settings)
        purpose, found_id = found.purpose, found.id
    if purpose == "booking":  # phase 8: the booking call has its own script
        from app.booking.service import booking_turn

        result: tuple[CallView, Ending | None] = await booking_turn(
            sessions, make_client, found_id, text, after=after, settings=settings
        )
        return result
    async with sessions() as s, s.begin():
        call = await find_call(s, token, settings)
        call = (
            await s.execute(select(ScreenCall).where(ScreenCall.id == call.id).with_for_update())
        ).scalar_one()
        turns = await turns_of(s, call.id)
        if call.status in ENDED or call.status != "in_progress":
            script = await load_script(s, call, settings)
            if call.status == "invited":
                raise CallRefused("the call has not started", status=409)
            return view(call, turns, script), None
        if after < len(turns):
            script = await load_script(s, call, settings)
            return view(call, turns, script), None  # already handled
        if after > len(turns) or turns[-1].speaker != "sam":
            raise CallRefused("Sam is still answering; try again in a moment", status=409)
        s.add(
            ScreenTurn(
                call_id=call.id, position=after, speaker="candidate", text=text, step=call.step
            )
        )
        try:
            await s.flush()
        except IntegrityError as exc:
            raise CallRefused("that turn was already sent", status=409) from exc
        script = await load_script(s, call, settings)
        st = state_of(call)
        history = [(t.speaker, t.text) for t in turns]
        failed_turns = call.failed_turns
        call_id, cand_id = call.id, call.candidate_id

    res: TurnResult = await take_turn(
        make_client,
        script,
        st,
        history,
        text,
        max_turns=settings.screen_max_turns,
        call_id=str(call_id),
        failed_turns=failed_turns,
    )

    ending: Ending | None = None
    async with sessions() as s, s.begin():
        call = (
            await s.execute(select(ScreenCall).where(ScreenCall.id == call_id).with_for_update())
        ).scalar_one()
        if call.status != "in_progress" or call.erased:
            return view(call, await turns_of(s, call.id), script), None
        try:
            async with s.begin_nested():
                s.add(
                    ScreenTurn(
                        call_id=call.id,
                        position=after + 1,
                        speaker="sam",
                        text=res.reply,
                        step=st.step,
                        source=res.source,
                        checks=res.failed_checks,
                    )
                )
                await s.flush()
        except IntegrityError:
            return view(call, await turns_of(s, call.id), script), None
        _save_state(call, st)
        call.model_calls += res.model_calls
        call.cost_usd = round((call.cost_usd or 0) + res.cost_usd, 8)
        if res.model_calls:
            call.latencies_ms = [*(call.latencies_ms or []), res.latency_ms]
        call.model = res.model or call.model
        call.failed_turns = call.failed_turns + 1 if res.error else 0
        status = res.decision.end_status
        if status is None and call.failed_turns >= MAX_FAILED_TURNS:
            status = "failed"
        if status is not None:
            call.status = status
            call.ended_at = datetime.now(UTC)
            call.end_reason = _reason(status, st)
            ending = Ending(call.id, cand_id, status, call.end_reason)
        await s.flush()
        return view(call, await turns_of(s, call.id), script), ending


def _reason(status: str, st: CallState) -> str:
    confirms = sum(
        1
        for k, v in st.captures.items()
        if isinstance(v, dict) and "value" in v and v.get("value") is not None
    )
    return {
        "completed": f"screen call completed ({st.turns} Sam turns, {confirms}/5 confirms)",
        "declined": "screen call ended early: the candidate did not agree to the recording",
        "handoff": "screen call ended early: the candidate asked to speak with a person",
        "ended_abuse": "screen call ended early: abusive language",
        "failed": "screen call failed: the assistant could not answer",
        "later": "the candidate asked to do the screen call later"
        + (f" ({st.preferred_time})" if st.preferred_time else ""),
        "voicemail": "screen call reached voicemail",
        "dropped": "screen call dropped before the end",
        "expired": "screen call link expired without a call",
    }[status] + (" (time limit)" if any(f.get("kind") == "time_limit" for f in st.flags) else "")


def transition_for(status: str) -> CandidateState:
    group = end_status_group(status)
    return {"done": S.SCREEN_CALL_DONE, "review": S.NEEDS_REVIEW, "no_answer": S.NO_ANSWER}[group]


async def mark_ended_by_client(
    sessions: SessionMaker, token: str, *, settings: Settings
) -> Ending | None:
    """The page says the voice call hung up. An open call with consent but no closing line
    is `dropped`; one that never got consent is `dropped` too (the retry rule decides)."""
    async with sessions() as s, s.begin():
        call = await find_call(s, token, settings)
        call = (
            await s.execute(select(ScreenCall).where(ScreenCall.id == call.id).with_for_update())
        ).scalar_one()
        if call.status != "in_progress":
            return None
        call.status = "dropped"
        call.ended_at = datetime.now(UTC)
        call.end_reason = "screen call dropped before the end"
        return Ending(
            call.id, call.candidate_id, call.status, call.end_reason, purpose=call.purpose
        )


async def expire_if_due(sessions: SessionMaker, call_id: uuid.UUID) -> Ending | None | str:
    """The deferred expiry check. Returns the ending, None (nothing to do) or "later" with
    the call still running (check again)."""
    async with sessions() as s, s.begin():
        call = (
            await s.execute(select(ScreenCall).where(ScreenCall.id == call_id).with_for_update())
        ).scalar_one_or_none()
        if call is None or call.status not in OPEN:
            return None
        now = datetime.now(UTC)
        if call.status == "in_progress":
            last = (
                await s.execute(
                    select(func.max(ScreenTurn.created_at)).where(ScreenTurn.call_id == call.id)
                )
            ).scalar_one()
            if last is not None and now - last < STALE_AFTER:
                return "later"
            call.status = "dropped"
            call.end_reason = "screen call dropped before the end"
        elif now >= call.expires_at:
            call.status = "expired"
            call.end_reason = "screen call link expired without a call"
        else:
            return "later"
        call.ended_at = now
        return Ending(
            call.id, call.candidate_id, call.status, call.end_reason or "", purpose=call.purpose
        )


async def erase_calls(s: AsyncSession, candidate_id: uuid.UUID) -> None:
    """Inside the erasure transaction: end open calls, clear text and captures."""
    from sqlalchemy import update as sql_update

    ids = list(
        (
            await s.execute(select(ScreenCall.id).where(ScreenCall.candidate_id == candidate_id))
        ).scalars()
    )
    if not ids:
        return
    await s.execute(sql_update(ScreenTurn).where(ScreenTurn.call_id.in_(ids)).values(text=""))
    await s.execute(
        sql_update(ScreenCall)
        .where(ScreenCall.id.in_(ids))
        .values(captures={}, candidate_questions=[], preferred_time=None, flags=[], erased=True)
    )
    await s.execute(
        sql_update(ScreenCall)
        .where(ScreenCall.id.in_(ids), ScreenCall.status.in_(OPEN))
        .values(status="dropped", ended_at=datetime.now(UTC), end_reason="candidate erased")
    )
    # Phase 7: the screen report keeps its numbers and versions; quotes and notes go.
    from app.db.models import ScreenReport

    reports = (
        await s.execute(select(ScreenReport).where(ScreenReport.candidate_id == candidate_id))
    ).scalars()
    for r in reports:
        r.questions = [
            {k: v for k, v in q.items() if k not in ("quotes", "reason")} for q in r.questions
        ]
        r.communication = r.summary = ""
        r.red_flags = []
        r.erased = True


async def calls_for(sessions: SessionMaker, candidate_id: uuid.UUID) -> list[dict[str, Any]]:
    """Recruiter view: every attempt with its turns, captures and flags."""
    async with sessions() as s:
        calls = list(
            (
                await s.execute(
                    select(ScreenCall)
                    .where(ScreenCall.candidate_id == candidate_id)
                    .order_by(ScreenCall.attempt)
                )
            ).scalars()
        )
        out = []
        for c in calls:
            turns = await turns_of(s, c.id)
            lat = sorted(c.latencies_ms or [])
            p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else None
            out.append(
                {
                    "id": str(c.id),
                    "attempt": c.attempt,
                    "purpose": c.purpose,
                    "channel": c.channel,
                    "status": c.status,
                    "expires_at": c.expires_at.isoformat(),
                    "started_at": c.started_at.isoformat() if c.started_at else None,
                    "ended_at": c.ended_at.isoformat() if c.ended_at else None,
                    "end_reason": c.end_reason,
                    "consent_at": c.consent_at.isoformat() if c.consent_at else None,
                    "captures": c.captures,
                    "flags": c.flags,
                    "candidate_questions": c.candidate_questions,
                    "preferred_time": c.preferred_time,
                    "turns": [
                        {
                            "position": t.position,
                            "speaker": t.speaker,
                            "text": t.text,
                            "step": t.step,
                            "source": t.source,
                        }
                        for t in turns
                    ],
                    "cost_usd": c.cost_usd,
                    "model_calls": c.model_calls,
                    "latency_p95_ms": p95,
                    "prompt_version": c.prompt_version,
                    "model": c.model,
                    "erased": c.erased,
                    "report": await _report_of(s, c.id),
                }
            )
        return out


async def _report_of(s: AsyncSession, call_id: uuid.UUID) -> dict[str, Any] | None:
    """Phase 7: the screen report for a completed call, if scored."""
    from app.db.models import ScreenReport

    r = (
        await s.execute(select(ScreenReport).where(ScreenReport.call_id == call_id))
    ).scalar_one_or_none()
    if r is None:
        return None
    return {
        "band": r.band,
        "total": r.total,
        "call_score": r.call_score,
        "cv_score": r.cv_score,
        "questions": r.questions,
        "confirms": r.confirms,
        "communication": r.communication,
        "red_flags": r.red_flags,
        "summary": r.summary,
        "flags": r.flags,
        "reasons": r.reasons,
        "injection_suspected": r.injection_suspected,
        "prompt_version": r.prompt_version,
        "model": r.model,
        "cost_usd": r.cost_usd,
        "erased": r.erased,
    }
