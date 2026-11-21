"""Phase 9 recruiter routes: the dead letter list and Insights."""

import uuid
from typing import Any

from fastapi import FastAPI, HTTPException

from app.ops.insights import insights
from app.ops.ops import open_failures, resolve_failure


def register(app: FastAPI, Recruiter: Any, Pl: Any) -> None:  # noqa: N803
    @app.get("/failed-jobs")
    async def failed_jobs(_: Recruiter, p: Pl) -> dict[str, Any]:
        return {"failed": await open_failures(p.sessions)}

    @app.post("/failed-jobs/{failure_id}/retry")
    async def retry_failed(failure_id: uuid.UUID, actor: Recruiter, p: Pl) -> dict[str, Any]:
        if not await p.retry_failed(failure_id, actor_id=actor):
            raise HTTPException(status_code=409, detail="not open, or this kind cannot be retried")
        return {"ok": True}

    @app.post("/failed-jobs/{failure_id}/dismiss")
    async def dismiss_failed(failure_id: uuid.UUID, actor: Recruiter, p: Pl) -> dict[str, Any]:
        row = await resolve_failure(p.sessions, failure_id, action="dismiss", actor_id=actor)
        if row is None:
            raise HTTPException(status_code=409, detail="not open")
        return {"ok": True}

    @app.get("/insights")
    async def get_insights(_: Recruiter, p: Pl, job_id: uuid.UUID | None = None) -> dict[str, Any]:
        return await insights(p.sessions, job_id)

    _ = (failed_jobs, retry_failed, dismiss_failed, get_insights)
