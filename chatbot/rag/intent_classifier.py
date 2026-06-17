"""Intent classifier — dynamically loads labels and examples from intent_labels.yaml."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from pathlib import Path
from typing import Any, List, Optional
import asyncio

import yaml

from chatbot.config import LLMConfig
from chatbot.models.intent import IntentResult
from chatbot.rag import llm_client
from chatbot.utils.helpers import extract_json_from_text

log = logging.getLogger(__name__)

_FALLBACK_LABELS = [
    "greeting", "general_help", "services_query", "ai_capabilities",
    "industries_query", "case_studies", "leadership_query", "careers_query",
    "contact_request", "consultation_request", "out_of_scope",
    "emotional_distress", "confused_input", "farewell", "blog_query",
    "mission_vision", "company_info", "high_intent_business_consultation",
    "medical_or_personal_distress", "frustration_or_negative_feedback",
    "bot_personal_question", "thanks",
]

_intent_registry_cache: Optional[dict] = None
_intent_examples_index: Optional[list[dict]] = None
_intent_examples_lock = asyncio.Lock()
_intent_result_cache: dict[str, tuple[float, IntentResult]] = {}


def _normalize_query(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _load_intent_registry() -> dict:
    global _intent_registry_cache
    if _intent_registry_cache is not None:
        return _intent_registry_cache
    path_env = os.getenv("INTENT_LABELS_PATH", "")
    path = Path(path_env) if path_env else Path(__file__).parent.parent.parent / "config" / "intent_labels.yaml"
    try:
        if path.exists():
            with open(path) as f:
                _intent_registry_cache = yaml.safe_load(f) or {}
            return _intent_registry_cache
    except Exception as e:
        log.warning("Failed to load intent_labels.yaml: %s — using fallback labels", e)
    _intent_registry_cache = {}
    return _intent_registry_cache


def _get_intent_labels() -> List[str]:
    registry = _load_intent_registry()
    intents = registry.get("intents", [])
    if intents:
        return [i["id"] for i in intents if "id" in i]
    return _FALLBACK_LABELS


def _build_few_shot_examples() -> str:
    registry = _load_intent_registry()
    intents = registry.get("intents", [])
    if not intents:
        return _FALLBACK_FEW_SHOT

    lines = ["Examples:"]
    for intent in intents:
        intent_id = intent.get("id", "")
        for example in intent.get("examples", [])[:5]:
            lines.append(f'- "{example}" → {intent_id}')
    return "\n".join(lines)


def _get_intent_examples() -> list[tuple[str, str]]:
    registry = _load_intent_registry()
    examples: list[tuple[str, str]] = []
    for intent in registry.get("intents", []):
        intent_id = intent.get("id")
        if not intent_id:
            continue
        for example in intent.get("examples", []):
            example_text = str(example).strip()
            if example_text:
                examples.append((intent_id, example_text))

    if examples:
        return examples

    fallback: list[tuple[str, str]] = []
    for line in _FALLBACK_FEW_SHOT.splitlines():
        if "→" not in line:
            continue
        left, right = line.split("→", 1)
        example_text = left.strip().lstrip("-").strip().strip('"')
        intent_id = right.strip()
        if example_text and intent_id:
            fallback.append((intent_id, example_text))
    return fallback


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    # Embeddings are already L2-normalized in the app embedder, but this keeps
    # tests and alternate embedders correct.
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


async def _ensure_intent_examples_index(embedder: Any) -> list[dict]:
    global _intent_examples_index
    if _intent_examples_index is not None:
        return _intent_examples_index

    async with _intent_examples_lock:
        if _intent_examples_index is not None:
            return _intent_examples_index

        examples = _get_intent_examples()
        texts = [text for _, text in examples]
        start = time.monotonic()
        vectors = await embedder.embed_batch(texts)
        _intent_examples_index = [
            {"intent": intent, "text": text, "vector": vector}
            for (intent, text), vector in zip(examples, vectors)
            if vector
        ]
        log.info(
            "Intent embedding index loaded: %d examples in %dms",
            len(_intent_examples_index),
            int((time.monotonic() - start) * 1000),
        )
        return _intent_examples_index


async def _classify_with_embeddings(query: str, embedder: Any) -> Optional[IntentResult]:
    index = await _ensure_intent_examples_index(embedder)
    if not index:
        return None

    query_vector = await embedder.embed(query)
    if not query_vector:
        return None

    best_intent = "general_help"
    best_score = -1.0
    best_example = ""
    for row in index:
        score = _cosine(query_vector, row["vector"])
        if score > best_score:
            best_score = score
            best_intent = row["intent"]
            best_example = row["text"]

    confidence = max(0.0, min(1.0, best_score))
    return IntentResult(
        intent=best_intent,
        confidence=confidence,
        raw_response=json.dumps(
            {
                "classifier": "embedding_similarity",
                "matched_example": best_example,
                "similarity": confidence,
            }
        ),
    )


_FALLBACK_FEW_SHOT = """Examples:
- "who is the CEO" → leadership_query
- "who leads the company" → leadership_query
- "tell me about the leadership team" → leadership_query
- "who are the founders" → leadership_query
- "what does the COO do" → leadership_query
- "what is the mission of Technossus" → mission_vision
- "what is Technossus's vision" → mission_vision
- "where is Technossus headquartered" → company_info
- "what is the address of Technossus" → company_info
- "what is Technossus" → company_info
- "what services do you offer" → services_query
- "do you work in healthcare" → industries_query
- "show me case studies" → case_studies
- "I want to talk to someone" → contact_request
- "do you have a blog" → blog_query
- "show me your blog posts" → blog_query
- "can Technossus help me create a project" → high_intent_business_consultation
- "I want to build a solution with Technossus" → high_intent_business_consultation
- "I am sick" → medical_or_personal_distress
- "I feel unwell" → medical_or_personal_distress
- "I am having a bad day" → emotional_distress
- "your answers are wrong" → frustration_or_negative_feedback
- "this chatbot is useless" → frustration_or_negative_feedback
- "are you an AI" → bot_personal_question
- "thank you" → thanks
- "tell me a joke" → out_of_scope
- "what is the weather" → out_of_scope"""


INTENT_LABELS = _get_intent_labels()


async def _classify_intent_with_llm(
    query: str,
    config: LLMConfig,
    history_block: str = "",
) -> IntentResult:
    """Classify intent using the configured LLM. Injects history for follow-up resolution."""
    history_section = ""
    if history_block:
        history_section = f"""
CONVERSATION HISTORY (use to resolve follow-up queries and pronoun references):
{history_block}

If the user message is a follow-up or uses pronouns like "that", "it", "there", "those",
use the history to determine what they are referring to, then classify the full resolved intent.
"""

    few_shot = _build_few_shot_examples()
    labels = _get_intent_labels()

    prompt = f"""{few_shot}
{history_section}
Classify the following user message into exactly one of these intents:
{', '.join(labels)}

Return ONLY a JSON object with no other text: {{"intent": "<label>", "confidence": <0.0-1.0>}}

User message: "{query}"
"""
    start = time.monotonic()
    try:
        raw = await llm_client.chat(
            messages=[{"role": "user", "content": prompt}],
            config=config,
            temperature=0.1,
            max_tokens=80,
        )
        log.debug("Intent classification took %dms", int((time.monotonic() - start) * 1000))

        json_str = extract_json_from_text(raw)
        data = json.loads(json_str)
        intent = data.get("intent", "general_help")
        confidence = float(data.get("confidence", 0.5))

        if intent not in labels:
            log.debug("LLM returned unknown intent '%s', defaulting to general_help", intent)
            intent = "general_help"

        return IntentResult(intent=intent, confidence=confidence, raw_response=raw)

    except Exception as e:
        log.warning("Intent classification failed: %s. Defaulting to general_help.", e)
        return IntentResult(intent="general_help", confidence=0.5, raw_response="")


async def classify_intent(
    query: str,
    config: LLMConfig,
    history_block: str = "",
    embedder: Any = None,
    similarity_threshold: float = 0.78,
    cache_ttl_seconds: int = 60,
) -> IntentResult:
    """Classify intent with embedding similarity first, LLM fallback second.

    The hot path avoids an LLM request by comparing the query to examples from
    intent_labels.yaml. Low-confidence or unavailable embeddings use the prior
    LLM classifier to preserve nuanced follow-up behavior.
    """
    cache_key = _normalize_query(query)
    now = time.monotonic()
    if cache_ttl_seconds > 0:
        cached = _intent_result_cache.get(cache_key)
        if cached and now - cached[0] <= cache_ttl_seconds:
            log.info("Intent classifier cache hit: query=%r intent=%s", query[:80], cached[1].intent)
            return cached[1]

    result: Optional[IntentResult] = None
    if embedder is not None:
        try:
            result = await _classify_with_embeddings(query, embedder)
        except Exception as exc:
            log.warning("Embedding intent classifier failed: %s — falling back to LLM", exc)

    if result is not None and result.confidence >= similarity_threshold:
        log.debug(
            "Embedding intent classifier accepted: intent=%s confidence=%.3f query=%r",
            result.intent, result.confidence, query[:80],
        )
    else:
        if result is None:
            log.info("Intent classifier falling back to LLM: no embedding result query=%r", query[:80])
        else:
            log.info(
                "Intent classifier falling back to LLM: embedding confidence %.3f < %.3f "
                "intent=%s query=%r",
                result.confidence, similarity_threshold, result.intent, query[:80],
            )
        result = await _classify_intent_with_llm(query, config, history_block)

    # Keep this tiny and process-local; query normalization gives repeated
    # requests a 60s fast path without adding Redis latency.
    if cache_ttl_seconds > 0:
        _intent_result_cache[cache_key] = (now, result)
        expired = [
            key for key, (ts, _) in _intent_result_cache.items()
            if now - ts > cache_ttl_seconds
        ]
        for key in expired:
            _intent_result_cache.pop(key, None)
    return result
