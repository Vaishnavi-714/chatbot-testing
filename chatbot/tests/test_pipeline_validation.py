"""Tests for ResponseMetadata pipeline validation and chat endpoint pipeline assignments."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from chatbot.models.chat import BotResponse, ChatResponse, ResponseMetadata


def _metadata(pipeline: str) -> ResponseMetadata:
    return ResponseMetadata(
        intent="services_query",
        confidence=0.9,
        pipeline=pipeline,  # type: ignore[arg-type]
        latency_ms=100,
        turn_index=0,
        history_turns_used=0,
    )


def _response(pipeline: str) -> ChatResponse:
    return ChatResponse(
        session_id="test-session",
        response=BotResponse(text="hello"),
        next_questions=[],
        metadata=_metadata(pipeline),
    )


# --- Allowed pipeline values ---

@pytest.mark.parametrize("pipeline", ["rag", "playbook", "guardrail", "consultation_rag", "rag_low_confidence"])
def test_valid_pipeline_values_accepted(pipeline):
    meta = _metadata(pipeline)
    assert meta.pipeline == pipeline


# --- Legacy/internal values that must be coerced, not raise ---

def test_consultation_flow_coerced_to_playbook():
    meta = _metadata("consultation_flow")
    assert meta.pipeline == "playbook"


def test_empathy_flow_coerced_to_guardrail():
    meta = _metadata("empathy_flow")
    assert meta.pipeline == "guardrail"


def test_unknown_pipeline_coerced_to_rag():
    meta = _metadata("some_future_pipeline")
    assert meta.pipeline == "rag"


# --- The specific 500 regression case ---

def test_consultation_rag_does_not_raise():
    """Regression: passing 'consultation_rag' must not produce a ValidationError."""
    try:
        resp = _response("consultation_rag")
    except ValidationError as exc:
        pytest.fail(f"ValidationError raised for 'consultation_rag': {exc}")
    assert resp.metadata.pipeline == "consultation_rag"


def test_rag_low_confidence_does_not_raise():
    try:
        resp = _response("rag_low_confidence")
    except ValidationError as exc:
        pytest.fail(f"ValidationError raised for 'rag_low_confidence': {exc}")
    assert resp.metadata.pipeline == "rag_low_confidence"


# --- ChatResponse round-trip serialisation ---

@pytest.mark.parametrize("pipeline", ["rag", "playbook", "guardrail", "consultation_rag", "rag_low_confidence"])
def test_chat_response_serialises(pipeline):
    resp = _response(pipeline)
    data = resp.model_dump()
    assert data["metadata"]["pipeline"] == pipeline
