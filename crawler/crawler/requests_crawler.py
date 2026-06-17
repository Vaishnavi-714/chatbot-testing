"""Fast async HTTP crawler for static pages using httpx."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import httpx

log = logging.getLogger(__name__)


class RequestsCrawler:
    def __init__(self, user_agent: str, timeout: int = 15, max_retries: int = 3):
        self._user_agent = user_agent
        self._timeout = timeout
        self._max_retries = max_retries
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(
            headers={"User-Agent": self._user_agent},
            timeout=self._timeout,
            follow_redirects=True,
        )
        return self

    async def __aexit__(self, *_):
        if self._client:
            await self._client.aclose()

    async def fetch(self, url: str) -> str:
        """Fetch URL with exponential backoff retry. Returns HTML string."""
        for attempt in range(self._max_retries):
            try:
                response = await self._client.get(url)
                response.raise_for_status()
                return response.text
            except httpx.HTTPStatusError as e:
                if e.response.status_code in (404, 410, 403):
                    raise  # Don't retry permanent errors
                if attempt < self._max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                else:
                    raise
            except (httpx.TransportError, httpx.TimeoutException) as e:
                log.warning(f"Attempt {attempt + 1} failed for {url}: {e}")
                if attempt < self._max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                else:
                    raise
        raise RuntimeError(f"Failed to fetch {url} after {self._max_retries} attempts")
