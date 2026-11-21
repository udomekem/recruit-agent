"""Phase 9: rate limits, the dead letter, kill (crash) tests, retention, the idempotency
audit and Insights."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, text

from app.config import Settings
from app.db.models import Candidate, FailedJob, Job, Score, ScreenCall
from app.db.session import SessionMaker
from app.security.ratelimit import MemoryLimiter, RateLimited
from tests.phase1_helpers import SCORE_JSON
from tests.test_calls import FULL_CALL, SAYS, shortlisted, talk, token_of
from tests.test_parse_step import AUTH, PROFILE, Env, cv_docx, make_env

# ---- rate limits -----------------------------------------------------------------------


async def test_the_memory_limiter_counts_per_window() -> None:
    now = [1000.0]
    lim = MemoryLimiter(clock=lambda: now[0])
    for _ in range(3):
        await lim.hit("k", 3, 60)
    with pytest.raises(RateLimited) as e:
        await lim.hit("k", 3, 60)
    assert 1 <= e.value.retry_after <= 61
    now[0] += 61
    await lim.hit("k", 3, 60)  # a new window
    await lim.hit("other", 3, 60)
    await lim.hit("k", 0, 60)  # 0 turns the limit off


@pytest.fixture
async def env(sessions: SessionMaker, settings: Settings) -> AsyncIterator[Env]:
    async for e in make_env(sessions, settings, [PROFILE, SCORE_JSON]):
        yield e


async def limited_env(sessions: SessionMaker, settings: Settings, **over: Any) -> Any:
    cfg = settings.model_copy(update={"rate_burst_per_second": 0, **over})
    return make_env(sessions, cfg, [PROFILE, SCORE_JSON])


@pytest.mark.integration
async def test_too_many_applications_from_one_address_get_429(
    sessions: SessionMaker, settings: Settings
) -> None:
    async for env in await limited_env(sessions, settings, rate_apply_per_hour=2):
        codes = []
        for _ in range(3):
            r = await env.c.post(f"/apply/{env.job_id}", data={"full_name": "x"})
            codes.append(r.status_code)
        assert codes[:2] != [429, 429] and codes[2] == 429
        assert int(r.headers["Retry-After"]) > 0
        # the recruiter's own tooling is not limited
        r = await env.c.post(f"/apply/{env.job_id}", data={"full_name": "x"}, headers=AUTH)
        assert r.status_code != 429


@pytest.mark.integration
async def test_call_turns_are_limited_per_link(sessions: SessionMaker, settings: Settings) -> None:
    async for env in await limited_env(sessions, settings, rate_turns_per_hour=2):
        cid = await shortlisted(env)
        token = await token_of(env, cid)
        assert (await env.c.post(f"/call/{token}/start", json={})).status_code == 200
        assert (await env.c.post(f"/call/{token}/start", json={})).status_code == 200
        assert (await env.c.post(f"/call/{token}/start", json={})).status_code == 429


# ---- dead letter -----------------------------------------------------------------------


@pytest.mark.integration
async def test_a_job_failing_its_last_try_is_recorded_and_can_be_retried(env: Env) -> None:
    from app.workers.worker import MAX_TRIES, dead_letter

    async def boom(ctx: dict[str, Any], *args: Any) -> None:
        raise RuntimeError("provider down")

    f = dead_letter(boom, "advance").coroutine
    cid = await env.apply(cv_docx())
    ctx = {"pipeline": env.p, "job_try": 1}
    with pytest.raises(RuntimeError):
        await f(ctx, cid, "APPLIED", 1)
    async with env.p.sessions() as s:
        assert (await s.execute(select(func.count()).select_from(FailedJob))).scalar_one() == 0
    ctx["job_try"] = MAX_TRIES
    with pytest.raises(RuntimeError):
        await f(ctx, cid, "APPLIED", 1)
    r = await env.c.get("/failed-jobs", headers=AUTH)
    rows = r.json()["failed"]
    assert len(rows) == 1 and rows[0]["kind"] == "advance" and rows[0]["args"][0] == cid
    assert "provider down" in rows[0]["error"]
    fid = rows[0]["id"]
    assert (await env.c.post(f"/failed-jobs/{fid}/retry", headers=AUTH)).status_code == 200
    await env.p.drain()
    assert (await env.state(cid))["state"] == "SCORED"  # the retry moved it on
    assert (await env.c.post(f"/failed-jobs/{fid}/retry", headers=AUTH)).status_code == 409
    assert (await env.c.get("/failed-jobs", headers=AUTH)).json()["failed"] == []


# ---- kill tests ------------------------------------------------------------------------


@pytest.mark.integration
async def test_a_crash_after_the_model_call_moves_once_on_rerun(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.workflow.pipeline as P

    # the worker dies after the score model call, before the move; the re-run scores again
    env.provider._script.append(SCORE_JSON)  # type: ignore[attr-defined]
    cid2 = await env.apply(cv_docx())
    real = P.apply_transition
    calls = {"n": 0}

    async def crash_once(*a: Any, **k: Any) -> Any:
        if k.get("actor_id") == "worker:score" and calls["n"] == 0:
            calls["n"] += 1
            raise SystemError("worker killed")
        return await real(*a, **k)

    monkeypatch.setattr(P, "apply_transition", crash_once)
    with pytest.raises(SystemError):
        await env.p.drain()
    snap = await env.state(cid2)
    assert snap["state"] == "PARSED"  # nothing moved, nothing half written
    # arq re-runs the lost job
    await env.p.schedule(await _snap(env, cid2))
    await env.p.drain()
    assert (await env.state(cid2))["state"] == "SCORED"
    async with env.p.sessions() as s:
        n = (
            await s.execute(
                select(func.count()).select_from(Score).where(Score.candidate_id == uuid.UUID(cid2))
            )
        ).scalar_one()
    assert n == 1


async def _snap(env: Env, cid: str) -> Any:
    from app.workflow.machine import get_candidate

    return await get_candidate(env.p.sessions, uuid.UUID(cid))


@pytest.mark.integration
async def test_a_call_that_ended_without_moving_the_candidate_is_finished_by_the_sweep(
    env: Env,
) -> None:
    cid = await shortlisted(env)
    token = await token_of(env, cid)
    await env.c.post(f"/call/{token}/start", json={})
    # the worker died after the call's last turn, before the move
    async with env.p.sessions() as s, s.begin():
        call = (await s.execute(select(ScreenCall))).scalar_one()
        call.status, call.end_reason = "declined", "screen call ended early: no consent"
    assert (await env.state(cid))["state"] == "SCREEN_CALL_QUEUED"
    assert await env.p.sweep_calls() == 1
    st = await env.state(cid)
    assert st["state"] == "NEEDS_REVIEW" and st["audit"][-1]["transition_id"] == "T25"
    assert await env.p.sweep_calls() == 0  # a second sweep changes nothing


# ---- retention -------------------------------------------------------------------------


@pytest.mark.integration
async def test_retention_erases_after_12_months_and_keeps_younger(env: Env) -> None:
    old = await env.apply(cv_docx())
    async with env.p.sessions() as s, s.begin():
        job = await s.get(Job, uuid.UUID(env.job_id))
        assert job is not None
        job.closed_at = datetime.now(UTC) - timedelta(days=380)
    assert await env.p.retention() == 1
    async with env.p.sessions() as s:
        c = await s.get(Candidate, uuid.UUID(old))
        assert c is not None and c.erased_at is not None and c.full_name is None
    async with env.p.sessions() as s, s.begin():
        job = await s.get(Job, uuid.UUID(env.job_id))
        assert job is not None
        job.closed_at = datetime.now(UTC) - timedelta(days=330)
    assert await env.p.retention() == 0


# ---- idempotency audit -----------------------------------------------------------------

SIDE_EFFECT_KEYS = {
    ("outbound_emails", "idempotency_key"),
    ("outbound_emails", "message_id"),
    ("audit_events", "candidate_id,idempotency_key"),
    ("screen_calls", "token_hash"),
    ("screen_calls", "candidate_id,purpose,attempt"),
    ("screen_turns", "call_id,position"),
    ("screen_reports", "call_id"),
    ("bookings", "candidate_id"),
    ("bookings", "job_id,starts_at"),
    ("inbox_messages", "mailbox_id,provider_message_id"),
}


@pytest.mark.integration
async def test_every_side_effect_has_a_unique_key(sessions: SessionMaker) -> None:
    async with sessions() as s:
        rows = (
            await s.execute(
                text(
                    """
            SELECT t.relname, string_agg(a.attname, ',' ORDER BY k.ord)
            FROM pg_index i
            JOIN pg_class t ON t.oid = i.indrelid
            JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord) ON true
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
            WHERE i.indisunique AND NOT i.indisprimary
            GROUP BY t.relname, i.indexrelid
            """
                )
            )
        ).all()
    have = {(r[0], r[1]) for r in rows}
    missing = SIDE_EFFECT_KEYS - have
    assert not missing, missing


# ---- insights --------------------------------------------------------------------------


@pytest.mark.integration
async def test_insights_add_up_cost_and_agreement_per_stage(env: Env) -> None:
    from tests.test_report import transcript_json

    cid = await shortlisted(env)
    scorer = transcript_json()
    env.provider._script.extend([*FULL_CALL, scorer, scorer, scorer])  # type: ignore[attr-defined]
    await talk(env, await token_of(env, cid), SAYS)
    r = await env.c.get("/insights", headers=AUTH)
    body = r.json()
    assert body["candidates"] == 1 and body["total_cost_usd"] > 0
    assert set(body["costs"]) >= {"parse", "score", "screen_call", "screen_report"}
    assert body["agreement"]["cv"]["decided"] == 1
    assert body["safe_line_rate"] is not None
    r2 = await env.c.get(f"/insights?job_id={env.job_id}", headers=AUTH)
    assert r2.json()["candidates"] == 1
    assert (await env.c.get("/insights")).status_code in (401, 403)
    _ = SecretStr
