#!/usr/bin/env python3
"""Auto-generate config/company_profile.yaml from crawled pages.

Usage:
    python scripts/generate_company_profile.py \
        --input data/crawled/pages_enriched.jsonl \
        --output config/company_profile.yaml
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

_PAGE_TYPES = {"contact", "about", "mission", "homepage"}

_PHONE_RE = re.compile(r"\+?1?\s*[\(\-]?\d{3}[\)\-\s]\s*\d{3}[\-\s]\d{4}")
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


def _extract_from_pages(pages: list[dict]) -> dict:
    profile: dict = {}
    for page in pages:
        ptype = page.get("page_type", "")
        text = page.get("full_text", "") or page.get("text", "") or ""
        url = page.get("url", "")

        if ptype == "contact" or "/contact" in url:
            phones = _PHONE_RE.findall(text)
            emails = _EMAIL_RE.findall(text)
            if phones and "contact_phone" not in profile:
                profile["contact_phone"] = phones[0].strip()
            if emails and "contact_email" not in profile:
                filtered = [e for e in emails if "technossus" in e.lower()]
                if filtered:
                    profile["contact_email"] = filtered[0]

        if ptype in {"mission", "about"} or "/our-mission" in url or "/about" in url:
            if "tagline" not in profile:
                for line in text.split("\n"):
                    stripped = line.strip()
                    if 5 < len(stripped) < 80 and stripped[0].isupper():
                        profile["tagline"] = stripped
                        break

    return profile


def generate(input_path: Path, output_path: Path) -> None:
    pages = []
    with open(input_path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    pages.append(json.loads(line))
                except json.JSONDecodeError:
                    pass

    extracted = _extract_from_pages(pages)

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": "Auto-generated from crawled pages. Do not edit manually — re-run this script after re-crawling.",
        "company": {
            "name": "Technossus",
            **{k: v for k, v in extracted.items()},
        },
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    print(f"Written: {output_path}")
    print(f"Extracted fields: {list(extracted.keys())}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate company_profile.yaml from crawled pages.")
    parser.add_argument("--input", default="data/crawled/pages_enriched.jsonl")
    parser.add_argument("--output", default="config/company_profile.yaml")
    args = parser.parse_args()
    generate(Path(args.input), Path(args.output))
