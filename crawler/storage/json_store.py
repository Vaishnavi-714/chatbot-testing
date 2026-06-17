"""Thread-safe JSONL writer for crawled page documents."""

from __future__ import annotations

from pathlib import Path
from threading import Lock

from crawler.models import CrawledDocument


class JsonStore:
    def __init__(self, output_dir: str):
        self._path = Path(output_dir) / "pages.jsonl"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._count = 0
        # Open in write mode to reset on new crawl run
        open(self._path, "w").close()

    def append(self, doc: CrawledDocument) -> None:
        with self._lock:
            with open(self._path, "a", encoding="utf-8") as f:
                f.write(doc.model_dump_json() + "\n")
            self._count += 1

    @property
    def count(self) -> int:
        return self._count
