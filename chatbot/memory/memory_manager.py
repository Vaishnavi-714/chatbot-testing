"""Session memory manager — load, save, and maintain 5-turn sliding window."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import List

from chatbot.memory.session_store import SessionStore
from chatbot.models.memory import ConversationTurn

log = logging.getLogger(__name__)


class MemoryManager:
    def __init__(self, store: SessionStore, max_turns: int = 5, answer_max_chars: int = 300):
        self.store = store
        self.max_turns = max_turns
        self.answer_max_chars = answer_max_chars

    async def load_history(self, session_id: str) -> List[ConversationTurn]:
        """Load last N turns for a session. Returns empty list on any error."""
        try:
            turns = await self.store.get(session_id)
            return (turns or [])[-self.max_turns:]
        except Exception as e:
            log.warning("memory_load_failed", extra={"session_id": session_id, "error": str(e)})
            return []

    async def save_turn(
        self,
        session_id: str,
        user_query: str,
        assistant_answer: str,
        intent: str,
        pipeline: str,
    ) -> int:
        """Append a new turn to session history. Returns turn_index or -1 on error."""
        try:
            turns = await self.store.get(session_id) or []
            turn_index = len(turns) + 1
            turns.append(ConversationTurn(
                turn_index=turn_index,
                user_query=user_query,
                assistant_answer=assistant_answer[:self.answer_max_chars],
                intent=intent,
                timestamp=datetime.utcnow(),
                pipeline=pipeline,
            ))
            if len(turns) > self.max_turns:
                turns = turns[-self.max_turns:]
            await self.store.set(session_id, turns)
            return turn_index
        except Exception as e:
            log.error("memory_save_failed", extra={"session_id": session_id, "error": str(e)})
            return -1

    async def clear_session(self, session_id: str) -> None:
        try:
            await self.store.delete(session_id)
        except Exception as e:
            log.warning(f"Failed to clear session {session_id}: {e}")
