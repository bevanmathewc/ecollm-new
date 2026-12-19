"""Rule-based escalation, cloud time reserve and fenced JSON. Offline, mock providers only."""

from __future__ import annotations

import asyncio
from typing import Literal
from uuid import UUID

import pytest
from pydantic import ValidationError

from backend.api.schemas import (
    ApprovalRequest,
    ApprovalRequiredResponse,
    CancelledResponse,
    ChatRequest,
    ChatResponse,
    ErrorResponse,
    EscalationSignal,
)
from backend.broker.escalation import LONG_PROMPT_CHARS, assess_answer, is_long_prompt
from backend.broker.orchestrator import build_mock_broker
from backend.broker.policy_gate import PolicyGate
from backend.broker.validators import (
    ResponseConstraints,
    ResponseFormat,
    unwrap_json_fence,
    validate_response,
)
from backend.config.loader import ComputeBudgets, PolicyConfig
from backend.contracts import ErrorCode, ExecutionMode, TaskCategory
from backend.providers.mock import MockModel

PLAIN = ResponseConstraints()


def _assess(answer: str, task: TaskCategory = TaskCategory.QA, **kwargs: object) -> set[str]:
    signals = assess_answer(
        answer,
        task=task,
        constraints=kwargs.get("constraints", PLAIN),  # type: ignore[arg-type]
        prompt=str(kwargs.get("prompt", "Synthetic question?")),
        truncated=bool(kwargs.get("truncated", False)),
    )
    return {signal.value for signal in signals}


def test_clean_answers_raise_no_signal() -> None:
    assert _assess("Paris is the capital of France.") == set()
    assert _assess("42") == set()
    # A hedge deep inside a full answer is not a refusal.
    long_answer = (
        " ".join(f"Synthetic explanation point number {n}." for n in range(12))
        + " I'm not sure this matters."
    )
    assert _assess(long_answer) == set()
    # Explaining a concept does not require code.
    assert (
        _assess("A closure keeps its scope.", TaskCategory.CODE, prompt="What is a closure?")
        == set()
    )


@pytest.mark.parametrize(
    "answer",
    [
        "I don't know.",
        "I'm not sure about that.",
        "As an AI, I cannot say.",
        "I am unable to help.",
    ],
)
def test_refusal_is_flagged(answer: str) -> None:
    assert "refusal" in _assess(answer)


def test_cut_off_repetition_and_missing_code() -> None:
    assert "cut_off" in _assess("Partial answer", truncated=True)
    assert "cut_off" in _assess("```python\ndef synthetic():")
    looped = "This synthetic sentence repeats itself. " * 3
    assert "repetition" in _assess(looped)
    assert "missing_code" in _assess(
        "Sure, add the two numbers.", TaskCategory.CODE, prompt="Write a python function to add"
    )
    assert (
        _assess(
            "```python\ndef add(a, b):\n    return a + b\n```",
            TaskCategory.CODE,
            prompt="Write a python function to add",
        )
        == set()
    )


def test_too_short_scales_with_prompt_length() -> None:
    assert "too_short" in _assess("Short.", TaskCategory.SUMMARISE, prompt="Summarise: synthetic")
    medium = "Synthetic text. " * 200
    assert "too_short" in _assess("One line only here.", TaskCategory.QA, prompt=medium)
    assert _assess("One line only here.", TaskCategory.QA) == set()
    # Structured answers are short by design; the format check owns them.
    labels = ResponseConstraints(allowed_labels=("yes", "no"))
    assert _assess("yes", TaskCategory.CLASSIFY, constraints=labels, prompt=medium) == set()


def test_long_prompt_skips_long_input_tasks() -> None:
    prompt = "x" * LONG_PROMPT_CHARS
    assert is_long_prompt(prompt, TaskCategory.REASON)
    assert not is_long_prompt(prompt, TaskCategory.SUMMARISE)
    assert not is_long_prompt(prompt[:-1], TaskCategory.REASON)


def test_fenced_json_is_accepted_but_prose_is_not() -> None:
    spec = ResponseConstraints(response_format=ResponseFormat.JSON)
    assert unwrap_json_fence('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert validate_response('```json\n{"a": 1}\n```', spec).valid
    assert validate_response('```\n{"a": 1}\n```', spec).valid
    assert not validate_response('Sure:\n```json\n{"a": 1}\n```', spec).valid


def _broker(response: str) -> object:
    return build_mock_broker(
        model_overrides={
            "mock-general": MockModel(response=response),
            "mock-specialist": MockModel(response=response),
        }
    )


def test_weak_answer_escalates_in_auto_cloud() -> None:
    async def scenario() -> None:
        broker = _broker("I don't know.")
        outcome = await broker.chat(  # type: ignore[attr-defined]
            ChatRequest(prompt="What is a synthetic widget?", mode=ExecutionMode.AUTO_CLOUD)
        )
        assert isinstance(outcome, ChatResponse)
        assert outcome.route == "cloud" and outcome.reason == "weak_local_answer"
        assert outcome.escalation_signals == (EscalationSignal.REFUSAL,)
        # Only one local model was tried before escalating.
        counts = broker.test_call_counts  # type: ignore[attr-defined]
        assert counts.get("mock-general", 0) + counts.get("mock-specialist", 0) == 1

    asyncio.run(scenario())


def test_weak_answer_asks_first_and_stays_local_in_local_mode() -> None:
    async def scenario() -> None:
        broker = _broker("I don't know.")
        ask = await broker.chat(  # type: ignore[attr-defined]
            ChatRequest(prompt="What is a synthetic widget?", mode=ExecutionMode.ASK_BEFORE_CLOUD)
        )
        assert isinstance(ask, ApprovalRequiredResponse)
        assert ask.reason == "weak_local_answer"
        assert ask.escalation_signals == (EscalationSignal.REFUSAL,)
        assert ask.best_local_answer == "I don't know."
        local = await _broker("I don't know.").chat(  # type: ignore[attr-defined]
            ChatRequest(prompt="What is a synthetic widget?", mode=ExecutionMode.LOCAL_ONLY)
        )
        assert isinstance(local, ChatResponse) and local.route == "local"
        assert local.escalation_signals == (EscalationSignal.REFUSAL,)

    asyncio.run(scenario())


def test_long_prompt_goes_to_cloud_first_only_where_allowed() -> None:
    async def scenario() -> None:
        prompt = "Why does this synthetic system behave so? " * 130
        broker = _broker("A full synthetic answer with enough words in it to pass. " * 4)
        auto = await broker.chat(  # type: ignore[attr-defined]
            ChatRequest(prompt=prompt, mode=ExecutionMode.AUTO_CLOUD)
        )
        assert isinstance(auto, ChatResponse)
        assert auto.route == "cloud" and auto.reason == "long_prompt"
        assert auto.escalation_signals == (EscalationSignal.LONG_PROMPT,)
        counts = broker.test_call_counts  # type: ignore[attr-defined]
        assert counts.get("mock-general", 0) == counts.get("mock-specialist", 0) == 0
        local = await broker.chat(  # type: ignore[attr-defined]
            ChatRequest(prompt=prompt, mode=ExecutionMode.LOCAL_ONLY)
        )
        assert isinstance(local, ChatResponse) and local.route == "local"

    asyncio.run(scenario())


def test_slow_local_models_leave_time_for_cloud() -> None:
    async def scenario() -> None:
        budgets = ComputeBudgets(
            local_seconds=0.4,
            cloud_seconds=0.3,
            overall_seconds=0.8,
            approval_seconds=0.8,
            resume_seconds=0.8,
        )
        broker = build_mock_broker(budgets=budgets)
        local = broker.dispatcher._providers["mock-general"]

        async def stalled(*_args: object, **_kwargs: object) -> object:
            await asyncio.sleep(5)
            raise AssertionError("unreachable")

        local.generate = stalled  # type: ignore[method-assign]
        outcome = await broker.chat(
            ChatRequest(prompt="What is a synthetic widget?", mode=ExecutionMode.AUTO_CLOUD)
        )
        assert isinstance(outcome, ChatResponse)
        assert outcome.route == "cloud" and outcome.reason == "local_error"

    asyncio.run(scenario())


LOCAL_ID = UUID("f18ec088-906b-47fe-aef1-057588e2ea2d")


def test_user_escalation_skips_local_and_needs_an_escalating_mode() -> None:
    async def scenario() -> None:
        broker = build_mock_broker()
        outcome = await broker.chat(
            ChatRequest(
                prompt="What is a synthetic widget?",
                mode=ExecutionMode.AUTO_CLOUD,
                escalate_from=LOCAL_ID,
            )
        )
        assert isinstance(outcome, ChatResponse)
        assert outcome.route == "cloud" and outcome.reason == "user_requested"
        assert outcome.escalated_from == LOCAL_ID
        counts = broker.test_call_counts
        assert counts.get("mock-general", 0) == counts.get("mock-specialist", 0) == 0

    asyncio.run(scenario())
    for mode in (ExecutionMode.LOCAL_ONLY, ExecutionMode.CLOUD_ONLY):
        with pytest.raises(ValidationError):
            ChatRequest(prompt="Synthetic", mode=mode, escalate_from=LOCAL_ID)


@pytest.mark.parametrize("decision", ["approve", "decline"])
def test_user_escalation_in_ask_mode_needs_exact_approval(
    decision: Literal["approve", "decline"],
) -> None:
    async def scenario() -> None:
        broker = build_mock_broker()
        ask = await broker.chat(
            ChatRequest(
                prompt="Tell me about STU-1234-5678",
                mode=ExecutionMode.ASK_BEFORE_CLOUD,
                escalate_from=LOCAL_ID,
            )
        )
        assert isinstance(ask, ApprovalRequiredResponse)
        assert ask.reason == "user_requested" and ask.proposal_id is not None
        assert "STU-1234-5678" not in ask.sanitized_preview
        assert sum(broker.test_call_counts.values()) == 0
        approve = decision == "approve"
        done = await broker.approval(
            ask.request_id,
            ApprovalRequest(
                proposal_id=ask.proposal_id,
                decision=decision,
                sanitized_preview=ask.sanitized_preview if approve else None,
                digest=ask.digest if approve else None,
            ),
        )
        if approve:
            assert isinstance(done, ChatResponse) and done.route == "cloud"
            assert done.escalated_from == LOCAL_ID
        else:
            assert isinstance(done, CancelledResponse)
            assert sum(broker.test_call_counts.values()) == 0

    asyncio.run(scenario())


def test_user_escalation_failure_or_hard_block_never_answers_locally() -> None:
    async def scenario() -> None:
        failing = build_mock_broker(
            model_overrides={
                "mock-cloud": MockModel(
                    response="x", version="synthetic-cloud-v1", failure=ErrorCode.UNAVAILABLE
                )
            }
        )
        blocked = build_mock_broker(gate=PolicyGate(_blocking_policy()))
        for broker, code in (
            (failing, ErrorCode.UNAVAILABLE),
            (blocked, ErrorCode.POLICY_BLOCKED),
        ):
            outcome = await broker.chat(
                ChatRequest(
                    prompt="Tell me about STU-1234-5678",
                    mode=ExecutionMode.AUTO_CLOUD,
                    escalate_from=LOCAL_ID,
                )
            )
            assert isinstance(outcome, ErrorResponse) and outcome.error_code == code
            counts = broker.test_call_counts
            assert counts.get("mock-general", 0) == counts.get("mock-specialist", 0) == 0
        assert blocked.test_call_counts.get("mock-cloud", 0) == 0

    asyncio.run(scenario())


def _blocking_policy() -> PolicyConfig:
    return PolicyConfig(hard_block_entity_types=("SYNTHETIC_STUDENT_ID",))
