"""Audit: compare pages_enriched.jsonl content vs expected page types.

Flags pages with meaningful content that are still classified as page_type='page'
after the patch — these are candidates for a URL pattern addition.

Usage:
    python scripts/audit_ingestion.py
"""

from __future__ import annotations

import json
from pathlib import Path

_DATA_DIR = Path(__file__).parent.parent / "data" / "crawled"
_ENRICHED_PATH = _DATA_DIR / "pages_enriched.jsonl"
_MIN_CONTENT_CHARS = 500


def main() -> None:
    if not _ENRICHED_PATH.exists():
        print(f"ERROR: {_ENRICHED_PATH} not found. Run the crawler first.")
        return

    docs = [
        json.loads(line)
        for line in _ENRICHED_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    print(f"Total enriched docs: {len(docs)}\n")

    page_type_counts: dict[str, int] = {}
    generic_with_content: list[tuple[str, str, int]] = []

    for doc in docs:
        pt = doc.get("metadata", {}).get("page_type", "page")
        url = doc.get("url", "")
        full_text = doc.get("content", {}).get("full_text", "")
        page_type_counts[pt] = page_type_counts.get(pt, 0) + 1

        if pt == "page" and len(full_text) > _MIN_CONTENT_CHARS:
            generic_with_content.append((url, pt, len(full_text)))

    if generic_with_content:
        print(f"[WARNING] {len(generic_with_content)} page(s) with page_type='page' "
              f"but >{_MIN_CONTENT_CHARS} chars of content (may be misclassified):")
        for url, pt, chars in sorted(generic_with_content, key=lambda x: -x[2]):
            print(f"  {chars:>6} chars  {url}")
        print()
    else:
        print("[OK] No misclassified 'page' type docs with significant content.\n")

    print("Page type distribution:")
    for pt, count in sorted(page_type_counts.items(), key=lambda x: -x[1]):
        print(f"  {pt:30s}: {count}")

    print("\nExpected types for this site:")
    expected = ["accelerator", "ai_studio", "use_case", "about", "contact",
                "homepage", "service_detail", "services_index", "industry",
                "industries_index", "leadership", "careers_index", "blog_post",
                "blog_index", "case_study"]
    for et in expected:
        count = page_type_counts.get(et, 0)
        status = "OK" if count > 0 else "MISSING"
        print(f"  [{status:7s}] {et}: {count} page(s)")


if __name__ == "__main__":
    main()
