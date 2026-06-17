"""Patch page_type metadata in crawled JSONL files without a full re-crawl.

Run this once after updating _TECHNOSSUS_SLUG_MAP to fix stale page_type values
already written to disk, then re-run the ingestion pipeline:

    python scripts/patch_service_page_types.py
    python -m chatbot.ingestion.pipeline --mode full
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from urllib.parse import urlparse

# Slug → correct page_type (mirrors _TECHNOSSUS_SLUG_MAP in metadata_extractor.py)
_SLUG_OVERRIDES: dict[str, str] = {
    "service-2": "service_overview",
    "service": "service_overview",
    "ai-led-business-transformation": "service_detail",
    "cloud-consulting-support": "service_detail",
    "cloud-computing": "service_detail",
    "software-testing": "service_detail",
    "software-testing-2": "service_detail",
    "data-analytics": "service_detail",
    "data-analytics-2": "service_detail",
    "digital-experience-design": "service_detail",
    "product-engineering-studio": "service_detail",
}

_DATA_DIR = Path(__file__).parent.parent / "data" / "crawled"
_FILES = ["pages.jsonl", "pages_enriched.jsonl"]


def _correct_page_type(url: str) -> str | None:
    """Return the correct page_type for this URL, or None if no override applies."""
    slug = urlparse(url).path.strip("/").split("/")[0].lower()
    return _SLUG_OVERRIDES.get(slug)


def patch_file(path: Path) -> tuple[int, int]:
    """Rewrite file in-place, returning (total_lines, patched_lines)."""
    if not path.exists():
        print(f"  SKIP (not found): {path}")
        return 0, 0

    backup = path.with_suffix(path.suffix + ".bak")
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

            # pages.jsonl stores page_type at top-level
            changed = False
            if "page_type" in doc and doc["page_type"] != correct:
                doc["page_type"] = correct
                changed = True

            # pages_enriched.jsonl stores page_type inside metadata dict
            meta = doc.get("metadata")
            if isinstance(meta, dict) and meta.get("page_type") != correct:
                meta["page_type"] = correct
                changed = True

            if changed:
                lines_patched += 1
                print(f"  PATCHED {url}  →  page_type={correct!r}")

            out_lines.append(json.dumps(doc, ensure_ascii=False))

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out_lines))
        if out_lines:
            f.write("\n")

    print(f"  Backup saved: {backup.name}")
    return lines_total, lines_patched


def main() -> None:
    print("Patching page_type in crawled JSONL files...\n")
    for filename in _FILES:
        path = _DATA_DIR / filename
        print(f"[{filename}]")
        total, patched = patch_file(path)
        print(f"  {patched}/{total} lines patched\n")

    print("Done. Now re-run ingestion:")
    print("  python -m chatbot.ingestion.pipeline --mode full")


if __name__ == "__main__":
    main()
