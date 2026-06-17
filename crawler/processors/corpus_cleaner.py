"""Corpus-level boilerplate stripper — runs after all pages are crawled."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path


def strip_corpus_boilerplate(output_dir: str) -> int:
    """Remove list content that appears in >40% of pages (site-wide nav boilerplate).

    Rewrites pages.jsonl in-place. Returns the number of pages cleaned.
    """
    pages_path = Path(output_dir) / "pages.jsonl"
    if not pages_path.exists():
        return 0

    pages = []
    with open(pages_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                pages.append(json.loads(line))

    if not pages:
        return 0

    # Pass 1: count how often each list snippet appears across all pages
    list_counts: Counter = Counter()
    for page in pages:
        for lst in page.get("content", {}).get("lists", []):
            list_counts[lst[:300]] += 1

    # Any list snippet in >40% of pages is global boilerplate
    threshold = len(pages) * 0.4
    boilerplate = {text for text, count in list_counts.items() if count > threshold}

    if not boilerplate:
        return 0

    # Pass 2: strip boilerplate lists and rebuild full_text
    cleaned = 0
    for page in pages:
        content = page.get("content", {})
        original_lists = content.get("lists", [])
        filtered_lists = [lst for lst in original_lists if lst[:300] not in boilerplate]

        if len(filtered_lists) < len(original_lists):
            content["lists"] = filtered_lists
            headings = content.get("headings", [])
            paragraphs = content.get("paragraphs", [])
            tables = content.get("tables", [])
            parts = (
                [h["text"] for h in headings]
                + paragraphs
                + filtered_lists
                + tables
            )
            content["full_text"] = "\n\n".join(p for p in parts if p.strip())
            cleaned += 1

    # Rewrite pages.jsonl
    with open(pages_path, "w", encoding="utf-8") as f:
        for page in pages:
            f.write(json.dumps(page) + "\n")

    return cleaned
