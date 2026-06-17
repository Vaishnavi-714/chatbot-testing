"""Abstract base crawler interface."""

from __future__ import annotations

from abc import ABC, abstractmethod


class BaseCrawler(ABC):
    @abstractmethod
    async def fetch(self, url: str) -> str:
        """Fetch URL and return raw HTML."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass
