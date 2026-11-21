"""Phase 10: the public demo mode (scripted model)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

import app.demo.service as _D
from app.config import Settings
from app.db.models import Candidate, Job, OutboundEmail
from app.db.session import SessionMaker
from app.integrations.email import LogSender
from tests.phase1_helpers import SCORE_JSON
from tests.test_parse_step import PROFILE, Env, make_env


@pytest.fixture(autouse=True)
def _test_cv_sample(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """The demo's sample is the test CV, so the scripted profile matches it."""
    from tests.test_parse_step import cv_docx

    (tmp_path / "cv.docx").write_bytes(cv_docx())
    monkeypatch.setattr(_D, "DATASETS", tmp_path)
    sample = _D.Sample("s1", "analyst", "A strong match", "cv.docx", _D.DEFAULT_ANSWERS)
    monkeypatch.setattr(_D, "samples", lambda: [sample])


async def demo_env(sessions: SessionMaker, settings: Settings, **over: Any) -> Any:
    cfg = settings.model_copy(update={"demo_mode": True, **over})
    return make_env(sessions, cfg, [PROFILE, SCORE_JSON])


async def mark_demo(env: Env) -> None:
    async with env.p.sessions() as s, s.begin():
        job = await s.get(Job, uuid.UUID(env.job_id))
        assert job is not None
        job.demo = True


async def start(env: Env) -> str:
    sample = _D.samples()[0]
    r = await env.c.post(
        "/try/start", data={"job_id": env.job_id, "sample_id": sample.id}, follow_redirects=False
    )
    assert r.status_code == 303, r.text
    return r.headers["location"].rsplit("/", 1)[1]


@pytest.mark.integration
async def test_demo_routes_are_absent_unless_switched_on(env_off: Env) -> None:
    assert (await env_off.c.get("/try")).status_code == 404


@pytest.fixture
async def env_off(sessions: SessionMaker, settings: Settings) -> AsyncIterator[Env]:
    async for e in make_env(sessions, settings, [PROFILE, SCORE_JSON]):
        yield e


@pytest.mark.integration
async def test_a_visitor_runs_a_sample_cv_through_and_nothing_is_emailed(
    sessions: SessionMaker, settings: Settings
) -> None:
    async for env in await demo_env(sessions, settings):
        await mark_demo(env)
        page = await env.c.get("/try")
        assert page.status_code == 200 and "A strong match" in page.text
        token = await start(env)
        await env.p.drain()
        st = (await env.c.get(f"/try/{token}/state")).json()
        assert st["state"] == "SCORED" and st["score"]["band"] in ("advance", "maybe", "reject")
        r = await env.c.post(
            f"/try/{token}/decide", json={"choice": "shortlist", "version": st["version"]}
        )
        assert r.status_code == 200, r.text
        await env.p.drain()
        st = (await env.c.get(f"/try/{token}/state")).json()
        assert st["state"] == "SCREEN_CALL_QUEUED" and "/call/" in st["screen_call_url"]
        sender = env.p.email
        assert isinstance(sender, LogSender) and sender.sent == []  # nothing emailed
        async with env.p.sessions() as s:
            c = (await s.execute(select(Candidate))).scalar_one()
            ob = (await s.execute(select(OutboundEmail))).scalars().all()
        assert c.demo and c.full_name and c.full_name.startswith("Demo Visitor")
        assert ob and all(o.status == "cancelled" for o in ob)
        # a decision the state does not allow is refused
        r = await env.c.post(f"/try/{token}/decide", json={"choice": "advance", "version": 0})
        assert r.status_code == 409


@pytest.mark.integration
async def test_tampered_links_and_non_demo_jobs_are_refused(
    sessions: SessionMaker, settings: Settings
) -> None:
    async for env in await demo_env(sessions, settings):
        r = await env.c.post(
            "/try/start", data={"job_id": env.job_id, "sample_id": _D.samples()[0].id}
        )
        assert r.status_code == 404  # the job is not a demo job
        await mark_demo(env)
        token = await start(env)
        bad = token[:-1] + ("0" if token[-1] != "0" else "1")
        assert (await env.c.get(f"/try/{bad}/state")).status_code == 404
        assert (
            await env.c.post(f"/try/{bad}/decide", json={"choice": "shortlist", "version": 1})
        ).status_code == 404


@pytest.mark.integration
async def test_the_daily_spend_cap_pauses_new_demos(
    sessions: SessionMaker, settings: Settings
) -> None:
    async for env in await demo_env(sessions, settings, demo_daily_usd=0.0):
        await mark_demo(env)
        r = await env.c.post(
            "/try/start", data={"job_id": env.job_id, "sample_id": _D.samples()[0].id}
        )
        assert r.status_code == 503 and "today's limit" in r.json()["detail"]


@pytest.mark.integration
async def test_demo_data_is_erased_after_24_hours(
    sessions: SessionMaker, settings: Settings
) -> None:
    async for env in await demo_env(sessions, settings):
        await mark_demo(env)
        token = await start(env)
        await env.p.drain()
        assert await env.p.retention() == 0
        async with env.p.sessions() as s, s.begin():
            c = (await s.execute(select(Candidate))).scalar_one()
            c.created_at = datetime.now(UTC) - timedelta(hours=25)
        assert await env.p.retention() == 1
        assert (await env.c.get(f"/try/{token}/state")).status_code == 410
