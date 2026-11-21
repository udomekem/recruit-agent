"""Job dispatch. The job id is derived from the candidate and its state version, so the
same step can only be queued once per version (arq ignores a duplicate job id)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from app.domain.jobs import JobState
from app.domain.states import CandidateState


@dataclass(frozen=True)
class AdvanceJob:
    candidate_id: uuid.UUID
    expected_state: CandidateState
    expected_version: int
    defer_seconds: int = 0

    @property
    def job_id(self) -> str:
        return f"advance:{self.candidate_id}:v{self.expected_version}"


@dataclass(frozen=True)
class RubricJob:
    job_id: uuid.UUID
    expected_state: JobState
    expected_version: int

    @property
    def queue_id(self) -> str:
        return f"build_rubric:{self.job_id}:v{self.expected_version}"


@dataclass(frozen=True)
class RescoreJob:
    """Phase 4: score an undecided candidate again against a newer approved rubric."""

    candidate_id: uuid.UUID
    rubric_id: uuid.UUID

    @property
    def queue_id(self) -> str:
        return f"rescore:{self.candidate_id}:{self.rubric_id}"


@dataclass(frozen=True)
class DeliveryJob:
    """Phase 5: deliver one outbox email. The attempt is in the id so a retry after a
    failure is a new job (arq ignores a repeated id)."""

    outbox_id: uuid.UUID
    attempt: int = 0
    defer_seconds: int = 0

    @property
    def queue_id(self) -> str:
        return f"email:{self.outbox_id}:{self.attempt}"


@dataclass(frozen=True)
class InboxPollJob:
    """Phase 5B: poll one mailbox. The window (poll number) is in the id, so one poll per
    mailbox per window is queued however many times the cron fires."""

    mailbox_id: uuid.UUID
    window: int

    @property
    def queue_id(self) -> str:
        return f"inbox_poll:{self.mailbox_id}:{self.window}"


@dataclass(frozen=True)
class InboxMessageJob:
    """Phase 5B: process one recorded inbox message (once; repeats are no-ops)."""

    message_id: uuid.UUID

    @property
    def queue_id(self) -> str:
        return f"inbox:{self.message_id}"


@dataclass(frozen=True)
class ScreenExpiryJob:
    """Phase 6: check one call attempt when its link expires (or again later if the call
    is still going). The check number is in the id so a re-check is a new job."""

    call_id: uuid.UUID
    check: int = 0
    defer_seconds: int = 0

    @property
    def queue_id(self) -> str:
        return f"screen_expiry:{self.call_id}:{self.check}"


QueuedJob = (
    AdvanceJob
    | RubricJob
    | RescoreJob
    | DeliveryJob
    | InboxPollJob
    | InboxMessageJob
    | ScreenExpiryJob
)


class Dispatcher(Protocol):
    async def enqueue(self, job: QueuedJob) -> None: ...


class ArqDispatcher:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    async def enqueue(self, job: QueuedJob) -> None:
        if isinstance(job, RubricJob):
            await self._pool.enqueue_job(
                "build_rubric",
                str(job.job_id),
                job.expected_state.value,
                job.expected_version,
                _job_id=job.queue_id,
            )
            return
        if isinstance(job, RescoreJob):
            await self._pool.enqueue_job("rescore", str(job.candidate_id), _job_id=job.queue_id)
            return
        if isinstance(job, InboxPollJob):
            await self._pool.enqueue_job("poll_inbox", str(job.mailbox_id), _job_id=job.queue_id)
            return
        if isinstance(job, InboxMessageJob):
            await self._pool.enqueue_job(
                "process_inbox_message", str(job.message_id), _job_id=job.queue_id
            )
            return
        if isinstance(job, ScreenExpiryJob):
            await self._pool.enqueue_job(
                "screen_expiry",
                str(job.call_id),
                job.check,
                _job_id=job.queue_id,
                _defer_by=job.defer_seconds or None,
            )
            return
        if isinstance(job, DeliveryJob):
            await self._pool.enqueue_job(
                "deliver_email",
                str(job.outbox_id),
                job.attempt,
                _job_id=job.queue_id,
                _defer_by=job.defer_seconds or None,
            )
            return
        await self._pool.enqueue_job(
            "advance",
            str(job.candidate_id),
            job.expected_state.value,
            job.expected_version,
            _job_id=job.job_id,
            _defer_by=job.defer_seconds or None,
        )


class InlineDispatcher:
    """Collects jobs in memory; tests drain them in-process. Ignores defers."""

    def __init__(self) -> None:
        self.queue: list[QueuedJob] = []
        self.history: list[QueuedJob] = []

    async def enqueue(self, job: QueuedJob) -> None:
        self.queue.append(job)
        self.history.append(job)
