"""Session memory data models."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal

from pydantic import BaseModel, Field


class ConversationTurn(BaseModel):
    turn_index: int
    user_query: str
    assistant_answer: str = Field(max_length=300)
    intent: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    pipeline: Literal["rag", "rag_low_confidence", "playbook", "guardrail", "consultation_rag", "retrieval_override"] = "rag"


class SessionMemory(BaseModel):
    session_id: str
    turns: List[ConversationTurn] = []
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_updated: datetime = Field(default_factory=datetime.utcnow)

    def last_n_turns(self, n: int = 5) -> List[ConversationTurn]:
        return self.turns[-n:]
