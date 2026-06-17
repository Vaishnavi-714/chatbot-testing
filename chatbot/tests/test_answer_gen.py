"""Tests for answer generator (mocked LLM client)."""

from unittest.mock import patch, AsyncMock
import pytest

from chatbot.config import LLMConfig
from chatbot.rag.answer_generator import generate_answer


@pytest.fixture
def llm_config():
    return LLMConfig()


@pytest.mark.asyncio
async def test_generates_answer(llm_config):
    with patch("chatbot.rag.llm_client.chat", new_callable=AsyncMock) as mock_chat:
        mock_chat.return_value = "Technossus offers AI, cloud, and digital engineering services."
        answer = await generate_answer("What services?", "context text", "services_query", llm_config)
    assert "Technossus" in answer


@pytest.mark.asyncio
async def test_empty_answer_on_failure(llm_config):
    with patch("chatbot.rag.llm_client.chat", new_callable=AsyncMock) as mock_chat:
        mock_chat.side_effect = Exception("LLM down")
        answer = await generate_answer("query", "context", "services_query", llm_config)
    assert answer == ""


@pytest.mark.asyncio
async def test_history_block_in_prompt(llm_config):
    history_block = "User: previous question\nAssistant: previous answer"
    captured = []

    async def capture(**kwargs):
        captured.append(kwargs["messages"][0]["content"])
        return "answer"

    with patch("chatbot.rag.llm_client.chat", side_effect=capture):
        await generate_answer("follow-up", "context", "services_query", llm_config, history_block)

    assert history_block in captured[0]
