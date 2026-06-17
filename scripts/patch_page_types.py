"""Patch page_type for known misclassified pages without re-crawling.

Fixes /accelerator, /ai-studio, and /use-case pages that were assigned
page_type='page' because no URL pattern existed for them at crawl time.

Run BEFORE re-running the ingestion pipeline:
    python scripts/patch_page_types.py
    python -m chatbot.ingestion.pipeline --mode full
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from urllib.parse import urlparse

# URL path slug → correct page_type
_SLUG_TO_TYPE: dict[str, str] = {
    "accelerator": "accelerator",
    "ai-studio":   "ai_studio",
    "use-case":    "use_case",
    "use-cases":   "use_case",
}

_DATA_DIR = Path(__file__).parent.parent / "data" / "crawled"
_FILES = ["pages.jsonl", "pages_enriched.jsonl"]


def _correct_page_type(url: str) -> str | None:
    """Return the correct page_type for this URL, or None if no override applies."""
    slug = urlparse(url).path.strip("/").split("/")[0].lower()
    return _SLUG_TO_TYPE.get(slug)


def patch_file(path: Path) -> tuple[int, int]:
    """Rewrite file in-place (with backup). Returns (total_lines, patched_lines)."""
    if not path.exists():
        print(f"  SKIP (not found): {path}")
        return 0, 0

    backup = path.with_suffix(path.suffix + ".bak2")
    shutil.copy2(path, backup)

    lines_total = 0
    lines_patched = 0
    out_lines: list[str] = []

    with open(path, encoding="utf-8") as f:
        for raw in f:
            raw = raw.rstrip("\n")
            if not raw.strip():
                out_lines.append(raw)
                continue
            lines_total += 1
            try:
                doc = json.loads(raw)
            except json.JSONDecodeError:
                out_lines.append(raw)
                continue

            url = doc.get("url", "")
            correct = _correct_page_type(url)
            if correct is None:
                out_lines.append(raw)
                continue

            changed = False

            # Top-level page_type (pages.jsonl flat format)
            if "page_type" in doc and doc["page_type"] == "page":
                doc["page_type"] = correct
                changed = True

            # Nested metadata.page_type (enriched format)
            meta = doc.get("metadata")
            if isinstance(meta, dict) and meta.get("page_type") == "page":
                meta["page_type"] = correct
                changed = True

            if changed:
                lines_patched += 1
                print(f"  PATCHED: {url}  →  page_type={correct!r}")

            out_lines.append(json.dumps(doc, ensure_ascii=False))

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out_lines))
        if out_lines:
            f.write("\n")

    print(f"  Backup saved: {backup.name}")
    return lines_total, lines_patched


def main() -> None:
    print("Patching page_type for misclassified accelerator/ai-studio/use-case pages...\n")
    total_patched = 0
    for filename in _FILES:
        path = _DATA_DIR / filename
        print(f"[{filename}]")
        total, patched = patch_file(path)
        total_patched += patched
        print(f"  {patched}/{total} records patched\n")

    if total_patched == 0:
        print("No records needed patching. Files may already be correct or not yet crawled.")
    else:
        print(f"Done — {total_patched} records patched.")
        print("\nNext steps:")
        print("  python -m chatbot.ingestion.pipeline --mode full")


if __name__ == "__main__":
    main()
