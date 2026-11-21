"""Typed configuration, loaded from environment variables (and `product/.env` locally).

Every field here must also appear in `.env.example`; a test enforces that.
Defaults are safe: no real email, call, or calendar action is possible unless a flag
is switched on explicitly.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "test", "ci", "production"] = "development"

    # Storage and queue
    database_url: str = "postgresql+psycopg://recruit:recruit@localhost:5432/recruit"
    redis_url: str = "redis://localhost:6379/0"

    # Recruiter identity (phase 0: one token; real accounts arrive in phase 4)
    recruiter_token: SecretStr | None = None
    recruiter_id: str = "recruiter-dev"

    # LLM (provider, model ids and tiers per shared/project-config.md).
    # Since 2026-11-07: kie.ai with DeepSeek V4.1 Flash for both tiers. Anthropic remains
    # selectable with LLM_PROVIDER=anthropic and the Claude model ids.
    llm_provider: Literal["kie", "anthropic"] = "kie"
    kie_api_key: SecretStr | None = None
    kie_responses_url: str = "https://api.kie.ai/openai/v1/responses"
    anthropic_api_key: SecretStr | None = None
    model_extraction: str = "deepseek-v4-1-flash"
    model_judgement: str = "deepseek-v4-1-flash"
    effort_extraction: Effort = "low"
    effort_judgement: Effort = "high"
    llm_timeout_seconds: float = 60.0
    llm_max_tokens: int = 16000
    llm_max_invalid_retries: int = Field(default=2, ge=0)
    llm_max_provider_retries: int = Field(default=3, ge=0)
    llm_max_calls_per_process: int = Field(default=50, ge=1)

    # Tracing (tracing is off when either key is missing)
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"

    # Workflow
    step_max_attempts: int = Field(default=3, ge=1)
    step_timeout_seconds: float = 30.0
    step_retry_backoff_seconds: float = 1.0
    screen_call_max_attempts: int = Field(default=3, ge=1)
    no_answer_retry_delay_seconds: int = 3600

    # Side effect switches: all off by default
    email_sending_enabled: bool = False
    phone_calls_enabled: bool = False
    calendar_booking_enabled: bool = False

    # Rejection emails (phase 5). `log` sends nothing; `mailpit` is the local test inbox;
    # `resend` sends for real only when email_sending_enabled is true and a key is set.
    email_provider: Literal["log", "mailpit", "resend"] = "log"
    email_from: str = "Northwind Talent Recruitment <careers@northwind.example>"
    email_reply_to: str = "careers@northwind.example"
    email_timeout_seconds: float = 10.0
    email_delivery_max_attempts: int = Field(default=5, ge=1)
    email_retry_base_seconds: int = Field(default=60, ge=0)
    mailpit_smtp_host: str = "localhost"
    mailpit_smtp_port: int = 1025
    mailpit_api_url: str = "http://localhost:8025"
    resend_api_key: SecretStr | None = None
    resend_url: str = "https://api.resend.com/emails"

    # Connected inbox (phase 5B). Read only, one label. The refresh token is encrypted
    # with inbox_token_key (a Fernet key; `make local-env` writes one).
    inbox_poll_seconds: int = Field(default=120, ge=30)
    inbox_max_per_poll: int = Field(default=50, ge=1)
    inbox_max_per_day: int = Field(default=500, ge=1)
    inbox_duplicate_days: int = Field(default=90, ge=1)
    inbox_token_key: SecretStr | None = None
    match_threshold: float = Field(default=0.8, ge=0, le=1)
    match_gap: float = Field(default=0.3, ge=0, le=1)
    google_client_id: str = ""
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str = "http://localhost:3000/inbox/callback"

    # Screening calls (phase 6). Typed chat calls need nothing external; voice needs Vapi
    # keys, a stored assistant (`make vapi-setup`) and a public URL (`make tunnel`); phone
    # also needs phone_calls_enabled and a Vapi phone number id. The link secret signs
    # call links (`make local-env` writes one).
    public_base_url: str = "http://localhost:8000"
    screen_link_secret: SecretStr | None = None
    screen_link_hours: int = Field(default=72, ge=1)
    screen_max_turns: int = Field(default=40, ge=6)
    screen_job_questions: int = Field(default=2, ge=0, le=4)
    calling_timezone: str = "Australia/Sydney"
    calling_hours_start: int = Field(default=9, ge=0, le=23)
    calling_hours_end: int = Field(default=18, ge=1, le=24)
    vapi_api_url: str = "https://api.vapi.ai"
    vapi_private_key: SecretStr | None = None
    vapi_public_key: str = ""
    vapi_server_secret: SecretStr | None = None
    vapi_assistant_id: str = ""
    vapi_phone_number_id: str = ""
    vapi_server_url: str = ""

    # Hardening (phase 9). Rate limits on the public routes (fixed windows in Redis);
    # 0 turns a limit off. Online evals spend money, so the weekly re-grade is off unless
    # switched on. Retention: erase applications this many months after the job closed.
    rate_limit_enabled: bool = True
    rate_apply_per_hour: int = Field(default=10, ge=0)
    rate_turns_per_hour: int = Field(default=120, ge=0)
    rate_burst_per_second: int = Field(default=5, ge=0)
    online_evals_enabled: bool = False
    regrade_emails: int = Field(default=20, ge=0)
    regrade_transcripts: int = Field(default=10, ge=0)
    retention_months: int = Field(default=12, ge=1)

    # Public demo mode (phase 10). Off by default. Visitors try the whole pipeline on a
    # synthetic sample CV against demo jobs (`make demo-tenant`); a daily model spend cap
    # pauses new demos; demo data is erased after demo_retention_hours.
    demo_mode: bool = False
    demo_daily_usd: float = Field(default=2.0, ge=0)
    demo_retention_hours: int = Field(default=24, ge=1)

    # Intake (phase 1)
    company_name: str = "Northwind Talent (demo)"
    cv_max_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)
    storage_backend: Literal["s3", "memory"] = "s3"
    s3_endpoint_url: str = "http://localhost:9000"  # MinIO locally; empty for AWS S3
    s3_bucket: str = "recruit-cvs"
    s3_region: str = "ap-southeast-2"
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None

    @field_validator(
        "recruiter_token",
        "kie_api_key",
        "anthropic_api_key",
        "langfuse_public_key",
        "langfuse_secret_key",
        "s3_access_key",
        "s3_secret_key",
        "resend_api_key",
        "inbox_token_key",
        "google_client_secret",
        "screen_link_secret",
        "vapi_private_key",
        "vapi_server_secret",
        mode="before",
    )
    @classmethod
    def _blank_secret_is_unset(cls, value: object) -> object:
        # `cp .env.example .env` leaves `KEY=` lines; a blank secret means "not set".
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @property
    def tracing_configured(self) -> bool:
        return self.langfuse_public_key is not None and self.langfuse_secret_key is not None


# USD per million tokens (input, output).
# kie.ai DeepSeek V4.1 Flash: 24 credits in, 95 credits out per 1M tokens, about $0.12 and
# $0.475 (https://kie.ai/deepseek-v4-1-flash, checked 2026-11-07; cached input not modelled).
# Claude: Claude API pricing, cached 2026-10-06 (Haiku rates up to 100K token prompts).
MODEL_PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "deepseek-v4-1-flash": (0.12, 0.475),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}


@lru_cache
def get_settings() -> Settings:
    return Settings()
