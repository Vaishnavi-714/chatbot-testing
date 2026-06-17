"""Tests for intent classifier (mocked LLM client)."""

from unittest.mock import patch, AsyncMock
import pytest

from chatbot.config import LLMConfig
from chatbot.rag.intent_classifier import classify_intent


@pytest.fixture
def llm_config():
    return LLMConfig()


def make_llm_response(intent: str, confidence: float) -> str:
    return f'{{"intent": "{intent}", "confidence": {confidence}}}'


@pytest.mark.asyncio
async def test_greeting_intent(llm_config):
    with patch("chatbot.rag.llm_client.chat", new_callable=AsyncMock) as mock_chat:
        mock_chat.return_value = make_llm_response("greeting", 0.95)
        result = await classify_intent("Hi there!", llm_config)
    assert result.intent == "greeting"
    assert result.confidence == 0.95


@pytest.mark.asyncio
async def test_out_of_scope_intent(llm_config):
    with patch("chatbot.rag.llm_client.chat", new_callable=AsyncMock) as mock_chat:
        mock_chat.return_value = make_llm_response("out_of_scope", 0.92)
        result = await classify_intent("Who won the World Cup?", llm_config)
    assert result.intent == "out_of_scope"


@pytest.mark.asyncio
async def test_unknown_intent_defaults_to_general_help(llm_config):
    with patch("chatbot.rag.llm_client.chat", new_callable=AsyncMock) as mock_chat:
        mock_chat.return_value = '{"intent": "unknown_xyz", "confidence": 0.8}'
        result = await classify_intent("something", llm_config)
    assert result.intent == "general_help"


@pytest.mark.asyncio
async def test_ollama_failure_returns_fallback(llm_config):
    with patch("chatbot.rag.llm_client.chat", new_callable=AsyncMock) as mock_chat:
        mock_chat.side_effect = Exception("Connection refused")
        result = await classify_intent("What services do you offer?", llm_config)
    assert result.intent == "general_help"
    assert result.confidence == 0.5


@pytest.mark.asyncio
async def test_history_block_injected_into_prompt(llm_config):
    history_block = "User: What services?\nAssistant: We offer AI services."
    captured_prompt = []

    async def capture_call(**kwargs):
        captured_prompt.append(kwargs.get("messages", [{}])[0].get("content", ""))
        return make_llm_response("ai_capabilities", 0.85)

    with patch("chatbot.rag.llm_client.chat", side_effect=capture_call):
        await classify_intent("Tell me more about that", llm_config, history_block)

    assert history_block in captured_prompt[0]
