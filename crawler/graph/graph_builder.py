"""In-memory directed site graph — tracks parent → child URL edges during crawl."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from threading import Lock
from typing import Dict, List, Tuple

from crawler.models import PageGraphEdge


class GraphBuilder:
    """Thread-safe in-memory site graph built during crawl."""

    def __init__(self):
        self._adjacency: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        self._edges: List[PageGraphEdge] = []
        self._lock = Lock()

    def add_edge(self, parent_url: str, child_url: str, link_text: str = "", depth: int = 0) -> None:
        with self._lock:
            self._adjacency[parent_url].append((child_url, link_text))
            self._edges.append(PageGraphEdge(
                parent_url=parent_url,
                child_url=child_url,
                link_text=link_text,
                depth=depth,
                discovered_at=datetime.utcnow(),
            ))

    def get_children(self, parent_url: str) -> List[Tuple[str, str]]:
        """Return list of (child_url, link_text) for a parent URL."""
        return self._adjacency.get(parent_url, [])

    @property
    def edges(self) -> List[PageGraphEdge]:
        return list(self._edges)

    @property
    def adjacency(self) -> Dict[str, List[Tuple[str, str]]]:
        return dict(self._adjacency)

    @property
    def edge_count(self) -> int:
        return len(self._edges)
