"""Vapi (voice) for screening calls (phase 6 design section 5).

- The stored assistant `recruit-agent-sam` uses our call brain as its custom model
  (`/vapi/llm/<VAPI_SERVER_SECRET>/chat/completions` on the public URL). A browser web call
  cannot set the model URL with the public key (Vapi refuses it), so the assistant is
  created once with the private key (`make vapi-setup`) and `make tunnel` updates its URL.
- Every closing line ends with the end call phrase, so Vapi hangs up after Sam says it.
- Phone calls are refused unless PHONE_CALLS_ENABLED, the Vapi key, the phone number and
  the assistant are all set, and only inside calling hours.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.calls.script import END_PHRASE
from app.config import Settings

ASSISTANT_NAME = "recruit-agent-sam"
MAX_CALL_SECONDS = 660  # the brief's 10 minute limit plus the close


class PhoneRefused(Exception):
    pass


def in_calling_hours(now: datetime, settings: Settings) -> bool:
    local = now.astimezone(ZoneInfo(settings.calling_timezone))
    return (
        local.weekday() < 5
        and settings.calling_hours_start <= local.hour < settings.calling_hours_end
    )


def phone_ready(settings: Settings) -> bool:
    return bool(
        settings.phone_calls_enabled
        and settings.vapi_private_key is not None
        and settings.vapi_phone_number_id
        and settings.vapi_assistant_id
    )


def au_e164(number: str | None) -> str | None:
    """ "0491 570 156" or "+61 491 570 156" to "+61491570156"; None if not an AU number."""
    if not number:
        return None
    digits = re.sub(r"[^\d+]", "", number)
    if digits.startswith("+61") and len(digits) == 12:
        return digits
    if digits.startswith("0") and len(digits) == 10:
        return "+61" + digits[1:]
    return None


def assistant_body(settings: Settings, server_url: str) -> dict[str, Any]:
    if settings.vapi_server_secret is None:
        raise ValueError("VAPI_SERVER_SECRET is not set (run make local-env)")
    secret = settings.vapi_server_secret.get_secret_value()
    return {
        "name": ASSISTANT_NAME,
        "firstMessageMode": "assistant-speaks-first-with-model-generated-message",
        "model": {
            "provider": "custom-llm",
            "url": f"{server_url.rstrip('/')}/vapi/llm/{secret}",
            "model": "screen-caller-v1",
        },
        "transcriber": {"provider": "deepgram", "model": "nova-2", "language": "en-AU"},
        "endCallPhrases": [END_PHRASE.rstrip(".").lower()],
        "maxDurationSeconds": MAX_CALL_SECONDS,
        "recordingEnabled": False,  # design Q5: transcript only, no audio kept
        "voicemailMessage": (
            f"Hi, this is Sam, an AI assistant from {settings.company_name}, calling about "
            f"your application. We'll try again soon. {END_PHRASE}"
        ),
        "metadata": {"app": "recruit-agent"},
    }


async def upsert_assistant(settings: Settings, server_url: str, *, transport: Any = None) -> str:
    """Create the stored assistant, or update its model URL. Returns its id."""
    import httpx

    if settings.vapi_private_key is None:
        raise ValueError("VAPI_PRIVATE_KEY is not set")
    headers = {"Authorization": f"Bearer {settings.vapi_private_key.get_secret_value()}"}
    body = assistant_body(settings, server_url)
    async with httpx.AsyncClient(
        base_url=settings.vapi_api_url, headers=headers, timeout=15, transport=transport
    ) as c:
        if settings.vapi_assistant_id:
            r = await c.patch(f"/assistant/{settings.vapi_assistant_id}", json=body)
        else:
            r = await c.post("/assistant", json=body)
        if r.status_code >= 400:
            raise RuntimeError(f"Vapi refused the assistant ({r.status_code}): {r.text[:300]}")
        return str(r.json()["id"])


async def start_phone_call(
    settings: Settings,
    *,
    token: str,
    number: str | None,
    now: datetime,
    idempotency_key: str,
    transport: Any = None,
) -> str:
    """Place one outbound call for a call attempt. Returns Vapi's call id."""
    import httpx

    if not phone_ready(settings):
        raise PhoneRefused("phone calls are off")
    if not in_calling_hours(now, settings):
        raise PhoneRefused("outside calling hours")
    e164 = au_e164(number)
    if e164 is None:
        raise PhoneRefused("no Australian phone number")
    assert settings.vapi_private_key is not None
    headers = {
        "Authorization": f"Bearer {settings.vapi_private_key.get_secret_value()}",
        "Idempotency-Key": idempotency_key,
    }
    body = {
        "assistantId": settings.vapi_assistant_id,
        "phoneNumberId": settings.vapi_phone_number_id,
        "customer": {"number": e164},
        "assistantOverrides": {"metadata": {"screen_token": token}},
        "metadata": {"screen_token": token},
    }
    async with httpx.AsyncClient(
        base_url=settings.vapi_api_url, headers=headers, timeout=15, transport=transport
    ) as c:
        r = await c.post("/call", json=body)
    if r.status_code >= 400:
        raise PhoneRefused(f"Vapi refused the call ({r.status_code})")
    return str(r.json()["id"])
