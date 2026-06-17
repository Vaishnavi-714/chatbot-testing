"""Text cleaning and normalization pipeline."""

from __future__ import annotations

import html
import re
import unicodedata

from crawler.models import CrawledDocument


def clean_document(doc: CrawledDocument) -> CrawledDocument:
    """Apply all cleaning steps to a CrawledDocument in-place."""
    doc.content.full_text = clean_text(doc.content.full_text)
    doc.content.paragraphs = [clean_text(p) for p in doc.content.paragraphs if clean_text(p)]
    doc.content.headings = [
        {**h, "text": clean_text(h["text"])} for h in doc.content.headings if clean_text(h.get("text", ""))
    ]
    doc.content.lists = [clean_text(lst) for lst in doc.content.lists if clean_text(lst)]
    if doc.metadata.title:
        doc.metadata.title = clean_text(doc.metadata.title)
    if doc.metadata.description:
        doc.metadata.description = clean_text(doc.metadata.description)
    return doc


def clean_text(text: str) -> str:
    """Run full cleaning pipeline on a text string."""
    if not text:
        return ""

    # 1. HTML entity decoding
    text = html.unescape(text)

    # 2. Unicode normalization (NFC) + smart quotes → ASCII
    text = unicodedata.normalize("NFC", text)
    text = _normalize_quotes(text)

    # 3. Whitespace normalization
    text = re.sub(r"[ \t]+", " ", text)          # Collapse spaces/tabs
    text = re.sub(r"\n{3,}", "\n\n", text)        # Collapse 3+ newlines to 2
    text = text.strip()

    return text


def _normalize_quotes(text: str) -> str:
    replacements = {
        "‘": "'", "’": "'",   # Smart single quotes
        "“": '"', "”": '"',   # Smart double quotes
        "–": "-", "—": "-",   # En/em dashes
        " ": " ",                   # Non-breaking space
        "…": "...",                 # Ellipsis
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text
