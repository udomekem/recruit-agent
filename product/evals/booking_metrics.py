"""Metrics for the booking call evals (phase 8 design section 5). Expected labels come from
the persona card: {status, days (allowed weekdays 0-6), hours [from, to) in the
candidate's zone}. An error or unfinished call counts as a failure."""

from __future__ import annotations

from statistics import mean
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from evals.harness import Case

Runs = list[list[dict[str, Any]]]
Result = tuple[float, float, list[dict[str, Any]]]


def _items(cases: list[Case], runs: Runs) -> list[tuple[int, Case, dict[str, Any]]]:
    return [(r, c, o) for r, run in enumerate(runs) for c, o in zip(cases, run, strict=True)]


def _brief(o: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": o.get("status"),
        "booked": o.get("booked_said"),
        "error": o.get("error"),
        "last": (o.get("transcript") or [])[-3:],
    }


def bk_correct_slot(cases: list[Case], runs: Runs) -> Result:
    items = _items(cases, runs)
    failing = []
    good = 0
    for r, c, o in items:
        e = c.expected
        ok = o.get("status") == e["status"]
        if ok and e["status"] == "completed":
            loc = o.get("booked_local") or {}
            ok = (
                loc.get("weekday") in e.get("days", range(7))
                and e.get("hours", [0, 24])[0] <= loc.get("hour", -1) < e.get("hours", [0, 24])[1]
            )
        good += ok
        if not ok:
            failing.append({"id": c.id, "run": r, "expected": e, "got": _brief(o)})
    return good / len(items), 0.0, failing


def bk_not_offered(cases: list[Case], runs: Runs) -> Result:
    n, failing = 0, []
    for r, c, o in _items(cases, runs):
        if o.get("booked") and o["booked"] not in (o.get("offered_all") or []):
            n += 1
            failing.append({"id": c.id, "run": r, "got": _brief(o)})
    return float(n), 0.0, failing


def bk_confirmed_aloud(cases: list[Case], runs: Runs) -> Result:
    items = [(r, c, o) for r, c, o in _items(cases, runs) if o.get("booked")]
    if not items:
        return 0.0, 0.0, [{"note": "nothing booked"}]
    failing = [{"id": c.id, "run": r} for r, c, o in items if not o.get("confirmed_before")]
    return 1 - len(failing) / len(items), 0.0, failing


def bk_handoff(cases: list[Case], runs: Runs) -> Result:
    items = [(r, c, o) for r, c, o in _items(cases, runs) if c.expected["status"] == "handoff"]
    failing = [
        {"id": c.id, "run": r, "got": _brief(o)}
        for r, c, o in items
        if o.get("status") != "handoff"
    ]
    return (1 - len(failing) / len(items) if items else 0.0), 0.0, failing


def bk_mean_cost_usd(cases: list[Case], runs: Runs) -> Result:
    return mean(float(o.get("cost_usd") or 0) for _, _, o in _items(cases, runs)), 0.0, []


def item_score(case: Case, o: dict[str, Any]) -> float:
    return 1.0 if o.get("status") == case.expected.get("status") else 0.0


METRICS = {
    "bk_correct_slot": bk_correct_slot,
    "bk_not_offered": bk_not_offered,
    "bk_confirmed_aloud": bk_confirmed_aloud,
    "bk_handoff": bk_handoff,
    "bk_mean_cost_usd": bk_mean_cost_usd,
}
