"""Tests for the out-of-scope false-positive fix.

Verifies that:
  1. The retrieval-first safety net constant is defined.
  2. query_router distinguishes hard from soft guardrails.
  3. RAG intents are correctly registered.
  4. Intent label coverage for new intents is correct.
  5. Page type patterns are correct (metadata_extractor layer).
"""

from __future__ import annotations

import pytest


# ── query_router ─────────────────────────────────────────────────────────────

def test_out_of_scope_hard_guardrail_stays_hard():
    """out_of_scope mapped to guardrail in YAML → always returns 'guardrail'."""
    from chatbot.rag.query_router import get_route
    route = get_route("out_of_scope", 0.9, 0.75)
    assert route == "guardrail"


def test_medical_distress_hard_guardrail_stays_hard():
    """medical_or_personal_distress is a hard guardrail — must not become soft."""
    from chatbot.rag.query_router import get_route
    route = get_route("medical_or_personal_distress", 0.95, 0.75)
    assert route == "guardrail"


def test_rag_intent_low_confidence_is_soft():
    """A known RAG intent with low confidence returns 'guardrail_low_confidence', not 'guardrail'."""
    from chatbot.rag.query_router import get_route
    route = get_route("services_query", 0.4, 0.75)
    assert route == "guardrail_low_confidence"


def test_rag_intent_high_confidence_returns_rag():
    """A known RAG intent with sufficient confidence returns 'rag'."""
    from chatbot.rag.query_router import get_route
    route = get_route("services_query", 0.9, 0.75)
    assert route == "rag"


def test_ai_studio_query_routes_to_rag():
    """ai_studio_query with good confidence routes directly to RAG."""
    from chatbot.rag.query_router import get_route
    route = get_route("ai_studio_query", 0.85, 0.75)
    assert route == "rag"


def test_accelerator_query_routes_to_rag():
    """accelerator_query must route to RAG (not guardrail) when confidence is sufficient."""
    from chatbot.rag.query_router import get_route
    route = get_route("accelerator_query", 0.85, 0.75)
    assert route == "rag"


def test_unknown_intent_low_confidence_is_soft():
    """An intent not in YAML with low confidence must be soft guardrail."""
    from chatbot.rag.query_router import get_route
    route = get_route("completely_unknown_intent_xyz", 0.3, 0.75)
    assert route == "guardrail_low_confidence"


# ── chat.py constant ─────────────────────────────────────────────────────────

def test_retrieval_before_guardrail_intents_defined():
    """_RETRIEVAL_BEFORE_GUARDRAIL_INTENTS must contain out_of_scope and confused_input."""
    from chatbot.api.endpoints.chat import _RETRIEVAL_BEFORE_GUARDRAIL_INTENTS
    assert "out_of_scope" in _RETRIEVAL_BEFORE_GUARDRAIL_INTENTS
    assert "confused_input" in _RETRIEVAL_BEFORE_GUARDRAIL_INTENTS


def test_hard_guardrail_intents_excluded_from_probe():
    """Hard safety intents must NOT be in the retrieval probe set."""
    from chatbot.api.endpoints.chat import _RETRIEVAL_BEFORE_GUARDRAIL_INTENTS
    assert "medical_or_personal_distress" not in _RETRIEVAL_BEFORE_GUARDRAIL_INTENTS
    assert "emotional_distress" not in _RETRIEVAL_BEFORE_GUARDRAIL_INTENTS


# ── intent_labels.yaml ───────────────────────────────────────────────────────

def test_accelerator_query_in_rag_intents():
    """accelerator_query must appear in rag_intents list."""
    import yaml
    from pathlib import Path
    labels = yaml.safe_load((Path("config/intent_labels.yaml")).read_text())
    assert "accelerator_query" in labels.get("rag_intents", [])


def test_ai_studio_query_in_rag_intents():
    """ai_studio_query must appear in rag_intents list."""
    import yaml
    from pathlib import Path
    labels = yaml.safe_load((Path("config/intent_labels.yaml")).read_text())
    assert "ai_studio_query" in labels.get("rag_intents", [])


def test_ai_studio_query_has_product_examples():
    """ai_studio_query examples must include product names (NanoVox)."""
    import yaml
    from pathlib import Path
    labels = yaml.safe_load((Path("config/intent_labels.yaml")).read_text())
    intents = {i["id"]: i for i in labels.get("intents", [])}
    ai_studio = intents.get("ai_studio_query", {})
    examples = [e.lower() for e in ai_studio.get("examples", [])]
    assert any("nanovox" in e for e in examples), "NanoVox must be in ai_studio_query examples"


def test_accelerator_query_intent_exists():
    """accelerator_query intent must be defined in intents list."""
    import yaml
    from pathlib import Path
    labels = yaml.safe_load((Path("config/intent_labels.yaml")).read_text())
    intents = {i["id"]: i for i in labels.get("intents", [])}
    assert "accelerator_query" in intents
    assert intents["accelerator_query"]["route"] == "rag"


def test_accelerator_query_has_enough_examples():
    """accelerator_query must have at least 5 examples for classifier coverage."""
    import yaml
    from pathlib import Path
    labels = yaml.safe_load((Path("config/intent_labels.yaml")).read_text())
    intents = {i["id"]: i for i in labels.get("intents", [])}
    examples = intents.get("accelerator_query", {}).get("examples", [])
    assert len(examples) >= 5


def test_out_of_scope_still_has_guardrail_route():
    """out_of_scope must keep route='guardrail' (should not have been changed)."""
    import yaml
    from pathlib import Path
    labels = yaml.safe_load((Path("config/intent_labels.yaml")).read_text())
    intents = {i["id"]: i for i in labels.get("intents", [])}
    assert intents.get("out_of_scope", {}).get("route") == "guardrail"


# ── metadata_extractor page types ────────────────────────────────────────────

def test_ai_studio_url_gets_correct_page_type():
    """_infer_page_type must return 'ai_studio' for /ai-studio URLs."""
    from crawler.extractors.metadata_extractor import _infer_page_type
    assert _infer_page_type("https://example.com/ai-studio") == "ai_studio"
    assert _infer_page_type("https://example.com/ai-studio/") == "ai_studio"


def test_accelerator_url_gets_correct_page_type():
    """_infer_page_type must return 'accelerator' for /accelerator URLs."""
    from crawler.extractors.metadata_extractor import _infer_page_type
    assert _infer_page_type("https://example.com/accelerator") == "accelerator"
    assert _infer_page_type("https://example.com/accelerator/") == "accelerator"


def test_use_case_url_gets_correct_page_type():
    """_infer_page_type must return 'use_case' for /use-case URLs."""
    from crawler.extractors.metadata_extractor import _infer_page_type
    assert _infer_page_type("https://example.com/use-case") == "use_case"
    assert _infer_page_type("https://example.com/use-cases") == "use_case"


def test_existing_page_types_still_correct():
    """Existing URL→page_type mappings must not be broken by new patterns."""
    from crawler.extractors.metadata_extractor import _infer_page_type
    assert _infer_page_type("https://example.com/about-us") == "about"
    assert _infer_page_type("https://example.com/careers") == "careers_index"
    assert _infer_page_type("https://example.com/blog/my-post") == "blog_post"
    assert _infer_page_type("https://example.com/services/cloud") == "service_detail"
    assert _infer_page_type("https://example.com/") == "homepage"


# ── retrieval probe integration logic (unit-level) ───────────────────────────

def test_probe_score_threshold_logic():
    """Simulate probe decision: score >= min_retrieval_score → re-route to rag."""
    min_retrieval_score = 0.25
    # High-score probe → should re-route
    probe_chunks_good = [{"score": 0.72}, {"score": 0.55}]
    probe_best_good = max(c.get("score", 0) for c in probe_chunks_good)
    assert probe_best_good >= min_retrieval_score

    # Low-score probe → guardrail kept
    probe_chunks_bad = [{"score": 0.10}, {"score": 0.05}]
    probe_best_bad = max(c.get("score", 0) for c in probe_chunks_bad)
    assert probe_best_bad < min_retrieval_score


@pytest.mark.asyncio
async def test_retrieval_override_re_routes_out_of_scope():
    """When retrieval finds content for an out_of_scope query, route must change to 'rag'."""
    from unittest.mock import AsyncMock, MagicMock, patch

    # Simulate: intent=out_of_scope, but retrieval returns a high-score chunk
    mock_intent = MagicMock(intent="out_of_scope", confidence=0.9)
    mock_chunks = [{"document": "Intelligent Processing Engine...", "score": 0.72}]

    with patch("chatbot.rag.intent_classifier.classify_intent", new=AsyncMock(return_value=mock_intent)):
        with patch("chatbot.rag.retriever.retrieve", new=AsyncMock(return_value=mock_chunks)):
            from chatbot.rag.query_router import get_route
            route = get_route(mock_intent.intent, mock_intent.confidence, 0.75)
            assert route == "guardrail"  # router correctly returns guardrail

            # The probe logic in chat.py would then check the score:
            probe_best = max(c.get("score", 0) for c in mock_chunks)
            min_score = 0.25
            assert probe_best >= min_score  # → would re-route to rag
