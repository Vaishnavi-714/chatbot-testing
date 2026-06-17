"""Chat request/response data models."""

from __future__ import annotations

import logging
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

log = logging.getLogger(__name__)

PipelineType = Literal[
    "rag",
    "rag_low_confidence",
    "playbook",
    "guardrail",
    "consultation_rag",
    "retrieval_override",
]

_PIPELINE_FALLBACK: dict[str, PipelineType] = {
    "consultation_flow": "playbook",
    "empathy_flow": "guardrail",
}


class ChatRequest(BaseModel):
    session_id: Optional[str] = None
    query: str = Field(..., min_length=1, max_length=2000)
    timezone: Optional[str] = None  # IANA tz string, e.g. "America/Toronto"
    city: Optional[str] = None      # Optional city label for greeting personalisation


class PageLink(BaseModel):
    label: str
    url: str


class BotResponse(BaseModel):
    text: str
    links: List[PageLink] = []
    quick_reply_chips: List[str] = []


class ResponseMetadata(BaseModel):
    intent: str
    confidence: float
    pipeline: PipelineType
    latency_ms: int
    turn_index: int = -1
    history_turns_used: int = 0

    @field_validator("pipeline", mode="before")
    @classmethod
    def coerce_pipeline(cls, v: str) -> str:
        allowed = {"rag", "rag_low_confidence", "playbook", "guardrail", "consultation_rag", "retrieval_override"}
        if v in allowed:
            return v
        mapped = _PIPELINE_FALLBACK.get(v)
        if mapped:
            log.warning("Pipeline value %r mapped to %r for ResponseMetadata", v, mapped)
            return mapped
        log.warning("Unknown pipeline value %r; falling back to 'rag'", v)
        return "rag"


class ChatResponse(BaseModel):
    session_id: str
    response: BotResponse
    next_questions: List[str] = []
    metadata: ResponseMetadata


class SessionHistoryResponse(BaseModel):
    session_id: str
    turns: list = []
    total_turns: int = 0
