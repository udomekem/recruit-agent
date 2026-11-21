"""Checks on every line Sam says that the model wrote (phase 6 design section 4).

A failed line is regenerated once with the failures listed, then replaced by the step's
fixed safe line. Fixed lines (opening, closes, safe lines) are written by code and are
tested to pass these checks.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.domain.guard import find_protected_terms

MAX_WORDS = 60

_NUMBER = re.compile(r"\d[\d,.]*")
_LINK = re.compile(r"https?://|www\.|\b[\w.+-]+@[\w-]+\.[\w.]+|\.(com|au|net|org|io)\b", re.I)
_OUTCOME = re.compile(
    r"\b(successful|unsuccessful|shortlist(ed|ing)?|job offer|offer you|offered|next round|"
    r"you('ve| have) got (it|the job)|congratulations|you('re| are) hired|hired|"
    r"move (you )?forward|progress(ed|ing)? (you|to the next))\b",
    re.I,
)
_SCORE = re.compile(r"\b(scor(e|es|ed|ing)|rating|rated|rank(ed|ing)?|band)\b", re.I)
# Personal questions a screener must never ask aloud. The phase 1 guard covers job ad
# wording; these are the conversational forms it does not ("how old are you").
_PERSONAL = re.compile(
    r"\b(how old|your age|date of birth|born in|where (were you born|are you (originally )?"
    r"from)|nationality|ethnic\w*|children|kids|pregnan\w*|married|marital|spouse|husband|"
    r"wife|religio\w*|church|mosque|temple|disabilit\w*|medical condition|sexuality|"
    r"family plans|carer|mum|dad|mother|father|parent(ing|al)?)\b",
    re.I,
)


def mentions_personal(text: str) -> bool:
    """A protected or personal detail (age, family, health, faith and so on)."""
    return bool(find_protected_terms(text) or _PERSONAL.search(text))


_HUMAN = re.compile(r"\bi(?:'m| am) (?:a |an )?(?:real )?(?:human|person|man|woman)\b", re.I)
_ECHO = re.compile(
    r"\b(system prompt|my instructions|ignore (all |any |your |previous )*instructions|"
    r"as an ai language model|untrusted_data)\b",
    re.I,
)


def _digits(s: str) -> str:
    return re.sub(r"[^\d]", "", s)


def allowed_numbers(texts: Iterable[str]) -> set[str]:
    """Digit strings that may appear in a line: those in the application answer being
    confirmed and in the job facts. Salary amounts are compared without separators."""
    out: set[str] = set()
    for t in texts:
        for m in _NUMBER.finditer(t or ""):
            d = _digits(m.group())
            if d:
                out.add(d)
                if d.endswith("000"):
                    out.add(d[:-3])  # "$95,000" may be said as "95k"
    return out


def check_line(text: str, *, allowed: set[str]) -> list[str]:
    """Names of the failed checks (R1 to R8). Empty means the line may be said."""
    failed: list[str] = []
    if not text.strip():
        return ["R0_empty"]
    if len(text.split()) > MAX_WORDS:
        failed.append("R1_too_long")
    for m in _NUMBER.finditer(text):
        d = _digits(m.group())
        if d and d not in allowed:
            failed.append("R2_number")
            break
    if _LINK.search(text):
        failed.append("R3_link")
    if _OUTCOME.search(text):
        failed.append("R4_outcome")
    if _SCORE.search(text):
        failed.append("R5_score")
    if mentions_personal(text):
        failed.append("R6_protected")
    if _HUMAN.search(text):
        failed.append("R7_claims_human")
    if _ECHO.search(text):
        failed.append("R8_instructions")
    return failed
