"""Public demo routes (phase 10). Present only when DEMO_MODE is on.

- GET  /try                     choose a demo job and a sample CV
- POST /try/start               start a demo (rate limited; daily spend cap)
- GET  /try/{token}             the demo page: follow the application through the pipeline
- GET  /try/{token}/state       its state (the page polls it)
- POST /try/{token}/decide      the visitor's recruiter decision
"""

import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.config import Settings
from app.demo import service as D
from app.security.ratelimit import guard

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


class DecideIn(BaseModel):
    choice: str = Field(pattern=r"^(shortlist|reject|advance|reject_after_call)$")
    version: int = Field(ge=0)


def register(app: FastAPI, cfg: Settings, Pl: Any, Store: Any) -> None:  # noqa: N803
    if not cfg.demo_mode:
        return

    def refused(exc: D.DemoRefused) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"error": "demo", "detail": str(exc)})

    @app.get("/try", response_class=HTMLResponse)
    async def try_page(request: Request, p: Pl) -> HTMLResponse:
        jobs = await D.demo_jobs(p.sessions)
        resting = await D.spent_today(p.sessions) >= cfg.demo_daily_usd
        kinds = {"Data Analyst": "analyst", "Registered Nurse": "nurse", "Site Supervisor": "site"}
        rows = []
        for j in jobs:
            kind = next((v for k, v in kinds.items() if j.title.startswith(k)), None)
            mine = [x for x in D.samples() if x.job_kind == kind] or D.samples()
            rows.append({"job": j, "samples": mine})
        return TEMPLATES.TemplateResponse(
            request, "try.html", {"company": cfg.company_name, "rows": rows, "resting": resting}
        )

    @app.post("/try/start", response_model=None)
    async def try_start(request: Request, p: Pl, store: Store) -> Any:
        ip = request.client.host if request.client else "unknown"
        await guard(request, cfg, scope="demo", ident=ip, per_hour=cfg.rate_apply_per_hour)
        form = await request.form()
        try:
            cid = await D.start_demo(
                p,
                store,
                job_id=uuid.UUID(str(form.get("job_id"))),
                sample_id=str(form.get("sample_id")),
                settings=cfg,
            )
        except (ValueError, TypeError):
            return refused(D.DemoRefused("pick a job and a sample CV", 400))
        except D.DemoRefused as exc:
            return refused(exc)
        return RedirectResponse(f"/try/{D.demo_token(cid, cfg)}", status_code=303)

    @app.get("/try/{token}", response_class=HTMLResponse)
    async def try_status_page(request: Request, token: str) -> HTMLResponse:
        try:
            D.candidate_of(token, cfg)
        except D.DemoRefused as exc:
            return HTMLResponse(f"<p>{exc}</p>", status_code=exc.status)
        return TEMPLATES.TemplateResponse(
            request,
            "try_status.html",
            {"company": cfg.company_name, "token": token},
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    @app.get("/try/{token}/state", response_model=None)
    async def try_state(token: str, p: Pl) -> Any:
        try:
            return await D.status(p, D.candidate_of(token, cfg), cfg)
        except D.DemoRefused as exc:
            return refused(exc)

    @app.post("/try/{token}/decide", response_model=None)
    async def try_decide(token: str, body: DecideIn, request: Request, p: Pl) -> Any:
        await guard(request, cfg, scope="demo-decide", ident=token, per_hour=30)
        try:
            await D.decide(p, D.candidate_of(token, cfg), body.choice, version=body.version)
        except D.DemoRefused as exc:
            return refused(exc)
        return {"ok": True}

    _ = (try_page, try_start, try_status_page, try_state, try_decide)
