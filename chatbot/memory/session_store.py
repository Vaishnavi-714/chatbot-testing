"""Session storage backends — Redis (prod) and in-memory (dev/test)."""

from __future__ import annotations

import json
import logging
from typing import List, Protocol

from cachetools import TTLCache

from chatbot.models.memory import ConversationTurn

log = logging.getLogger(__name__)

# Defaults mirror RedisSessionStore's ttl_seconds=1800 default below, so the
# in-memory backend's eviction behavior matches what Redis already does via
# setex — sessions naturally age out instead of accumulating forever.
_DEFAULT_SESSION_TTL_SECONDS = 1800
_DEFAULT_MAX_SESSIONS = 5000


class SessionStore(Protocol):
    async def get(self, session_id: str) -> List[ConversationTurn]: ...
    async def set(self, session_id: str, turns: List[ConversationTurn]) -> None: ...
    async def delete(self, session_id: str) -> None: ...


class InMemorySessionStore:
    """Dict-backed session store for development and testing.

    Backed by a TTLCache (bounded size + time-based expiry) instead of a
    plain dict so long-running worker processes don't accumulate session
    history forever. get/set/delete semantics are unchanged for callers —
    only entries that are old or over the size cap are evicted.
    """

    def __init__(
        self,
        ttl_seconds: int = _DEFAULT_SESSION_TTL_SECONDS,
        maxsize: int = _DEFAULT_MAX_SESSIONS,
    ):
        self._store: "TTLCache[str, List[ConversationTurn]]" = TTLCache(maxsize=maxsize, ttl=ttl_seconds)

    async def get(self, session_id: str) -> List[ConversationTurn]:
        return list(self._store.get(session_id, []))

    async def set(self, session_id: str, turns: List[ConversationTurn]) -> None:
        self._store[session_id] = list(turns)

    async def delete(self, session_id: str) -> None:
        self._store.pop(session_id, None)


class RedisSessionStore:
    """Redis-backed session store for production."""

    def __init__(self, redis_url: str, ttl_seconds: int = 1800):
        self._redis_url = redis_url
        self._ttl = ttl_seconds
        self._client = None

    async def _get_client(self):
        if self._client is None:
            import redis.asyncio as aioredis
            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    def _key(self, session_id: str) -> str:
        return f"session:{session_id}:history"

    async def get(self, session_id: str) -> List[ConversationTurn]:
        try:
            client = await self._get_client()
            raw = await client.get(self._key(session_id))
            if not raw:
                return []
            data = json.loads(raw)
            return [ConversationTurn.model_validate(t) for t in data]
        except Exception as e:
            log.warning(f"Redis get failed for session {session_id}: {e}")
            return []

    async def set(self, session_id: str, turns: List[ConversationTurn]) -> None:
        try:
            client = await self._get_client()
            raw = json.dumps([t.model_dump(mode="json") for t in turns])
            await client.setex(self._key(session_id), self._ttl, raw)
        except Exception as e:
            log.warning(f"Redis set failed for session {session_id}: {e}")

    async def delete(self, session_id: str) -> None:
        try:
            client = await self._get_client()
            await client.delete(self._key(session_id))
        except Exception as e:
            log.warning(f"Redis delete failed for session {session_id}: {e}")


def create_session_store(backend: str, redis_url: str = "", ttl: int = 1800):
    """Factory: create session store based on config backend setting."""
    if backend == "redis":
        return RedisSessionStore(redis_url, ttl)
    return InMemorySessionStore(ttl_seconds=ttl)
