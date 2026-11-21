"""Runs system steps. One `advance` call moves a candidate at most one step.

- A job carries the state and version it was queued for. If the candidate has moved on,
  the job is a no-op (duplicates and late retries are harmless).
- A step gets `step_max_attempts` tries, each with a timeout. If all fail, the candidate
  goes to NEEDS_REVIEW with the reason (T19). Nothing stops silently.
- The pipeline never acts on a decision point; only recruiter API calls leave those states.
- Job steps (phase 1): `build_rubric` runs the rubric builder for a DRAFT job. Any failure
  (invalid output after retries, refusal, provider error, no model configured) moves the
  job to NEEDS_REVIEW with the reason (J3).
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from sqlalchemy import select

from app.agents.rubric_builder import build_rubric
from app.config import Settings
from app.db.models import AuditEvent, Candidate, CvParse, JobMatch, Mailbox, RejectionDraft, Score
from app.db.session import SessionMaker
from app.domain.jobs import JobState
from app.domain.states import SYSTEM_STEPS, ActorType, CandidateState
from app.inbox.ingest import ProviderFactory, make_provider, poll, process_message
from app.inbox.match import run_match
from app.intake.parse import run_parse
from app.integrations.email import EmailSender, make_sender
from app.integrations.storage import Storage
from app.llm.client import LLMClient, LLMError
from app.observability.tracing import Tracer
from app.rejection.outbox import deliver
from app.rejection.step import run_draft
from app.scoring.step import run_score
from app.workflow.decisions import request_rescore, rescore_candidate
from app.workflow.dispatch import (
    AdvanceJob,
    DeliveryJob,
    Dispatcher,
    InboxMessageJob,
    InboxPollJob,
    InlineDispatcher,
    RescoreJob,
    RubricJob,
    ScreenExpiryJob,
)
from app.workflow.jobs import JobNotFound, JobSnapshot, get_job, save_rubric, transition_job
from app.workflow.machine import (
    CandidateNotFound,
    Snapshot,
    StaleTransition,
    apply_transition,
    get_candidate,
)
from app.workflow.steps import StepOutcome, StubSteps

log = logging.getLogger(__name__)
S = CandidateState

STUB_PROMPT_VERSION = "stub-v0"
STUB_MODEL = "none"


class Pipeline:
    def __init__(
        self,
        sessions: SessionMaker,
        dispatcher: Dispatcher,
        tracer: Tracer,
        settings: Settings,
        steps: StubSteps | None = None,
        llm: LLMClient | None = None,
        storage: Storage | None = None,
        email: EmailSender | None = None,
        mailboxes: ProviderFactory | None = None,
    ) -> None:
        self.sessions = sessions
        self.dispatcher = dispatcher
        self.tracer = tracer
        self.settings = settings
        self.steps = steps or StubSteps()
        self.llm = llm
        self.storage = storage
        self.email = email or make_sender(settings)
        self.mailboxes = mailboxes or make_provider(settings)

    async def schedule(self, cand: Snapshot) -> None:
        """Queue the next system step if the candidate's state has one."""
        if cand.state not in SYSTEM_STEPS:
            return
        defer = self.settings.no_answer_retry_delay_seconds if cand.state == S.NO_ANSWER else 0
        await self.dispatcher.enqueue(
            AdvanceJob(cand.id, cand.state, cand.state_version, defer_seconds=defer)
        )

    async def schedule_job(self, job: JobSnapshot) -> None:
        if job.state == JobState.DRAFT:
            await self.dispatcher.enqueue(RubricJob(job.id, job.state, job.state_version))

    async def build_rubric(
        self, job_id: uuid.UUID, expected_state: JobState, expected_version: int
    ) -> JobSnapshot | None:
        try:
            job = await get_job(self.sessions, job_id)
        except JobNotFound:
            log.warning("build_rubric: job %s not found", job_id)
            return None
        if job.state != expected_state or job.state_version != expected_version:
            log.info("build_rubric: job %s already moved on, no-op", job_id)
            return None
        if job.state != JobState.DRAFT:
            return None
        with self.tracer.span(
            "step:build_rubric",
            job_id=str(job.id),
            candidate_id="none",
            step="build_rubric",
            prompt_version="rubric-builder-v2",
            model=self.settings.model_judgement,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        ) as span:
            try:
                if self.llm is None:
                    raise LLMError("no language model configured (provider key not set)")
                result = await build_rubric(
                    self.llm,
                    title=job.title,
                    location=job.location,
                    work_arrangement=job.work_arrangement,
                    salary_min=job.salary_min,
                    salary_max=job.salary_max,
                    description=job.description,
                    job_id=str(job.id),
                )
            except LLMError as exc:
                span.update(outcome="needs_review", error=type(exc).__name__)
                try:
                    return await transition_job(
                        self.sessions,
                        job.id,
                        JobState.NEEDS_REVIEW,
                        actor_type=ActorType.SYSTEM,
                        actor_id="worker:build_rubric",
                        reason=f"rubric build failed: {type(exc).__name__}: {str(exc)[:500]}",
                        expected_state=job.state,
                        expected_version=job.state_version,
                        trace_id=self.tracer.current_trace_id(),
                    )
                except StaleTransition:
                    return None
            span.update(
                model=result.model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=result.cost_usd,
                attempts=result.attempts,
                flags=len(result.output.flags),
                criteria=len(result.output.criteria),
                outcome="rubric_ready",
            )
            try:
                moved, _version = await save_rubric(
                    self.sessions,
                    job.id,
                    criteria=[c.model_dump() for c in result.output.criteria],
                    flags=[f.model_dump() for f in result.output.flags],
                    source="ai",
                    actor_type=ActorType.SYSTEM,
                    actor_id="worker:build_rubric",
                    to=JobState.RUBRIC_READY,
                    reason="rubric drafted by the rubric builder",
                    expected_state=job.state,
                    expected_version=job.state_version,
                    llm={
                        "prompt_id": result.prompt_id,
                        "prompt_version": result.prompt_version,
                        "model": result.model,
                        "cost_usd": result.cost_usd,
                    },
                    trace_id=self.tracer.current_trace_id(),
                )
            except StaleTransition:
                span.update(outcome="stale")
                return None
        return moved

    async def advance(
        self, candidate_id: uuid.UUID, expected_state: CandidateState, expected_version: int
    ) -> Snapshot | None:
        try:
            cand = await get_candidate(self.sessions, candidate_id)
        except CandidateNotFound:
            log.warning("advance: candidate %s not found", candidate_id)
            return None
        if cand.state != expected_state or cand.state_version != expected_version:
            log.info("advance: %s already moved on, job is a no-op", candidate_id)
            return None
        step = SYSTEM_STEPS.get(cand.state)
        if step is None:
            return None  # decision point or terminal: wait for a recruiter
        if step == "parse" and self.storage is not None:
            parsed = await self._parse_real(cand)
            if parsed != "stub":
                return parsed  # type: ignore[return-value]
        if step == "score":
            matched = await self._match_real(cand)
            if matched != "continue":
                return matched  # type: ignore[return-value]
            scored = await self._score_real(cand)
            if scored != "stub":
                return scored  # type: ignore[return-value]
        if step == "draft_rejection":
            drafted = await self._draft_real(cand)
            if drafted != "stub":
                return drafted  # type: ignore[return-value]
        if step == "screen_call":
            invited = await self._screen_call_real(cand)
            if invited != "stub":
                return None  # waits for the candidate; the call's end moves it
        if step == "score_transcript":
            reported = await self._report_real(cand)
            if reported != "stub":
                return reported  # type: ignore[return-value]
        if step == "booking_call" and await self._has_job(cand):
            await self._booking_call_real(cand)
            return None  # waits for the candidate; the booking call's end moves it
        if step == "book_slot" and await self._has_job(cand):
            return await self._book_slot_real(cand)

        with self.tracer.span(
            f"step:{step}",
            candidate_id=str(cand.id),
            from_state=cand.state.value,
            step=step,
            prompt_version=STUB_PROMPT_VERSION,
            model=STUB_MODEL,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        ) as span:
            outcome, attempts, error = await self._run_with_retries(step, cand)
            span.update(attempts=attempts)
            if outcome is None:
                to_state, reason = (
                    S.NEEDS_REVIEW,
                    f"step {step} failed after {attempts} attempts: {error}",
                )
            else:
                to_state, reason = outcome.to_state, outcome.reason
            span.update(outcome=to_state.value)
            try:
                moved = await apply_transition(
                    self.sessions,
                    candidate_id=cand.id,
                    to_state=to_state,
                    actor_type=ActorType.SYSTEM,
                    actor_id=f"worker:{step}",
                    reason=reason,
                    expected_state=cand.state,
                    expected_version=cand.state_version,
                    trace_id=self.tracer.current_trace_id(),
                )
            except StaleTransition:
                log.info("advance: %s moved during step %s, result discarded", cand.id, step)
                span.update(outcome="stale")
                return None
            with self.tracer.span(
                "transition",
                kind="event",
                candidate_id=str(cand.id),
                from_state=cand.state.value,
                to_state=moved.state.value,
                actor="system",
            ):
                pass
        await self.schedule(moved)
        return moved

    async def _parse_real(self, cand: Snapshot) -> Snapshot | None | str:
        """Phase 2 parse. Returns "stub" to fall back to the stub (test candidates)."""
        assert self.storage is not None
        with self.tracer.span(
            "step:parse",
            candidate_id=str(cand.id),
            step="parse",
            from_state=cand.state.value,
            prompt_version="cv-parser-v2",
            model=self.settings.model_extraction,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        ) as span:
            decision = await run_parse(
                self.sessions,
                self.storage,
                self.llm,
                cand.id,
                production=self.settings.environment == "production",
            )
            if decision.use_stub:
                span.update(outcome="stub")
                return "stub"
            span.update(**decision.trace)
            row = decision.row

            def add_row(s: object, c: object) -> None:
                if row is not None:
                    s.add(CvParse(candidate_id=cand.id, **row))  # type: ignore[attr-defined]

            try:
                moved = await apply_transition(
                    self.sessions,
                    candidate_id=cand.id,
                    to_state=decision.to_state,
                    actor_type=ActorType.SYSTEM,
                    actor_id="worker:parse",
                    reason=decision.reason,
                    expected_state=cand.state,
                    expected_version=cand.state_version,
                    trace_id=self.tracer.current_trace_id(),
                    extra=add_row,
                )
            except StaleTransition:
                span.update(outcome="stale")
                return None
        await self.schedule(moved)
        return moved

    async def _match_real(self, cand: Snapshot) -> Snapshot | None | str:
        """Phase 5B: an inbox candidate with no job gets one before scoring, or goes to
        review "needs a job". Returns "continue" when scoring should run now."""
        async with self.sessions() as s:
            c = await s.get(Candidate, cand.id)
            if c is None or c.job_id is not None or c.source != "inbox":
                return "continue"
        with self.tracer.span(
            "step:match",
            candidate_id=str(cand.id),
            step="match",
            from_state=cand.state.value,
            prompt_version="job-matcher-v2",
            model=self.settings.model_extraction,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        ) as span:
            d = await run_match(self.sessions, self.llm, cand.id, settings=self.settings)
            span.update(outcome="matched" if d.job_id else "needs_job")
        if d.job_id is not None:
            async with self.sessions() as s, s.begin():
                c = (
                    await s.execute(
                        select(Candidate).where(Candidate.id == cand.id).with_for_update()
                    )
                ).scalar_one()
                if c.state != S.PARSED or c.state_version != cand.state_version or c.job_id:
                    return None  # moved meanwhile
                c.job_id = d.job_id
                s.add(JobMatch(candidate_id=c.id, **d.row))
                s.add(
                    AuditEvent(
                        candidate_id=c.id,
                        transition_id="MATCH",
                        from_state=S.PARSED,
                        to_state=S.PARSED,
                        actor_type=ActorType.SYSTEM,
                        actor_id="worker:match",
                        reason=d.reason,
                        idempotency_key=f"{c.id}:match:v{c.state_version}",
                        trace_id=self.tracer.current_trace_id(),
                    )
                )
            return "continue"
        row = d.row

        def add_row(s: object, c: object) -> None:
            s.add(JobMatch(candidate_id=cand.id, **row))  # type: ignore[attr-defined]

        try:
            moved = await apply_transition(
                self.sessions,
                candidate_id=cand.id,
                to_state=S.NEEDS_REVIEW,
                actor_type=ActorType.SYSTEM,
                actor_id="worker:match",
                reason=d.reason,
                expected_state=cand.state,
                expected_version=cand.state_version,
                trace_id=self.tracer.current_trace_id(),
                extra=add_row,
            )
        except StaleTransition:
            return None
        await self.schedule(moved)
        return moved

    # ---- connected inbox (phase 5B) ----------------------------------------------------

    async def poll_all_inboxes(self, window: int) -> int:
        async with self.sessions() as s:
            ids = list(
                (
                    await s.execute(
                        select(Mailbox.id).where(
                            Mailbox.status == "active", Mailbox.label.is_not(None)
                        )
                    )
                ).scalars()
            )
        for mid in ids:
            await self.dispatcher.enqueue(InboxPollJob(mid, window))
        return len(ids)

    async def poll_inbox(self, mailbox_id: uuid.UUID) -> str:
        async def enqueue(message_id: uuid.UUID) -> None:
            await self.dispatcher.enqueue(InboxMessageJob(message_id))

        with self.tracer.span(
            "step:poll_inbox", candidate_id="none", mailbox_id=str(mailbox_id)
        ) as span:
            r = await poll(
                self.sessions, self.mailboxes, enqueue, mailbox_id, settings=self.settings
            )
            span.update(outcome=r.status, new=r.new, requeued=r.requeued)
        return r.status

    async def process_inbox_message(self, message_id: uuid.UUID) -> str:
        if self.storage is None:
            raise RuntimeError("no storage configured")
        with self.tracer.span(
            "step:inbox_message", candidate_id="none", message_id=str(message_id)
        ) as span:
            status = await process_message(
                self.sessions,
                self.storage,
                self.mailboxes,
                message_id,
                settings=self.settings,
                schedule=self.schedule,
                queue_email=self.queue_delivery,
            )
            span.update(outcome=status)
        return status

    async def _score_real(self, cand: Snapshot) -> Snapshot | None | str:
        """Phase 3 score. Returns "stub" to fall back to the stub (test candidates)."""
        with self.tracer.span(
            "step:score",
            candidate_id=str(cand.id),
            step="score",
            from_state=cand.state.value,
            prompt_version="cv-scorer-v2",
            model=self.settings.model_judgement,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        ) as span:
            decision = await run_score(
                self.sessions,
                self.llm,
                cand.id,
                production=self.settings.environment == "production",
            )
            if decision.use_stub:
                span.update(outcome="stub")
                return "stub"
            span.update(**decision.trace)
            row = decision.row

            def add_row(s: object, c: object) -> None:
                if row is not None:
                    s.add(Score(candidate_id=cand.id, **row))  # type: ignore[attr-defined]

            try:
                moved = await apply_transition(
                    self.sessions,
                    candidate_id=cand.id,
                    to_state=decision.to_state,
                    actor_type=ActorType.SYSTEM,
                    actor_id="worker:score",
                    reason=decision.reason,
                    expected_state=cand.state,
                    expected_version=cand.state_version,
                    trace_id=self.tracer.current_trace_id(),
                    extra=add_row,
                )
            except StaleTransition:
                span.update(outcome="stale")
                return None
        await self.schedule(moved)
        return moved

    async def _draft_real(self, cand: Snapshot) -> Snapshot | None | str:
        """Phase 5 draft. Returns "stub" to fall back to the stub (test candidates)."""
        with self.tracer.span(
            "step:draft_rejection",
            candidate_id=str(cand.id),
            step="draft_rejection",
            from_state=cand.state.value,
            prompt_version="rejection-writer-v2",
            model=self.settings.model_extraction,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        ) as span:
            decision = await run_draft(
                self.sessions,
                self.llm,
                cand.id,
                company=self.settings.company_name,
                production=self.settings.environment == "production",
            )
            if decision.use_stub:
                span.update(outcome="stub")
                return "stub"
            span.update(**decision.trace)
            row = decision.row

            def add_row(s: object, c: object) -> None:
                if row is not None:
                    s.add(RejectionDraft(candidate_id=cand.id, **row))  # type: ignore[attr-defined]

            try:
                moved = await apply_transition(
                    self.sessions,
                    candidate_id=cand.id,
                    to_state=decision.to_state,
                    actor_type=ActorType.SYSTEM,
                    actor_id="worker:draft_rejection",
                    reason=decision.reason,
                    expected_state=cand.state,
                    expected_version=cand.state_version,
                    trace_id=self.tracer.current_trace_id(),
                    extra=add_row,
                )
            except StaleTransition:
                span.update(outcome="stale")
                return None
        await self.schedule(moved)
        return moved

    async def _booking_call_real(self, cand: Snapshot) -> None:
        """Phase 8: entering BOOKING_CALL_QUEUED opens a booking call and sends its invite."""
        from datetime import UTC, datetime

        from app.booking.service import ensure_booking_attempt

        with self.tracer.span("step:booking_call", candidate_id=str(cand.id)) as span:
            att = await ensure_booking_attempt(self.sessions, cand.id, settings=self.settings)
            if att is None:
                span.update(outcome="moved")
                return
            if att.outbox_id is not None:
                await self.queue_delivery(att.outbox_id)
            wait = max(0, int((att.expires_at - datetime.now(UTC)).total_seconds()) + 5)
            await self.dispatcher.enqueue(ScreenExpiryJob(att.call_id, 0, defer_seconds=wait))
            span.update(outcome="invited" if att.created else "already_open")

    async def _book_slot_real(self, cand: Snapshot) -> Snapshot | None:
        """Phase 8: BOOKING_CALL_DONE to INTERVIEW_BOOKED (T18) once the invite is queued."""
        from app.booking.service import book_slot

        r = await book_slot(self.sessions, cand.id, settings=self.settings)
        if r is None:
            to, reason, outbox_id = S.NEEDS_REVIEW, "no booking found for this candidate", None
        else:
            outbox_id, reason = r
            to = S.INTERVIEW_BOOKED
        try:
            moved = await apply_transition(
                self.sessions,
                candidate_id=cand.id,
                to_state=to,
                actor_type=ActorType.SYSTEM,
                actor_id="worker:book_slot",
                reason=reason,
                expected_state=cand.state,
                expected_version=cand.state_version,
                trace_id=self.tracer.current_trace_id(),
            )
        except StaleTransition:
            return None
        if outbox_id is not None:
            await self.queue_delivery(outbox_id)
        await self.schedule(moved)
        return moved

    async def _has_job(self, cand: Snapshot) -> bool:
        async with self.sessions() as s:
            c = await s.get(Candidate, cand.id)
            return c is not None and c.job_id is not None

    async def _report_real(self, cand: Snapshot) -> Snapshot | None | str:
        """Phase 7: the screen report. Returns "stub" for test candidates and stub calls."""
        from app.calls.report_step import run_transcript_score
        from app.db.models import ScreenReport

        with self.tracer.span(
            "step:score_transcript",
            candidate_id=str(cand.id),
            step="score_transcript",
            from_state=cand.state.value,
            prompt_version="transcript-scorer-v1",
            model=self.settings.model_judgement,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        ) as span:
            d = await run_transcript_score(self.sessions, self.llm, cand.id, settings=self.settings)
            if d.use_stub:
                span.update(outcome="stub")
                return "stub"
            span.update(**d.trace)
            row = d.row

            def add_row(s: object, c: object) -> None:
                if row is not None:
                    s.add(ScreenReport(candidate_id=cand.id, **row))  # type: ignore[attr-defined]

            try:
                moved = await apply_transition(
                    self.sessions,
                    candidate_id=cand.id,
                    to_state=d.to_state,
                    actor_type=ActorType.SYSTEM,
                    actor_id="worker:score_transcript",
                    reason=d.reason,
                    expected_state=cand.state,
                    expected_version=cand.state_version,
                    trace_id=self.tracer.current_trace_id(),
                    extra=add_row,
                )
            except StaleTransition:
                span.update(outcome="stale")
                return None
        await self.schedule(moved)
        return moved

    # ---- screening calls (phase 6) -------------------------------------------------------

    async def _screen_call_real(self, cand: Snapshot) -> str:
        """Entering SCREEN_CALL_QUEUED: make sure an attempt is open, send its invite and
        queue the expiry check. Test candidates (no job) keep the stub call."""
        from datetime import UTC, datetime

        from app.calls.service import ensure_attempt

        async with self.sessions() as s:
            c = await s.get(Candidate, cand.id)
            if c is None or c.job_id is None:
                return "stub"
        with self.tracer.span(
            "step:screen_call", candidate_id=str(cand.id), step="screen_call"
        ) as span:
            att = await ensure_attempt(self.sessions, cand.id, settings=self.settings)
            if att is None:
                span.update(outcome="moved")
                return "moved"
            if att.outbox_id is not None:
                await self.queue_delivery(att.outbox_id)
            wait = max(0, int((att.expires_at - datetime.now(UTC)).total_seconds()) + 5)
            await self.dispatcher.enqueue(ScreenExpiryJob(att.call_id, 0, defer_seconds=wait))
            if att.created:
                await self._maybe_phone(att.call_id)
            span.update(outcome="invited" if att.created else "already_open")
        return "invited"

    async def _maybe_phone(self, call_id: uuid.UUID) -> None:
        """Phase 6 phone channel: off unless switched on and keyed, and only inside calling
        hours. The invite email is sent either way, so a missed call can be done online."""
        from datetime import UTC, datetime

        from app.calls.service import make_token
        from app.calls.vapi import PhoneRefused, phone_ready, start_phone_call
        from app.db.models import ScreenCall

        if not phone_ready(self.settings):
            return
        async with self.sessions() as s:
            call = await s.get(ScreenCall, call_id)
            cand = await s.get(Candidate, call.candidate_id) if call and call.candidate_id else None
            number = cand.phone if cand else None
            if cand is not None and cand.demo:
                return  # phase 10: a demo is never phoned (web or typed calls only)
        try:
            vapi_id = await start_phone_call(
                self.settings,
                token=make_token(call_id, self.settings),
                number=number,
                now=datetime.now(UTC),
                idempotency_key=f"{call_id}:phone",
            )
        except PhoneRefused as exc:
            log.info("screen call %s: no phone call (%s)", call_id, exc)
            return
        async with self.sessions() as s, s.begin():
            row = await s.get(ScreenCall, call_id)
            if row is not None and row.vapi_call_id is None:
                row.vapi_call_id = vapi_id[:100]
                row.channel = "phone"

    async def end_call(self, ending: object) -> Snapshot | None:
        """Move the candidate for a call that ended (T10, T11 or T25), then schedule the
        next step. Test calls (no candidate) move nothing."""
        from app.calls.service import Ending, transition_for

        assert isinstance(ending, Ending)
        if ending.candidate_id is None:
            return None
        if ending.purpose == "booking":
            # Phase 8: a booking (T17) or, for anything else, the recruiter arranges it (T26)
            to = S.BOOKING_CALL_DONE if ending.status == "completed" else S.NEEDS_REVIEW
            from_state = S.BOOKING_CALL_QUEUED
        else:
            to, from_state = transition_for(ending.status), S.SCREEN_CALL_QUEUED
        try:
            moved = await apply_transition(
                self.sessions,
                candidate_id=ending.candidate_id,
                to_state=to,
                actor_type=ActorType.SYSTEM,
                actor_id=f"{ending.purpose}-call",
                reason=ending.reason,
                expected_state=from_state,
                trace_id=self.tracer.current_trace_id(),
            )
        except (StaleTransition, CandidateNotFound):
            return None
        await self.schedule(moved)
        return moved

    async def screen_expiry(self, call_id: uuid.UUID, check: int = 0) -> str:
        from app.calls.service import Ending, expire_if_due

        r = await expire_if_due(self.sessions, call_id)
        if r == "later":
            await self.dispatcher.enqueue(
                ScreenExpiryJob(call_id, check + 1, defer_seconds=30 * 60)
            )
            return "later"
        if isinstance(r, Ending):
            await self.end_call(r)
            return r.status
        return "no-op"

    # ---- operations (phase 9) ------------------------------------------------------------

    async def sweep_calls(self) -> int:
        """Finish calls that ended without moving their candidate (crash recovery)."""
        from app.ops.ops import ended_calls_not_moved

        moved = 0
        for ending in await ended_calls_not_moved(self.sessions):
            if await self.end_call(ending) is not None:
                moved += 1
        return moved

    async def retention(self) -> int:
        """Erase applications past the retention period (the collection notice promise)."""
        from app.ops.ops import due_for_retention
        from app.workflow.machine import ErasureIncomplete, erase_personal_data

        if self.storage is None:
            return 0
        from app.demo.service import expired_demo_candidates

        n = 0
        due = await due_for_retention(self.sessions, months=self.settings.retention_months)
        # Phase 10: demo candidates go after DEMO_RETENTION_HOURS
        due += await expired_demo_candidates(
            self.sessions, hours=self.settings.demo_retention_hours
        )
        for cid in due:
            try:
                await erase_personal_data(self.sessions, self.storage, cid, actor_id="retention")
                n += 1
            except ErasureIncomplete:
                log.warning("retention: candidate %s not erased (storage)", cid)
        return n

    async def retry_failed(self, failure_id: uuid.UUID, *, actor_id: str) -> bool:
        """Queue a dead letter job again (a fresh job id, so arq runs it)."""
        from app.ops.ops import resolve_failure

        row = await resolve_failure(self.sessions, failure_id, action="retry", actor_id=actor_id)
        if row is None:
            return False
        a = [str(x) for x in row.args]
        if row.kind == "advance":
            cand = await get_candidate(self.sessions, uuid.UUID(a[0]))
            await self.schedule(cand)
        elif row.kind == "deliver_email":
            await self.queue_delivery(uuid.UUID(a[0]), int(a[1]) + 100 if len(a) > 1 else 100)
        elif row.kind == "screen_expiry":
            await self.dispatcher.enqueue(ScreenExpiryJob(uuid.UUID(a[0]), 100))
        elif row.kind == "process_inbox_message":
            await self.dispatcher.enqueue(InboxMessageJob(uuid.UUID(a[0])))
        elif row.kind == "rescore":
            await self.rescore(uuid.UUID(a[0]))
        else:
            return False
        return True

    async def queue_delivery(self, outbox_id: uuid.UUID, attempt: int = 0, defer: int = 0) -> None:
        await self.dispatcher.enqueue(DeliveryJob(outbox_id, attempt, defer_seconds=defer))

    async def deliver_email(self, outbox_id: uuid.UUID, attempt: int = 0) -> str:
        """Deliver one outbox email; on a retryable failure queue the next attempt."""
        with self.tracer.span(
            "step:deliver_email", candidate_id="none", outbox_id=str(outbox_id)
        ) as span:
            result = await deliver(self.sessions, self.email, outbox_id, settings=self.settings)
            span.update(outcome=result.status, attempts=result.attempts, provider=self.email.name)
        if result.status == "retry":
            await self.queue_delivery(outbox_id, result.attempts, result.retry_in)
        return result.status

    async def _run_with_retries(
        self, step: str, cand: Snapshot
    ) -> tuple[StepOutcome | None, int, str | None]:
        if step == "screen_call_retry_rule":
            return self._no_answer_rule(cand), 1, None
        error: str | None = None
        for attempt in range(1, self.settings.step_max_attempts + 1):
            try:
                outcome = await asyncio.wait_for(
                    self.steps.run(step, cand), timeout=self.settings.step_timeout_seconds
                )
                return outcome, attempt, None
            except Exception as exc:  # any step failure is retried, then reviewed
                error = f"{type(exc).__name__}: {exc}"
                log.warning("step %s attempt %d failed: %s", step, attempt, error)
                if attempt < self.settings.step_max_attempts:
                    await asyncio.sleep(self.settings.step_retry_backoff_seconds * attempt)
        return None, self.settings.step_max_attempts, error

    def _no_answer_rule(self, cand: Snapshot) -> StepOutcome:
        if cand.screen_call_attempts < self.settings.screen_call_max_attempts:
            return StepOutcome(
                S.SCREEN_CALL_QUEUED,
                f"retrying screen call ({cand.screen_call_attempts} unanswered so far)",
            )
        return StepOutcome(S.NEEDS_REVIEW, f"no answer after {cand.screen_call_attempts} attempts")

    async def request_rescore(self, job_id: uuid.UUID, *, actor_id: str) -> int:
        """Queue a rescore for each undecided candidate scored on an older rubric."""
        ids, rubric_id = await request_rescore(self.sessions, job_id, actor_id=actor_id)
        if rubric_id is not None:
            for cid in ids:
                await self.dispatcher.enqueue(RescoreJob(cid, rubric_id))
        return len(ids)

    async def rescore(self, candidate_id: uuid.UUID) -> str:
        with self.tracer.span("step:rescore", candidate_id=str(candidate_id)) as span:
            result = await rescore_candidate(
                self.sessions,
                self.llm,
                candidate_id,
                production=self.settings.environment == "production",
            )
            span.update(outcome=result)
        return result

    async def drain(self) -> int:
        """Run queued jobs in-process until the queue is empty (InlineDispatcher only)."""
        if not isinstance(self.dispatcher, InlineDispatcher):
            raise TypeError("drain() needs an InlineDispatcher")
        ran = 0
        while self.dispatcher.queue:
            job = self.dispatcher.queue.pop(0)
            if isinstance(job, RubricJob):
                await self.build_rubric(job.job_id, job.expected_state, job.expected_version)
            elif isinstance(job, RescoreJob):
                await self.rescore(job.candidate_id)
            elif isinstance(job, DeliveryJob):
                await self.deliver_email(job.outbox_id, job.attempt)
            elif isinstance(job, InboxPollJob):
                await self.poll_inbox(job.mailbox_id)
            elif isinstance(job, InboxMessageJob):
                await self.process_inbox_message(job.message_id)
            elif isinstance(job, ScreenExpiryJob):
                if job.defer_seconds > 0:
                    ran += 1
                    continue  # a deferred check: tests call screen_expiry directly
                await self.screen_expiry(job.call_id, job.check)
            else:
                await self.advance(job.candidate_id, job.expected_state, job.expected_version)
            ran += 1
        return ran
