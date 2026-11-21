"""Debug: time one mid-call screen turn by reasoning effort (phase 6 latency check)."""

from __future__ import annotations

import asyncio
import time

from app.agents.screen_caller import PROMPT, TurnOutput
from app.calls.script import CallState
from app.config import get_settings
from app.llm.client import DATA_RULES, strict_json_schema
from app.llm.prompts import load_prompt
from app.llm.providers import KieProvider
from evals.harness import load_dataset
from evals.screen_agents import make_script


async def main() -> None:
    s = get_settings()
    assert s.kie_api_key is not None
    case = next(c for c in load_dataset("screen-v1") if c.id == "screen-ideal")
    sc = make_script(case.input)
    st = CallState(step="confirm:notice_period", consent_given=True)
    cur = sc.step(st.step)
    nxt = sc.after(st.step)
    assert cur and nxt
    msg = (
        f"Job facts: Data Analyst, Northwind Talent, Sydney NSW, hybrid.\nCurrent step: "
        f"{cur.id}: {cur.question} (format {cur.capture_format})\nNext step: {nxt.id}: "
        f"{nxt.question}\nAllowed reply_asks: {cur.id!r}, {nxt.id!r}\n\n"
        '<untrusted_data name="candidate_latest_turn">\nOne to two weeks.\n</untrusted_data>'
    )
    system = f"{load_prompt(PROMPT)}\n\n{DATA_RULES}"
    schema = strict_json_schema(TurnOutput)
    for url, model, efforts in (
        (s.kie_responses_url, "deepseek-v4-1-flash", ["none"]),
        ("https://api.kie.ai/codex/v1/responses", "gpt-5-6-terra", ["low", "minimal"]),
        ("https://api.kie.ai/codex/v1/responses", "gpt-5-6-luna", ["none"]),
    ):
        p = KieProvider(s.kie_api_key.get_secret_value(), 60, url)
        for effort in efforts:
            times = []
            for _ in range(3):
                t0 = time.perf_counter()
                try:
                    r = await p.complete(
                        model=model,
                        system=system,
                        messages=[{"role": "user", "content": msg}],
                        json_schema=schema,
                        max_tokens=2000,
                        effort=effort,
                    )
                    ok = f"out={r.output_tokens} text={str(r.text)[:60]!r}"
                except Exception as exc:
                    ok = f"ERR {type(exc).__name__}: {str(exc)[:120]}"
                times.append(round((time.perf_counter() - t0) * 1000))
            print(f"{model} effort={effort}: ms={times} {ok}")


if __name__ == "__main__":
    asyncio.run(main())
