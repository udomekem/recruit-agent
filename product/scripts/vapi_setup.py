"""Create or update the Vapi assistant that voices Sam (phase 6, `make vapi-setup`).

Needs VAPI_PRIVATE_KEY and VAPI_SERVER_SECRET in product/.env, and a public URL for the
API: `--server-url`, or VAPI_SERVER_URL (`make tunnel` passes it). Writes the assistant id
to VAPI_ASSISTANT_ID in .env (an id, not a secret). Prints no keys.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from pathlib import Path

from app.calls.vapi import upsert_assistant
from app.config import Settings

ENV = Path(__file__).resolve().parents[1] / ".env"


def _set_env(name: str, value: str) -> None:
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.is_file() else []
    out, done = [], False
    for line in lines:
        if re.match(rf"^{name}=", line):
            out.append(f"{name}={value}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{name}={value}")
    ENV.write_text("\n".join(out) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server-url", default="")
    args = ap.parse_args()
    settings = Settings()
    url = args.server_url or settings.vapi_server_url
    if not url.startswith("https://"):
        raise SystemExit("needs a public https URL: run `make tunnel` (or pass --server-url)")
    if settings.vapi_private_key is None:
        raise SystemExit("VAPI_PRIVATE_KEY is not set in product/.env")
    assistant_id = asyncio.run(upsert_assistant(settings, url))
    _set_env("VAPI_ASSISTANT_ID", assistant_id)
    _set_env("VAPI_SERVER_URL", url)
    print(f"Vapi assistant ready: {assistant_id} (model URL on {url}); restart the API")


if __name__ == "__main__":
    main()
