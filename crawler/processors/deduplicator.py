"""Hash-based deduplication for crawled pages."""

from __future__ import annotations

import hashlib
from threading import Lock
from typing import Set


class Deduplicator:
    """Thread-safe in-memory set of content hashes seen during a crawl run."""

    def __init__(self):
        self._hashes: Set[str] = set()
        self._lock = Lock()

    def is_duplicate(self, content_hash: str) -> bool:
        with self._lock:
            return content_hash in self._hashes

    def add(self, content_hash: str) -> None:
        with self._lock:
            self._hashes.add(content_hash)

    def check_and_add(self, content_hash: str) -> bool:
        """Returns True if duplicate (already seen), False if new (and adds it)."""
        with self._lock:
            if content_hash in self._hashes:
                return True
            self._hashes.add(content_hash)
            return False

    @property
    def count(self) -> int:
        return len(self._hashes)


def compute_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
