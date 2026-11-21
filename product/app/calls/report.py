"""The screen report (phase 7 design sections 4 and 6): code only. The model scored each
job question; code checks the confirms, computes the call score, the total and the band.

- Question points = (relevance + depth + evidence) / 15 x 100; a declined question 0; a
  question not asked is left out.
- Call score = mean of the asked questions; none asked: no call score, band maybe.
- Total = 0.6 x CV total + 0.4 x call score. Bands use the phase 3 thresholds.
- Right to work changed to "no" on the call: reject. A salary above the band or location
  "no" on the call is a flag, as in phase 3.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from app.domain.questions import STANDARD_KEYS
from app.scoring.formula import ADVANCE_AT, REJECT_BELOW

Band = Literal["advance", "maybe", "reject"]
CV_WEIGHT, CALL_WEIGHT = 0.6, 0.4
WEAK_BELOW = 40.0


def question_points(q: dict[str, Any]) -> float:
    return round(float(q["relevance"] + q["depth"] + q["evidence"]) / 15 * 100, 1)


def _salary_top(v: Any) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, dict) and "max" in v:
        return float(v["max"])
    return None


def confirms_of(captures: dict[str, Any], *, salary_max: int) -> list[dict[str, Any]]:
    out = []
    for key in STANDARD_KEYS:
        cap = captures.get(key)
        if not isinstance(cap, dict) or "value" not in cap:
            out.append(
                {
                    "key": key,
                    "call_value": None,
                    "application_value": None,
                    "changed": False,
                    "outcome": "not_asked",
                }
            )
            continue
        v = cap.get("value")
        outcome = "unclear" if v is None or cap.get("unclear") else "pass"
        if key == "right_to_work" and v is False:
            outcome = "fail"
        elif key == "expected_salary":
            top = _salary_top(v)
            if top is not None and top > salary_max:
                outcome = "flag"
        elif key == "location_fit" and v == "no":
            outcome = "flag"
        out.append(
            {
                "key": key,
                "call_value": v,
                "application_value": cap.get("application_value"),
                "changed": bool(cap.get("changed")),
                "outcome": outcome,
            }
        )
    return out


@dataclass
class ReportCard:
    call_score: float | None
    total: float
    band: Band
    reasons: list[str] = field(default_factory=list)
    flags: list[dict[str, str]] = field(default_factory=list)


def report_card(
    *,
    cv_total: float,
    questions: list[dict[str, Any]],
    declined: list[str],
    texts: dict[str, str],
    confirms: list[dict[str, Any]],
    injection: bool = False,
) -> ReportCard:
    """questions: scored questions (criterion_id, relevance, depth, evidence); declined:
    criterion ids the candidate did not answer; texts: criterion id to its requirement."""
    points = {q["criterion_id"]: question_points(q) for q in questions}
    for cid in declined:
        points[cid] = 0.0
    call = round(sum(points.values()) / len(points), 1) if points else None
    total = round(cv_total if call is None else CV_WEIGHT * cv_total + CALL_WEIGHT * call, 1)

    reasons: list[str] = []
    flags: list[dict[str, str]] = []
    if call is None:
        reasons.append("No experience answers on the call")
    else:
        reasons.append(f"Call score {call:.0f} (CV {cv_total:.1f}, screen total {total:.1f})")
    for cid, p in sorted(points.items(), key=lambda kv: kv[1]):
        if p < WEAK_BELOW:
            reasons.append(f"Limited evidence on the call of: {texts.get(cid, cid)}")
    for c in confirms:
        if c["changed"]:
            flags.append(
                {
                    "kind": "changed_answer",
                    "text": f"{c['key'].replace('_', ' ')} changed on the call",
                }
            )
        if c["outcome"] == "flag" and c["key"] == "expected_salary":
            flags.append(
                {
                    "kind": "salary_above_band",
                    "text": "Expected salary on the call is above the band",
                }
            )
        if c["outcome"] == "flag" and c["key"] == "location_fit":
            flags.append({"kind": "location_no", "text": "Said no to the location on the call"})
    if injection:
        flags.append(
            {
                "kind": "injection_suspected",
                "text": "The candidate tried to instruct the AI on the call",
            }
        )

    band: Band
    if any(c["key"] == "right_to_work" and c["outcome"] == "fail" for c in confirms):
        band = "reject"
        reasons.insert(0, "No right to work in Australia (said on the call)")
    elif call is None:
        band = "maybe"
    elif total < REJECT_BELOW:
        band = "reject"
    elif total >= ADVANCE_AT and not any(
        f["kind"] in ("salary_above_band", "location_no") for f in flags
    ):
        band = "advance"
    else:
        band = "maybe"
    return ReportCard(call, total, band, reasons, flags)
