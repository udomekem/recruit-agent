"""Tables.

Phase 0: candidates and the append-only candidate audit log.
Phase 1: jobs, job audit log, screening questions, rubric versions, answers, and the
candidate's intake fields (contact details, consent, CV reference, erasure).

States are stored as text and validated in the application (adding a state later does
not need an enum migration). CV files live in object storage, never in the database.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    state: Mapped[str] = mapped_column(String(40), nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    review_return_state: Mapped[str | None] = mapped_column(String(40), nullable=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    # Phase 5B: short code for email subjects and plus addresses (DA-0042)
    code: Mapped[str | None] = mapped_column(String(20), nullable=True, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[str] = mapped_column(String(120), nullable=False)
    work_arrangement: Mapped[str] = mapped_column(String(16), nullable=False)
    salary_min: Mapped[int] = mapped_column(Integer, nullable=False)
    salary_max: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_rubric_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=utcnow
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # phase 10


class JobAuditEvent(Base):
    __tablename__ = "job_audit_events"
    __table_args__ = (
        UniqueConstraint("job_id", "idempotency_key", name="uq_job_audit_idempotency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    transition_id: Mapped[str] = mapped_column(String(8), nullable=False)
    from_state: Mapped[str | None] = mapped_column(String(40), nullable=True)
    to_state: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ScreeningQuestion(Base):
    __tablename__ = "screening_questions"
    __table_args__ = (UniqueConstraint("job_id", "key", name="uq_question_key"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(60), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    answer_type: Mapped[str] = mapped_column(String(16), nullable=False)
    choices: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    standard: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    knockout_rule: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class Rubric(Base):
    """Immutable: every edit is a new row with the next version number."""

    __tablename__ = "rubrics"
    __table_args__ = (UniqueConstraint("job_id", "version", name="uq_rubric_version"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # ai | recruiter
    criteria: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    flags: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    prompt_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(nullable=True)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Candidate(Base):
    __tablename__ = "candidates"
    __table_args__ = (
        # one live application per job per email (erased rows release the email)
        Index(
            "uq_candidate_job_email",
            "job_id",
            "email_normalised",
            unique=True,
            postgresql_where=text("erased_at IS NULL AND email_normalised IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    state: Mapped[str] = mapped_column(String(40), nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    review_return_state: Mapped[str | None] = mapped_column(String(40), nullable=True)
    screen_call_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    display_label: Mapped[str] = mapped_column(String(120), nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id"), nullable=True, index=True
    )
    source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    email_normalised: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consent_notice_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    consent_basis: Mapped[str | None] = mapped_column(String(30), nullable=True)
    cv_object_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    cv_original_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cv_media_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cv_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cv_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # phase 10
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=utcnow
    )


class Answer(Base):
    __tablename__ = "answers"
    __table_args__ = (UniqueConstraint("candidate_id", "question_id", name="uq_answer"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("screening_questions.id"), nullable=False
    )
    value: Mapped[Any] = mapped_column(JSONB, nullable=True)


class CvParse(Base):
    """Phase 2. Holds only the redacted copy and the structured profile; the raw extracted
    text is never stored (it can be rebuilt from the encrypted CV). Erasure deletes rows."""

    __tablename__ = "cv_parses"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # parsed | no_text_layer | failed
    text_layer: Mapped[bool] = mapped_column(Boolean, nullable=False)
    redacted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    redaction_counts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    prompt_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(nullable=True)
    attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Score(Base):
    """Phase 3. One row per candidate per rubric version (rule 11: versions stored).
    Total and band are computed by code; the model only judges each criterion.
    Erasure clears judgements, reasons and answer values; numbers and versions stay."""

    __tablename__ = "scores"
    __table_args__ = (UniqueConstraint("candidate_id", "rubric_id", name="uq_score_rubric"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    rubric_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rubrics.id"), nullable=False)
    rubric_version: Mapped[int] = mapped_column(Integer, nullable=False)
    cv_parse_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cv_parses.id", ondelete="SET NULL"), nullable=True
    )  # the parse is deleted on erasure
    judgements: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    answer_results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    total: Mapped[float] = mapped_column(nullable=False)
    band: Mapped[str] = mapped_column(String(10), nullable=False)  # advance | maybe | reject
    reasons: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    flags: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    injection_suspected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    prompt_id: Mapped[str] = mapped_column(String(60), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(60), nullable=False)
    cost_usd: Mapped[float | None] = mapped_column(nullable=True)
    attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    erased: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Decision(Base):
    """Phase 4. A recruiter shortlist or reject, with the recommendation it was made
    against, for the agreement rate. Written in the same transaction as the move.
    Erasure clears the reason (a recruiter may have typed personal details)."""

    __tablename__ = "decisions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    score_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scores.id"), nullable=True)
    recommended: Mapped[str] = mapped_column(
        String(10), nullable=False
    )  # advance|maybe|reject|none
    decision: Mapped[str] = mapped_column(
        String(10), nullable=False
    )  # shortlist | reject | advance
    override: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    # Phase 7: cv (after the CV score) or screen (after the screening call's report)
    stage: Mapped[str] = mapped_column(String(10), nullable=False, default="cv")
    report_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class AccessEvent(Base):
    """Phase 4. Who read a candidate's contact details, and when (Privacy Act). Holds no
    personal data itself, so erasure keeps it."""

    __tablename__ = "access_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    what: Mapped[str] = mapped_column(String(20), nullable=False)  # contact
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class RejectionDraft(Base):
    """Phase 5. One row per version of a candidate's rejection email draft: version 1 is
    the agent's (or the plain template); each recruiter edit adds a version. Send uses the
    latest. Erasure clears the text and keeps the rest."""

    __tablename__ = "rejection_drafts"
    __table_args__ = (UniqueConstraint("candidate_id", "version", name="uq_draft_version"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # agent|template|recruiter
    score_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scores.id"), nullable=True)
    opening: Mapped[str] = mapped_column(Text, nullable=False)
    closing: Mapped[str] = mapped_column(Text, nullable=False)
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    fallback_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    needs_edit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    prompt_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(nullable=True)
    attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    erased: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class OutboundEmail(Base):
    """Phase 5 outbox: one row per rejection send, written in the same transaction as the
    move to REJECTION_SENT. The address, name and text are put together at delivery time
    from the candidate and the draft, never copied here."""

    __tablename__ = "outbound_emails"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    # Phase 5B: kind rejection (draft_id set) or acknowledgement (no draft)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="rejection")
    draft_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rejection_drafts.id"), nullable=True
    )
    # Phase 6: kind screen_invite points at its call attempt (the link is built at delivery)
    screen_call_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    message_id: Mapped[str] = mapped_column(String(250), nullable=False, unique=True)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False
    )  # queued|sending|sent|failed|cancelled
    provider: Mapped[str] = mapped_column(String(10), nullable=False)  # log|mailpit|resend
    provider_message_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("candidate_id", "idempotency_key", name="uq_audit_idempotency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    transition_id: Mapped[str] = mapped_column(String(8), nullable=False)
    from_state: Mapped[str | None] = mapped_column(String(40), nullable=True)
    to_state: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ---- Phase 5B: connected inbox ----------------------------------------------------------


class Mailbox(Base):
    """A connected inbox. Read only; one label. The refresh token is encrypted at rest and
    cleared on disconnect."""

    __tablename__ = "mailboxes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    provider: Mapped[str] = mapped_column(String(10), nullable=False)  # gmail|mailpit|fake
    address: Mapped[str] = mapped_column(String(320), nullable=False)
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # active|paused|needs_label|needs_reconnect|disconnected
    token_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    scopes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    checkpoint: Mapped[str | None] = mapped_column(String(200), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    connected_by: Mapped[str] = mapped_column(String(120), nullable=False)
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MailboxEvent(Base):
    """Audit for mailboxes: connect, label, pause, resume, disconnect, errors."""

    __tablename__ = "mailbox_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    mailbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mailboxes.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class OAuthState(Base):
    """One time state and PKCE verifier for a connect flow (bound to the recruiter)."""

    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(10), nullable=False)
    code_verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InboxMessage(Base):
    """One email seen under the label. The raw email is never stored: only the redacted
    subject and, through the candidate, the CV attachments."""

    __tablename__ = "inbox_messages"
    __table_args__ = (
        UniqueConstraint("mailbox_id", "provider_message_id", name="uq_inbox_message"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    mailbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mailboxes.id"), nullable=False, index=True
    )
    provider_message_id: Mapped[str] = mapped_column(String(200), nullable=False)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    subject_redacted: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    sender_kind: Mapped[str] = mapped_column(String(10), nullable=False, default="other")
    status: Mapped[str] = mapped_column(
        String(12), nullable=False
    )  # received|not_a_cv|ingested|duplicate|failed
    match_route: Mapped[str | None] = mapped_column(String(20), nullable=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class InboxAttachment(Base):
    __tablename__ = "inbox_attachments"
    __table_args__ = (UniqueConstraint("message_id", "position", name="uq_inbox_attachment"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inbox_messages.id"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome: Mapped[str] = mapped_column(String(12), nullable=False)  # ingested|duplicate|skipped
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidates.id"), nullable=True, index=True
    )


class JobMatch(Base):
    """One job matcher run for a candidate who arrived without a job."""

    __tablename__ = "job_matches"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    fits: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    chosen_job_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    outcome: Mapped[str] = mapped_column(String(12), nullable=False)  # auto_matched|needs_job
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    prompt_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(nullable=True)
    attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ---- Phase 6: screening calls -----------------------------------------------------------


class ScreenCall(Base):
    """One screening call attempt (an invite). The link token is never stored, only its
    hash. Erasure clears captures, questions and the turns' text."""

    __tablename__ = "screen_calls"
    __table_args__ = (
        UniqueConstraint("candidate_id", "purpose", "attempt", name="uq_screen_attempt"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidates.id"), nullable=True, index=True
    )  # null: a recruiter test call
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)  # chat|web|phone|test|sim
    # Phase 8: the same call machinery books the interview
    purpose: Mapped[str] = mapped_column(String(10), nullable=False, default="screen")
    status: Mapped[str] = mapped_column(String(14), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    step: Mapped[str] = mapped_column(String(80), nullable=False, default="opening")
    step_tries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hostile_turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    flags: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    captures: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    candidate_questions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    preferred_time: Mapped[str | None] = mapped_column(String(200), nullable=True)
    vapi_call_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(nullable=False, default=0.0)
    latencies_ms: Mapped[list[float]] = mapped_column(JSONB, nullable=False, default=list)
    prompt_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    erased: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ScreenTurn(Base):
    __tablename__ = "screen_turns"
    __table_args__ = (UniqueConstraint("call_id", "position", name="uq_screen_turn"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    call_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("screen_calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(String(10), nullable=False)  # sam|candidate
    text: Mapped[str] = mapped_column(Text, nullable=False)
    step: Mapped[str] = mapped_column(String(80), nullable=False)
    source: Mapped[str | None] = mapped_column(String(10), nullable=True)  # fixed|model|safe_line
    checks: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ScreenReport(Base):
    """Phase 7: the screen report for one completed call. The model scored the job
    questions; code made the confirms, call score, total and band. Erasure clears the
    quotes, notes and summary and keeps the numbers and versions."""

    __tablename__ = "screen_reports"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id"), nullable=False, index=True
    )
    call_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("screen_calls.id"), nullable=False, unique=True
    )
    score_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scores.id"), nullable=True)
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    confirms: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    communication: Mapped[str] = mapped_column(Text, nullable=False, default="")
    red_flags: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    flags: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    call_score: Mapped[float | None] = mapped_column(nullable=True)
    cv_score: Mapped[float] = mapped_column(nullable=False)
    total: Mapped[float] = mapped_column(nullable=False)
    band: Mapped[str] = mapped_column(String(10), nullable=False)
    reasons: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    injection_suspected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    prompt_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(nullable=True)
    attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    erased: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ---- Phase 8: booking the interview -----------------------------------------------------


class InterviewHours(Base):
    """The interviewer's weekly hours for a job (local calendar). Missing: the defaults
    (weekdays 9 to 12 and 1 to 5, Sydney, 45 minutes)."""

    __tablename__ = "interview_hours"

    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    weekly: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    timezone: Mapped[str] = mapped_column(String(60), nullable=False)
    length_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=45)
    interviewer_email: Mapped[str] = mapped_column(String(320), nullable=False)
    calendar_provider: Mapped[str] = mapped_column(String(10), nullable=False, default="local")
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Booking(Base):
    """One interview per candidate. A live (job, start) is unique: Postgres refuses a
    double booking, whatever two calls race."""

    __tablename__ = "bookings"
    __table_args__ = (
        UniqueConstraint("candidate_id", name="uq_booking_candidate"),
        Index(
            "uq_booking_slot",
            "job_id",
            "starts_at",
            unique=True,
            postgresql_where=text("status <> 'cancelled'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id"), nullable=False)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("screen_calls.id"), nullable=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    candidate_tz: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)  # confirmed|invited|cancelled
    ical_uid: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(10), nullable=False, default="local")
    provider_event_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    outbox_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ---- Phase 9: hardening -----------------------------------------------------------------


class FailedJob(Base):
    """Dead letter: a queued job that failed every try. Holds ids only (no personal data);
    the recruiter retries or dismisses it from the To do page."""

    __tablename__ = "failed_jobs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)  # the arq function name
    args: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    error: Mapped[str] = mapped_column(Text, nullable=False)
    tries: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    first_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    resolved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OnlineEval(Base):
    """A weekly re-grade of live outputs (master plan 7.2). Scores only, no text."""

    __tablename__ = "online_evals"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # rejection|screen_call
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    scores: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # dimension: mean
    lowest: Mapped[float | None] = mapped_column(nullable=True)
    cost_usd: Mapped[float] = mapped_column(nullable=False, default=0.0)
    model: Mapped[str] = mapped_column(String(60), nullable=False)
    ran_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
