"""Tests for session memory manager."""

import pytest

from chatbot.memory.memory_manager import MemoryManager
from chatbot.memory.session_store import InMemorySessionStore


@pytest.fixture
def memory_manager():
    store = InMemorySessionStore()
    return MemoryManager(store=store, max_turns=5, answer_max_chars=300)


@pytest.mark.asyncio
async def test_memory_load_empty_session(memory_manager):
    history = await memory_manager.load_history("new-session-123")
    assert history == []


@pytest.mark.asyncio
async def test_memory_save_and_load(memory_manager):
    sid = "test-session"
    for i in range(3):
        await memory_manager.save_turn(sid, f"question {i}", f"answer {i}", "services_query", "rag")

    history = await memory_manager.load_history(sid)
    assert len(history) == 3
    assert history[0].user_query == "question 0"
    assert history[2].user_query == "question 2"


@pytest.mark.asyncio
async def test_memory_sliding_window(memory_manager):
    sid = "sliding-window-session"
    for i in range(7):
        await memory_manager.save_turn(sid, f"q{i}", f"a{i}", "general_help", "playbook")

    history = await memory_manager.load_history(sid)
    assert len(history) == 5
    assert history[0].user_query == "q2"
    assert history[-1].user_query == "q6"


@pytest.mark.asyncio
async def test_memory_turn_index(memory_manager):
    sid = "turn-index-session"
    idx1 = await memory_manager.save_turn(sid, "q1", "a1", "greeting", "playbook")
    idx2 = await memory_manager.save_turn(sid, "q2", "a2", "services_query", "rag")
    assert idx1 == 1
    assert idx2 == 2


@pytest.mark.asyncio
async def test_memory_answer_truncated(memory_manager):
    sid = "truncate-session"
    long_answer = "A" * 500
    await memory_manager.save_turn(sid, "question", long_answer, "services_query", "rag")
    history = await memory_manager.load_history(sid)
    assert len(history[0].assistant_answer) <= 300


@pytest.mark.asyncio
async def test_memory_clear_session(memory_manager):
    sid = "clear-session"
    await memory_manager.save_turn(sid, "q", "a", "greeting", "playbook")
    await memory_manager.clear_session(sid)
    history = await memory_manager.load_history(sid)
    assert history == []
