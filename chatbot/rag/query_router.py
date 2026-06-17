"""Query router — loads intent-to-route mappings from intent_labels.yaml."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

import yaml

log = logging.getLogger(__name__)

_route_map_cache: Optional[dict] = None

_PLAYBOOK_FALLBACK = frozenset({
    "greeting", "general_help", "farewell", "contact_request",
    "consultation_request", "bot_personal_question", "thanks",
})
_GUARDRAIL_FALLBACK = frozenset({
    "out_of_scope", "emotional_distress", "confused_input",
    "medical_or_personal_distress",
})
_CONSULTATION_FALLBACK = frozenset({"high_intent_business_consultation"})
_EMPATHY_FALLBACK = frozenset({"frustration_or_negative_feedback"})


def _load_route_map() -> dict:
    global _route_map_cache
    if _route_map_cache is not None:
        return _route_map_cache
    path_env = os.getenv("INTENT_LABELS_PATH", "")
    path = Path(path_env) if path_env else Path(__file__).parent.parent.parent / "config" / "intent_labels.yaml"
    try:
        if path.exists():
            with open(path) as f:
                data = yaml.safe_load(f) or {}
            _route_map_cache = {
                i["id"]: i.get("route", "rag")
                for i in data.get("intents", [])
                if "id" in i
            }
            return _route_map_cache
    except Exception as e:
        log.warning("Failed to load intent_labels.yaml for routing: %s — using fallback", e)
    _route_map_cache = {}
    return _route_map_cache


def get_route(intent: str, confidence: float, confidence_threshold: float) -> str:
    """Return the routing decision for the given intent and confidence.

    Possible return values:
      'playbook'                — static playbook response
      'guardrail'               — hard guardrail (intent is inherently off-topic/unsafe)
      'guardrail_low_confidence'— soft guardrail (intent may be valid but classifier
                                  is uncertain); caller may probe retrieval first
      'rag'                     — full RAG pipeline
      'consultation_flow'       — hybrid RAG + CTA
      'empathy_flow'            — empathy response
    """
    route_map = _load_route_map()

    if route_map:
        route = route_map.get(intent)
        if route == "guardrail":
            return "guardrail"          # hard guardrail — intent explicitly blocked
        if route in ("playbook", "consultation_flow", "empathy_flow"):
            return route
        if route == "rag":
            if confidence < confidence_threshold:
                return "guardrail_low_confidence"   # soft: low confidence on a RAG intent
            return "rag"
        # Unknown intent not in YAML registry — confidence gate only
        if confidence < confidence_threshold:
            return "guardrail_low_confidence"       # soft: unknown + low confidence
        return "rag"

    # Fallback to hardcoded sets when YAML is unavailable
    if intent in _PLAYBOOK_FALLBACK:
        return "playbook"
    if intent in _GUARDRAIL_FALLBACK:
        return "guardrail"
    if intent in _CONSULTATION_FALLBACK:
        return "consultation_flow"
    if intent in _EMPATHY_FALLBACK:
        return "empathy_flow"
    if confidence < confidence_threshold:
        return "guardrail_low_confidence"
    return "rag"
