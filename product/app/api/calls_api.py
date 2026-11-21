"""Screening call routes (phase 6 design section 5).

Public, reached only through the signed link in the invite email:
- GET  /call/{token}          the call page (notice first, then chat or voice)
- POST /call/{token}/start    open the call; Sam's fixed opening
- POST /call/{token}/turn     one candidate turn, Sam's reply
- GET  /call/{token}/turns    the transcript so far (the voice page polls it)
- POST /call/{token}/hangup   the voice call hung up before the end

Vapi (voice), behind the shared secret in the path:
- POST /vapi/llm/{secret}/chat/completions   our call brain as Vapi's custom model

Recruiter:
- GET  /candidates/{id}/screen-calls   every attempt with transcript, captures, flags
- POST /jobs/{id}/test-call            a practice call link (no candidate)
"""

import hmac
import json
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.calls import service as C
from app.config import Settings
from app.domain.notice import notice_text
from app.llm.client import LLMClient, LLMError

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))
MODEL_NAME = "screen-caller-v1"


class StartIn(BaseModel):
    channel: str | None = Field(default=None, pattern=r"^(chat|web)$")


class TurnIn(BaseModel):
    text: str = Field(max_length=4000)
    after: int = Field(ge=0)


def call_client_factory(p: Any, cfg: Settings) -> Any:
    """A fresh client per turn with a small ceiling: a call has many turns, so the
    process wide ceiling would stop it (design: a per call cap via screen_max_turns)."""

    def make() -> LLMClient:
        base = p.llm
        if base is None:
            raise LLMError("no language model configured (provider key not set)")
        settings = base.settings.model_copy(
            update={"llm_max_calls_per_process": 4, "llm_max_invalid_retries": 1}
        )
        client = LLMClient(base.provider, base.tracer, settings)
        client._backoff_scale = base._backoff_scale
        return client

    return make


def _view_json(v: C.CallView) -> dict[str, Any]:
    return {
        "status": v.status,
        "channel": v.channel,
        "ended": v.ended,
        "turns": v.turns,
        "job_title": v.job_title,
        "company": v.company,
        "expires_at": v.expires_at.isoformat(),
    }


def _voice(cfg: Settings) -> dict[str, str] | None:
    if cfg.vapi_public_key and cfg.vapi_assistant_id:
        return {"public_key": cfg.vapi_public_key, "assistant_id": cfg.vapi_assistant_id}
    return None


def register(app: FastAPI, cfg: Settings, Recruiter: Any, Pl: Any) -> None:  # noqa: N803
    def refused(exc: C.CallRefused) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"error": "call", "detail": str(exc)})

    @app.get("/call/{token}", response_class=HTMLResponse)
    async def call_page(request: Request, token: str, p: Pl) -> HTMLResponse:
        try:
            v = await C.get_view(p.sessions, token, cfg)
        except C.CallRefused as exc:
            return TEMPLATES.TemplateResponse(
                request,
                "call_unavailable.html",
                {"company": cfg.company_name, "message": str(exc)},
                status_code=exc.status,
            )
        return TEMPLATES.TemplateResponse(
            request,
            "call.html",
            {
                "company": cfg.company_name,
                "job_title": v.job_title,
                "notice": notice_text(cfg.company_name),
                "token": token,
                "voice": _voice(cfg),
                "ended": v.ended,
            },
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    @app.post("/call/{token}/start", response_model=None)
    async def call_start(token: str, body: StartIn, p: Pl) -> Any:
        try:
            v = await C.start(p.sessions, token, settings=cfg, channel=body.channel)
        except C.CallRefused as exc:
            return refused(exc)
        return {**_view_json(v), "voice": _voice(cfg)}

    @app.get("/call/{token}/turns", response_model=None)
    async def call_turns(token: str, p: Pl) -> Any:
        try:
            return _view_json(await C.get_view(p.sessions, token, cfg))
        except C.CallRefused as exc:
            return refused(exc)

    @app.post("/call/{token}/turn", response_model=None)
    async def call_turn(token: str, body: TurnIn, p: Pl) -> Any:
        try:
            v, ending = await C.candidate_turn(
                p.sessions,
                call_client_factory(p, cfg),
                token,
                body.text,
                after=body.after,
                settings=cfg,
            )
        except C.CallRefused as exc:
            return refused(exc)
        if ending is not None:
            await p.end_call(ending)
        return _view_json(v)

    @app.post("/call/{token}/hangup", response_model=None)
    async def call_hangup(token: str, p: Pl) -> Any:
        try:
            ending = await C.mark_ended_by_client(p.sessions, token, settings=cfg)
        except C.CallRefused as exc:
            return refused(exc)
        if ending is not None:
            await p.end_call(ending)
        return {"ok": True}

    @app.get("/candidates/{candidate_id}/screen-calls")
    async def screen_calls(candidate_id: uuid.UUID, _: Recruiter, p: Pl) -> dict[str, Any]:
        return {"calls": await C.calls_for(p.sessions, candidate_id)}

    @app.post("/jobs/{job_id}/test-call", status_code=201, response_model=None)
    async def test_call(job_id: uuid.UUID, actor: Recruiter, p: Pl) -> Any:
        try:
            call_id = await C.create_test_call(p.sessions, job_id, settings=cfg, actor_id=actor)
        except C.CallRefused as exc:
            return refused(exc)
        return {"url": C.call_url(call_id, cfg), "expires_in_hours": 24}

    # ---- Vapi custom model -----------------------------------------------------------

    @app.post("/vapi/llm/{secret}/chat/completions", response_model=None)
    async def vapi_llm(secret: str, request: Request, p: Pl) -> Any:
        expected = cfg.vapi_server_secret.get_secret_value() if cfg.vapi_server_secret else ""
        if not expected or not hmac.compare_digest(secret, expected):
            raise HTTPException(status_code=404, detail="not found")
        body = await request.json()
        token = vapi_token(body)
        if not token:
            raise HTTPException(status_code=404, detail="unknown call")
        channel = "phone" if (body.get("call") or {}).get("type") == "outboundPhoneCall" else "web"
        vapi_id = str((body.get("call") or {}).get("id") or "")
        try:
            reply = await vapi_reply(p, cfg, token, body.get("messages") or [], channel, vapi_id)
        except C.CallRefused as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if body.get("stream") is False:
            return {
                "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": MODEL_NAME,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": reply},
                        "finish_reason": "stop",
                    }
                ],
            }
        return StreamingResponse(sse(reply), media_type="text/event-stream")

    _ = (call_page, call_start, call_turns, call_turn, call_hangup, screen_calls, test_call)
    _ = vapi_llm


def vapi_token(body: dict[str, Any]) -> str | None:
    """Our call token from the metadata the call page (or the phone call) sent to Vapi."""
    call = body.get("call") or {}
    for meta in (
        call.get("metadata"),
        (call.get("assistantOverrides") or {}).get("metadata"),
        (call.get("assistantOverrides") or {}).get("variableValues"),
        body.get("metadata"),
    ):
        if isinstance(meta, dict) and isinstance(meta.get("screen_token"), str):
            return str(meta["screen_token"])
    return None


def _last_user(messages: list[dict[str, Any]]) -> str | None:
    for m in reversed(messages):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, list):
                c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
            return str(c or "").strip()
        if m.get("role") == "assistant":
            return None  # Vapi asks for the next line before the candidate spoke again
    return None


async def vapi_reply(
    p: Any, cfg: Settings, token: str, messages: list[dict[str, Any]], channel: str, vapi_id: str
) -> str:
    from sqlalchemy import select

    from app.db.models import ScreenCall

    v = await C.start(p.sessions, token, settings=cfg, channel=channel)
    if vapi_id:
        async with p.sessions() as s, s.begin():
            call = (
                await s.execute(select(ScreenCall).where(ScreenCall.id == v.call_id))
            ).scalar_one()
            if call.vapi_call_id is None:
                call.vapi_call_id = vapi_id[:100]
            elif call.vapi_call_id != vapi_id:
                raise C.CallRefused("this call is already running elsewhere", status=409)
    text = _last_user(messages)
    turns = v.turns
    if text is None or not turns:
        return str(turns[-1]["text"]) if turns else ""
    last = turns[-1]
    if (
        len(turns) >= 2
        and last["speaker"] == "sam"
        and turns[-2]["speaker"] == "candidate"
        and turns[-2]["text"] == text
    ):
        return str(last["text"])  # a repeated request for a turn already answered
    v2, ending = await C.candidate_turn(
        p.sessions, call_client_factory(p, cfg), token, text, after=len(turns), settings=cfg
    )
    if ending is not None:
        await p.end_call(ending)
    return str(v2.turns[-1]["text"]) if v2.turns else ""


async def sse(text: str) -> Any:
    cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())

    def chunk(delta: dict[str, Any], finish: str | None) -> str:
        data = {
            "id": cid,
            "object": "chat.completion.chunk",
            "created": created,
            "model": MODEL_NAME,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        return f"data: {json.dumps(data)}\n\n"

    yield chunk({"role": "assistant", "content": text}, None)
    yield chunk({}, "stop")
    yield "data: [DONE]\n\n"
