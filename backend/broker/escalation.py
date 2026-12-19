"""Rule-based escalation signals: labelled heuristics, never a verdict on correctness.

A signal says "this local answer looks weak in a way a rule can see" — the model
refused, stopped at its token limit, looped, or returned far less than the task
needs. A confident but wrong answer raises no signal; nothing here claims to
detect that. Every signal that fires is shown to the user as the reason for an
escalation, so the rules stay inspectable.

Only the masked answer and request shape are read; nothing is stored.
"""

from __future__ import annotations

import re
from collections import Counter

from backend.api.schemas import EscalationSignal
from backend.broker.validators import ResponseConstraints
from backend.contracts import TaskCategory

# Prompts this long strain a small model's context and attention. Summarise and
# extract are long-input by nature, so length alone never escalates them.
LONG_PROMPT_CHARS = 5000
LONG_INPUT_TASKS = frozenset({TaskCategory.SUMMARISE, TaskCategory.EXTRACT})
# Medium-length prompts stay local but must get a fuller answer.
MEDIUM_PROMPT_CHARS = 2000

_REFUSAL = re.compile(
    r"\b(?:i\s+(?:do\s+not|don'?t)\s+know"
    r"|i'?m\s+not\s+sure|i\s+am\s+not\s+sure"
    r"|i\s+(?:cannot|can'?t)\s+(?:help|answer|provide|assist|determine|do\s+that)"
    r"|i'?m\s+unable\s+to|i\s+am\s+unable\s+to"
    r"|as\s+an\s+ai\b)",
    re.IGNORECASE,
)
# Only the opening counts: "I'm not sure" deep inside a full answer is a hedge,
# not a refusal.
_REFUSAL_WINDOW = 200
_SENTENCE = re.compile(r"[^.!?\n]+")
_WANTS_CODE = re.compile(
    r"\b(?:write|implement|create|generate|fix|refactor|rewrite|convert)\b"
    r"[^.?!\n]{0,80}\b(?:code|function|script|program|class|method|query|regex|snippet)\b",
    re.IGNORECASE,
)
_CODE_LINE = re.compile(r"[(){};=]|^\s*(?:def|class|function|return|import|SELECT)\b", re.I)


def is_long_prompt(prompt: str, task: TaskCategory) -> bool:
    return task not in LONG_INPUT_TASKS and len(prompt) >= LONG_PROMPT_CHARS


def _min_words(task: TaskCategory, prompt_chars: int) -> int:
    if task == TaskCategory.SUMMARISE:
        return 40 if prompt_chars >= MEDIUM_PROMPT_CHARS else 12
    if task == TaskCategory.REASON:
        return 25 if prompt_chars >= MEDIUM_PROMPT_CHARS else 0
    if task in {TaskCategory.QA, TaskCategory.CODE}:
        return 15 if prompt_chars >= MEDIUM_PROMPT_CHARS else 0
    return 0


def _repeats(answer: str) -> bool:
    sentences = [
        " ".join(part.lower().split())
        for part in _SENTENCE.findall(answer)
        if len(part.strip()) >= 20
    ]
    return bool(sentences) and Counter(sentences).most_common(1)[0][1] >= 3


def _has_code(answer: str) -> bool:
    if "```" in answer:
        return True
    return sum(1 for line in answer.splitlines() if _CODE_LINE.search(line)) >= 2


def assess_answer(
    answer: str,
    *,
    task: TaskCategory,
    constraints: ResponseConstraints,
    prompt: str,
    truncated: bool,
) -> tuple[EscalationSignal, ...]:
    """Signals raised by one local answer, in a fixed order; empty means none fired."""
    prompt_chars = len(prompt)
    signals: list[EscalationSignal] = []
    text = answer.strip()
    if truncated or text.count("```") % 2 == 1:
        signals.append(EscalationSignal.CUT_OFF)
    if _REFUSAL.search(text[:_REFUSAL_WINDOW]):
        signals.append(EscalationSignal.REFUSAL)
    if _repeats(text):
        signals.append(EscalationSignal.REPETITION)
    # Labels, JSON and bullet shapes are legitimately short; the format check owns them.
    if constraints == ResponseConstraints():
        # Only a request to write code needs code back; "what is a closure" does not.
        if task == TaskCategory.CODE and _WANTS_CODE.search(prompt) and not _has_code(text):
            signals.append(EscalationSignal.MISSING_CODE)
        elif len(text.split()) < _min_words(task, prompt_chars):
            signals.append(EscalationSignal.TOO_SHORT)
    return tuple(signals)
