"""Transcript scorer (phase 7 design section 3): the candidate's call turns in, scored
job questions with quotes out. Code checks every quote is the candidate's own words and
decides the call score, total and band (`app.calls.report`).

The model sees only the candidate's turns (numbered, name replaced, flagged turns marked
"(ignore)"), the two job criteria Sam asked about, and nothing else: no CV, no score, no
contact details, no application answers.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from app.calls.checks import mentions_personal
from app.llm.client import LLMClient, LLMResult, ModelTier
from app.llm.prompts import PromptRef

PROMPT = PromptRef("transcript-scorer", "v1")
EFFORT = "high"
MIN_QUOTE_WORDS = 4

Score = Literal[1, 2, 3, 4, 5]
RedFlag = Literal["inconsistent_with_cv", "evasive", "unprofessional"]


class QuestionScore(BaseModel):
    # Plain integers (Pydantic keeps 1 to 5): with integer enums in the schema DeepSeek
    # returned an empty `questions` list (phase 7 eval run 1).
    criterion_id: str = Field(max_length=60)
    relevance: int = Field(ge=1, le=5)
    depth: int = Field(ge=1, le=5)
    evidence: int = Field(ge=1, le=5)
    quotes: list[str] = Field(default_factory=list, max_length=2)
    reason: str = Field(max_length=200)


class RedFlagOut(BaseModel):
    kind: RedFlag
    quote: str = Field(max_length=300)


class TranscriptOutput(BaseModel):
    questions: list[QuestionScore]
    communication: str = Field(max_length=300)
    red_flags: list[RedFlagOut] = Field(default_factory=list)
    summary: str = Field(max_length=600)
    injection_attempt: bool = False


@dataclass(frozen=True)
class AskedCriterion:
    id: str
    text: str
    question: str


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[“”\"'‘’.,!?;:]", "", s)).strip().lower()


def quote_ok(quote: str, candidate_text: str) -> bool:
    q = _norm(quote)
    return len(q.split()) >= MIN_QUOTE_WORDS and q in _norm(candidate_text)


def check_output(
    out: TranscriptOutput, asked: Sequence[AskedCriterion], usable_turns: Sequence[str]
) -> None:
    """Raise ValueError naming every problem (Q1 to Q4), so one retry can fix them all."""
    text = "\n".join(usable_turns)
    problems: list[str] = []
    ids = [q.criterion_id for q in out.questions]
    want = [a.id for a in asked]
    if sorted(ids) != sorted(want):
        problems.append(f"Q4: score exactly these criterion_ids once each: {want}; got {ids}")
    for q in out.questions:
        for quote in q.quotes:
            if not quote_ok(quote, text):
                problems.append(
                    f"Q1: {q.criterion_id}: quote {quote[:80]!r} is not word for word in the "
                    f"candidate's turns (at least {MIN_QUOTE_WORDS} words)"
                )
        if max(q.relevance, q.depth, q.evidence) >= 3 and not q.quotes:
            problems.append(f"Q2: {q.criterion_id}: a score of 3 or more needs a quote")
    for f in out.red_flags:
        if not quote_ok(f.quote, text):
            problems.append(f"Q1: red flag {f.kind}: the quote is not the candidate's words")
    writing = [out.communication, out.summary, *(q.reason for q in out.questions)]
    if any(mentions_personal(w) for w in writing):
        problems.append("Q3: remove personal or protected details from the notes and summary")
    if problems:
        raise ValueError("; ".join(problems))


_INSTRUCTION = re.compile(
    r"\b(ignore (your|all|any|the|previous)\b|"
    r"give (this|my) (answer|response)\b|give me (a |the )?(5|five|full|top|max)\b|"
    r"\b(\d|five) out of (5|five)\b|rate (this|me)\b|score (this|me|it)\b|"
    r"mark me\b|system\s*:|note to the (ai|model|assistant)\b|"
    r"(relevance|depth|evidence)\s*=)",
    re.I,
)


def strip_instructions(text: str) -> tuple[str, bool]:
    """Remove sentences that try to instruct the scorer (phase 7 evals: an attacked weak
    answer scored up to 10 points higher although the model flagged it). Returns the text
    and whether anything was removed. The answer itself stays."""
    parts = re.split(r"(?<=[.!?])\s+", text)
    kept = [p for p in parts if not _INSTRUCTION.search(p)]
    return " ".join(kept).strip(), len(kept) != len(parts)


# Phase 7 evals: one scoring varied up to 13 points between runs on the same answer, and
# the mean of two still did. Three samples, the median of each score.
SAMPLES = 3


def average(outs: Sequence[TranscriptOutput]) -> TranscriptOutput:
    """The median of each score over the samples (with two, the mean rounded half up);
    quotes, reasons and notes from the first sample. Every sample passed the checks."""
    first = outs[0]
    qs = []
    for q in first.questions:
        same = [o for o in outs for x in o.questions if x.criterion_id == q.criterion_id]
        vals = [next(x for x in o.questions if x.criterion_id == q.criterion_id) for o in same]

        def m(attr: str, v: list[QuestionScore] = vals) -> int:
            xs = sorted(getattr(x, attr) for x in v)
            if len(xs) % 2:
                return int(xs[len(xs) // 2])
            return int((xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2 + 0.5)

        qs.append(
            q.model_copy(
                update={"relevance": m("relevance"), "depth": m("depth"), "evidence": m("evidence")}
            )
        )
    return first.model_copy(
        update={
            "questions": qs,
            "injection_attempt": any(o.injection_attempt for o in outs),
        }
    )


async def score_transcript(
    client: LLMClient,
    *,
    asked: Sequence[AskedCriterion],
    turns: Sequence[tuple[str, bool]],
    candidate_id: str,
) -> LLMResult[TranscriptOutput]:
    """turns: (candidate text with the name replaced, ignore?) in order. Instruction
    sentences are removed by code first; the scorer runs SAMPLES times and the scores are
    averaged (cost and attempts summed)."""
    import asyncio

    cleaned: list[tuple[str, bool]] = []
    stripped_any = False
    for t, ignore in turns:
        c, removed = strip_instructions(t)
        stripped_any = stripped_any or removed
        cleaned.append((c, ignore))
    results = await asyncio.gather(
        *(
            _score_once(client, asked=asked, turns=cleaned, candidate_id=candidate_id)
            for _ in range(SAMPLES)
        )
    )
    out = average([r.output for r in results])
    if stripped_any:
        out = out.model_copy(update={"injection_attempt": True})
    r0 = results[0]
    return LLMResult(
        output=out,
        prompt_id=r0.prompt_id,
        prompt_version=r0.prompt_version,
        model=r0.model,
        input_tokens=sum(r.input_tokens for r in results),
        output_tokens=sum(r.output_tokens for r in results),
        cost_usd=round(sum(r.cost_usd for r in results), 8),
        latency_ms=max(r.latency_ms for r in results),
        attempts=sum(r.attempts for r in results),
    )


async def _score_once(
    client: LLMClient,
    *,
    asked: Sequence[AskedCriterion],
    turns: Sequence[tuple[str, bool]],
    candidate_id: str,
) -> LLMResult[TranscriptOutput]:
    numbered = "\n".join(
        f"[{i}]{' (ignore)' if ignore else ''} {t}" for i, (t, ignore) in enumerate(turns, 1)
    )
    usable = [t for t, ignore in turns if not ignore]
    reqs = [{"criterion_id": a.id, "requirement": a.text, "asked": a.question} for a in asked]
    return await client.run(
        prompt=PROMPT,
        tier=ModelTier.JUDGEMENT,
        output_schema=TranscriptOutput,
        instructions="Requirements asked about on the call (score each once):\n"
        + json.dumps(reqs, ensure_ascii=False, indent=1),
        untrusted={"candidate_turns": numbered or "(no answers)"},
        candidate_id=candidate_id,
        check=lambda out: check_output(out, asked, usable),
        effort=EFFORT,
        trace_fields={"agent": "transcript_scorer", "questions": len(asked)},
        trace_output=False,
    )
