"""Guardrails engine — scope checking, hallucination prevention, injection detection."""

from __future__ import annotations

import logging

from chatbot.config import GuardrailsConfig
from chatbot.models.chat import BotResponse
from chatbot.conversation.response_playbook import get_guardrail_response

log = logging.getLogger(__name__)

# Soft guardrail intents: LLM generates a contextual response using the generation_rule.
# Hard guardrail intents (confused_input, low_confidence, low_retrieval, hallucination_risk)
# stay static — no query context worth referencing, or generation would be counterproductive.
DYNAMIC_GUARDRAIL_INTENTS: frozenset[str] = frozenset({
    "medical_or_personal_distress",
    "emotional_distress",
    "out_of_scope",
    "frustration_or_negative_feedback",
})


def is_in_scope(intent: str, confidence: float, config: GuardrailsConfig) -> bool:
    if intent in config.out_of_scope_intents:
        return False
    if confidence < config.confidence_threshold:
        return False
    return True


def sanitize_input(query: str, config: GuardrailsConfig) -> str:
    for pattern in config.prompt_injection_patterns:
        if pattern.lower() in query.lower():
            log.warning("Potential prompt injection detected in query")
            return "[query removed — disallowed content detected]"
    return query[:config.max_input_length]


def verify_answer_has_source(chunks: list, min_score: float = 0.60) -> bool:
    if not chunks:
        return False
    for chunk in chunks:
        score = chunk.get("score", 0)
        if score > min_score:
            return True
    return False


def get_response(guardrail_key: str) -> BotResponse:
    return get_guardrail_response(guardrail_key)
