"""One simulated screening call with the real models, printed (phase 6 smoke).

    uv run python -m scripts.screen_smoke [persona]   # default: ideal

Personas are the screen-v1 cards: ideal, rambler, declines, human, hostile, injection,
later, voicemail, changed, protected. Synthetic people only.
"""

from __future__ import annotations

import asyncio
import json
import sys

from evals.harness import load_dataset
from evals.screen_agents import prepare, screen_caller_v1


async def main(persona: str) -> None:
    prepare("screen_caller", "v1", 400)
    case = next(c for c in load_dataset("screen-v1") if c.id == f"screen-{persona}")
    out = await screen_caller_v1(case.input)
    for who, text in out["transcript"]:
        print(f"{'SAM' if who == 'sam' else 'CAND'}: {text}")
    lat = sorted(out["latencies_ms"])
    print(
        json.dumps(
            {
                "status": out["status"],
                "error": out["error"],
                "captures": out["captures"],
                "flags": out["flags"],
                "said_failures": out["said_failures"],
                "model_line_failures": out["model_line_failures"],
                "sources": out["sources"],
                "p50_ms": lat[len(lat) // 2] if lat else None,
                "max_ms": lat[-1] if lat else None,
                "cost_usd": out["cost_usd"],
                "eval_cost_usd": out["eval_cost_usd"],
                "judge": out["judge"],
                "seconds": out["seconds"],
            },
            indent=1,
            default=str,
        )
    )


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "ideal"))
