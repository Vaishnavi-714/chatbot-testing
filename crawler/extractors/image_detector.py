"""Image significance filtering — determines which images are worth OCR-ing."""

from __future__ import annotations

import re
from pathlib import Path
from typing import List
from urllib.parse import urlparse

_DECORATIVE_ALT_RE = re.compile(
    r"^(icon|logo|arrow|chevron|image|photo|picture|banner|hero|background|"
    r"placeholder|thumbnail|avatar|svg|webp|png|jpg|gif|close|menu|search|"
    r"next|prev|previous|left|right|up|down|check|star|dot)$", re.I
)

_DECORATIVE_FILENAME_KEYWORDS = frozenset([
    "icon", "logo", "bg", "background", "social", "sprite", "divider",
    "twitter", "linkedin", "facebook", "instagram", "youtube",
])

_MEANINGFUL_FILENAME_KEYWORDS = frozenset([
    "timeline", "history", "team", "chart", "infographic", "about",
    "banner", "services", "industries", "graph", "diagram", "sector",
])


def is_meaningful_image(
    img_tag,
    section_heading: str,
    rendered_width: int,
    rendered_height: int,
) -> bool:
    """Return True if the image is likely to contain meaningful text content."""
    src = (
        img_tag.get("src")
        or img_tag.get("data-src")
        or img_tag.get("data-lazy")
        or img_tag.get("data-original")
        or ""
    ).strip()
    alt = (img_tag.get("alt") or "").strip()
    filename = Path(urlparse(src).path).stem.lower() if src else ""

    # Hard skip: decorative alt text
    if _DECORATIVE_ALT_RE.match(alt):
        return False

    # Hard skip: decorative filename keywords
    if any(kw in filename for kw in _DECORATIVE_FILENAME_KEYWORDS):
        return False

    # Hard skip: both dimensions known and both are tiny
    if rendered_width > 0 and rendered_height > 0:
        if rendered_width < 100 and rendered_height < 100:
            return False

    # Strong include: long descriptive alt text (>= 5 words)
    if len(alt.split()) >= 5:
        return True

    # Strong include: meaningful filename keyword
    if any(kw in filename for kw in _MEANINGFUL_FILENAME_KEYWORDS):
        return True

    # Strong include: large rendered size
    if rendered_width >= 300 or rendered_height >= 200:
        return True

    # Include: image is inside a meaningful section heading context
    if section_heading:
        return True

    return False


def get_section_keywords_for_page(page_url: str) -> List[str]:
    """Return domain-specific keywords for image significance scoring."""
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            page_type = registry.infer_page_type(page_url)
            return {
                "about": ["timeline", "history", "mission", "vision", "founded"],
                "leadership": ["team", "leadership", "people"],
                "services": ["services", "capabilities", "solutions"],
                "industries": ["industries", "sectors", "verticals"],
                "case_studies": ["results", "outcome", "client", "case"],
            }.get(page_type, [])
    except Exception:
        pass
    return []
