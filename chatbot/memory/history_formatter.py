"""Format conversation history into LLM-injectable text blocks."""

from __future__ import annotations

from typing import List

from chatbot.models.memory import ConversationTurn


def format_history(turns: List[ConversationTurn]) -> str:
    """Convert turn list to clean LLM-readable history block.
    Returns empty string for empty history (no block injected into prompt).
    """
    if not turns:
        return ""
    lines = []
    for turn in turns:
        lines.append(f"User: {turn.user_query}")
        lines.append(f"Assistant: {turn.assistant_answer}")
        lines.append("")
    return "\n".join(lines).strip()
