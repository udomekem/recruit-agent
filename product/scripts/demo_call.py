"""Demo a screening call (phase 6). Synthetic candidates only.

    uv run python -m scripts.demo_call        # = make demo-call (needs make up)

Shortlists the newest scored candidate on an approved job (or reuses one already waiting
for a call), waits for the invite, and prints the call link. The same link is in the
invite email in the local test inbox (http://localhost:8025). Open it, choose "Type with
Sam" (or voice, once Vapi is set up), and answer Sam's questions.
"""

from __future__ import annotations

import os
import sys
import time

import httpx

from app.calls.service import call_url
from app.config import Settings

API = os.environ.get("API_URL", "http://localhost:8000")


def main() -> int:
    settings = Settings()
    if settings.recruiter_token is None:
        print("RECRUITER_TOKEN is not set (run make local-env)")
        return 1
    h = {"Authorization": f"Bearer {settings.recruiter_token.get_secret_value()}"}
    with httpx.Client(base_url=API, headers=h, timeout=20) as c:
        rows = c.get("/queue", params={"limit": 500}).json()
        items = rows.get("rows", rows) if isinstance(rows, dict) else rows
        waiting = [r for r in items if r.get("state") == "SCREEN_CALL_QUEUED"]
        scored = [r for r in items if r.get("state") == "SCORED"]
        if waiting:
            cid = waiting[0]["id"]
            print(f"candidate {cid} is already waiting for a call")
        elif scored:
            cid = scored[0]["id"]
            cand = c.get(f"/candidates/{cid}").json()
            r = c.post(
                f"/candidates/{cid}/shortlist",
                json={
                    "reason": "Demo: worth a screening call",
                    "expected_version": cand["state_version"],
                },
            )
            if r.status_code != 200:
                print(f"shortlist refused: {r.status_code} {r.text[:200]}")
                return 1
            print(f"shortlisted {cid}")
        else:
            print("no scored candidates: run make demo-seed (or apply on a job) first")
            return 1
        for _ in range(30):
            calls = c.get(f"/candidates/{cid}/screen-calls").json()["calls"]
            open_calls = [x for x in calls if x["status"] in ("invited", "in_progress")]
            if open_calls:
                import uuid

                print("call link:", call_url(uuid.UUID(open_calls[-1]["id"]), settings))
                print("the invite email is in the test inbox: http://localhost:8025")
                return 0
            time.sleep(1)
    print("no call attempt appeared; is the worker running? (make logs)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
