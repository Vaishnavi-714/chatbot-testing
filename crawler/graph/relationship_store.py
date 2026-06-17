"""Persist parent→child edge records to page_graph.jsonl."""

from __future__ import annotations

from pathlib import Path
from typing import List

from crawler.models import PageGraphEdge


class RelationshipStore:
    def __init__(self, output_dir: str):
        self._path = Path(output_dir) / "page_graph.jsonl"
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, edges: List[PageGraphEdge]) -> None:
        with open(self._path, "w", encoding="utf-8") as f:
            for edge in edges:
                f.write(edge.model_dump_json() + "\n")

    def load(self) -> List[PageGraphEdge]:
        if not self._path.exists():
            return []
        edges = []
        with open(self._path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    edges.append(PageGraphEdge.model_validate_json(line))
        return edges
