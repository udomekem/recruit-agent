"""Create the demo jobs for the public demo (phase 10). Synthetic, idempotent.

    uv run python -m scripts.demo_tenant        # = make demo-tenant (needs the database)

Three open demo jobs (Data Analyst, Registered Nurse, Site Supervisor) with the fixed
phase 3 rubrics, marked `demo`. Run once; a second run changes nothing. Then set
DEMO_MODE=true and open http://localhost:8000/try.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import func, select

from app.config import get_settings
from app.db.models import Job
from app.db.session import make_engine, make_sessionmaker
from app.domain.jobs import JobState, WorkArrangement
from app.domain.states import ActorType
from app.workflow import jobs as J
from scripts.demo_seed import ADS, load


async def main() -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessions = make_sessionmaker(engine)
    async with sessions() as s:
        have = (
            await s.execute(select(func.count()).select_from(Job).where(Job.demo.is_(True)))
        ).scalar_one()
    if have:
        print(f"{have} demo jobs already exist: nothing to do")
        await engine.dispose()
        return
    rubrics, _rows = load()
    for kind in ("analyst", "nurse", "site"):
        spec = rubrics[kind]
        snap = await J.create_job(
            sessions,
            J.JobFields(
                title=spec["title"],
                description=ADS[kind],
                location="Sydney NSW",
                work_arrangement=WorkArrangement.HYBRID,
                salary_min=int(spec["salary_max"] * 0.8),
                salary_max=int(spec["salary_max"]),
            ),
            [],
            actor_id="demo-tenant",
        )
        snap, version = await J.save_rubric(
            sessions,
            snap.id,
            criteria=spec["criteria"],
            flags=[],
            source="recruiter",
            actor_type=ActorType.SYSTEM,
            actor_id="demo-tenant",
            to=JobState.RUBRIC_READY,
            reason="demo tenant: fixed rubric",
            expected_state=JobState.DRAFT,
            expected_version=snap.state_version,
        )
        await J.approve_and_open(
            sessions, snap.id, version=version, actor_id="demo-tenant", reason="demo tenant"
        )
        async with sessions() as s, s.begin():
            job = await s.get(Job, snap.id)
            assert job is not None
            job.demo = True
        print(f"demo job: {spec['title']} ({snap.id})")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
