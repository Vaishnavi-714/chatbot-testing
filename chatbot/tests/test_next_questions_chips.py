"""Unit tests for next_questions / quick_reply_chips separation and deduplication."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from chatbot.api.endpoints.chat import _dedup_against_chips, _filter_answerable
from chatbot.conversation.response_playbook import get_contextual_chips
from chatbot.rag.next_question_gen import (
    _generate_intent_fallback_questions,
    _is_deflection_answer,
    generate_next_questions,
)


# ---------------------------------------------------------------------------
# get_contextual_chips — must never fall back to fallback_next_questions pool
# ---------------------------------------------------------------------------

def test_chips_never_from_fallback_pool():
    """Intents without a playbook chips entry return [] — not fallback_next_questions.default."""
    fallback_defaults = [
        "What specific topic can I help you explore?",
        "What industry or service area interests you most?",
        "Would you like to see examples of the company's work?",
    ]
    # 'leadership_query' now has chips configured; test a hypothetical unknown intent
    result = get_contextual_chips("unknown_intent_xyz")
    assert result == []
    for item in fallback_defaults:
        assert item not in result


def test_leadership_chips_are_short_labels():
    chips = get_contextual_chips("leadership_query")
    assert len(chips) > 0
    # Chips should be short action labels, not full question sentences
    for chip in chips:
        assert len(chip) < 60, f"Chip too long to be an action label: {chip!r}"
        assert "?" not in chip, f"Chip should not be a question: {chip!r}"


def test_industries_chips_configured():
    chips = get_contextual_chips("industries_query")
    assert len(chips) > 0


def test_company_info_chips_configured():
    chips = get_contextual_chips("company_info")
    assert len(chips) > 0


# ---------------------------------------------------------------------------
# _dedup_against_chips
# ---------------------------------------------------------------------------

def test_dedup_removes_exact_overlap():
    next_qs = ["Tell me about AI", "View Case Studies", "Our Services"]
    chips = ["View Case Studies", "Contact Us"]
    result = _dedup_against_chips(next_qs, chips)
    assert "View Case Studies" not in result
    assert "Tell me about AI" in result


def test_dedup_case_insensitive():
    next_qs = ["view case studies", "Our Services"]
    chips = ["View Case Studies"]
    result = _dedup_against_chips(next_qs, chips)
    assert "view case studies" not in result
    assert "Our Services" in result


def test_dedup_no_overlap_unchanged():
    next_qs = ["What AI services does the company offer?", "Tell me about the healthcare industry."]
    chips = ["Case Studies", "Contact Us"]
    result = _dedup_against_chips(next_qs, chips)
    assert result == next_qs


def test_dedup_empty_chips():
    next_qs = ["Question one", "Question two"]
    result = _dedup_against_chips(next_qs, [])
    assert result == next_qs


# ---------------------------------------------------------------------------
# _filter_answerable
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_filter_answerable_passes_through_when_disabled():
    config = MagicMock()
    config.answerability_enabled = False
    questions = ["Q1", "Q2"]
    result = await _filter_answerable(questions, embedder=None, collection=None,
                                      intent="test", suggestions_config=config)
    assert result == questions


@pytest.mark.asyncio
async def test_filter_answerable_skips_failing_questions():
    config = MagicMock()
    config.answerability_enabled = True
    config.answerability_min_score = 0.65
    config.intent_score_overrides = {}

    with patch("chatbot.domain.answerability.is_answerable", new_callable=AsyncMock) as mock_ia:
        # First question passes, second fails
        mock_ia.side_effect = [True, False, True]
        result = await _filter_answerable(
            ["Q1", "Q2", "Q3"],
            embedder=MagicMock(), collection=MagicMock(),
            intent="services_query", suggestions_config=config,
        )
    assert result == ["Q1", "Q3"]


@pytest.mark.asyncio
async def test_filter_answerable_drops_on_exception():
    config = MagicMock()
    config.answerability_enabled = True
    config.answerability_min_score = 0.65
    config.intent_score_overrides = {}

    with patch("chatbot.domain.answerability.is_answerable", new_callable=AsyncMock) as mock_ia:
        mock_ia.side_effect = Exception("timeout")
        result = await _filter_answerable(
            ["Q1"], embedder=MagicMock(), collection=MagicMock(),
            intent="test", suggestions_config=config,
        )
    assert result == []


# ---------------------------------------------------------------------------
# deflection detection + retry
# ---------------------------------------------------------------------------

def test_deflection_patterns_detected():
    assert _is_deflection_answer("The context does not contain specific information about that.")
    assert _is_deflection_answer("I'd recommend contacting the Technossus team directly.")
    assert not _is_deflection_answer("Technossus offers six core services including cloud consulting.")


@pytest.mark.asyncio
async def test_deflection_triggers_intent_retry():
    """When main answer is a deflection, generate_next_questions calls the intent-only retry."""
    deflection = "The context does not include specific details. I recommend contacting our team."
    mock_config = MagicMock()
    mock_config.temperature_next_q = 0.5

    with patch(
        "chatbot.rag.next_question_gen._generate_intent_fallback_questions",
        new_callable=AsyncMock,
        return_value=["Q1", "Q2", "Q3"],
    ) as mock_retry:
        result = await generate_next_questions(
            query="who leads the company",
            answer=deflection,
            intent="leadership_query",
            config=mock_config,
        )

    mock_retry.assert_called_once()
    assert result == ["Q1", "Q2", "Q3"]


@pytest.mark.asyncio
async def test_intent_fallback_questions_returns_list():
    mock_config = MagicMock()
    with patch("chatbot.rag.next_question_gen.llm_client.chat", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = '["Q1", "Q2", "Q3"]'
        result = await _generate_intent_fallback_questions("who leads", "leadership_query", mock_config)
    assert isinstance(result, list)
    assert len(result) == 3


@pytest.mark.asyncio
async def test_intent_fallback_questions_graceful_on_error():
    mock_config = MagicMock()
    with patch("chatbot.rag.next_question_gen.llm_client.chat", new_callable=AsyncMock) as mock_llm:
        mock_llm.side_effect = Exception("LLM unavailable")
        result = await _generate_intent_fallback_questions("who leads", "leadership_query", mock_config)
    assert result == []
