"""Extract and normalize internal links from a parsed page."""

from __future__ import annotations

import re
from typing import List, Optional, Tuple
from urllib.parse import unquote, quote, urljoin, urlparse

from bs4 import BeautifulSoup


def extract_internal_links(soup: BeautifulSoup, base_url: str) -> List[Tuple[str, str]]:
    """Return list of (normalized_url, anchor_text) for all internal links on page."""
    parsed_base = urlparse(base_url)
    base_domain = parsed_base.netloc
    seen: set[str] = set()
    results: List[Tuple[str, str]] = []

    for a_tag in soup.find_all("a", href=True):
        href = a_tag.get("href", "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        abs_url = urljoin(base_url, href)
        parsed = urlparse(abs_url)

        if parsed.netloc != base_domain:
            continue

        normalized = _normalize_url(parsed)
        if normalized in seen:
            continue
        seen.add(normalized)

        text = a_tag.get_text(separator=" ", strip=True) or ""
        results.append((normalized, text))

    return results


def _normalize_url(parsed) -> str:
    """Normalize URL: lowercase scheme, remove fragment, re-encode path to collapse %26/& variants."""
    path = quote(unquote(parsed.path), safe="/-._~!$&'()*+,;=:@")
    clean = parsed._replace(
        scheme=parsed.scheme.lower(),
        path=path,
        fragment="",
    )
    url = clean.geturl()
    if url.endswith("/") and len(url) > len(parsed.scheme) + 4:
        url = url.rstrip("/")
    return url


def _root_domain(netloc: str) -> str:
    """Strip www. prefix for comparison — treats www.x.com and x.com as same."""
    return netloc.lower().removeprefix("www.")


def is_same_domain(url: str, base_url: str) -> bool:
    return _root_domain(urlparse(url).netloc) == _root_domain(urlparse(base_url).netloc)


def matches_skip_pattern(
    url: str,
    skip_paths: List[str],
    skip_extensions: List[str],
    skip_path_patterns: Optional[List[str]] = None,
) -> bool:
    parsed = urlparse(url)
    path = parsed.path.lower()
    for skip in skip_paths:
        if path.startswith(skip.lower()):
            return True
    for ext in skip_extensions:
        if path.endswith(ext.lower()):
            return True
    if skip_path_patterns:
        for pattern in skip_path_patterns:
            try:
                if re.search(pattern, path, re.I):
                    return True
            except re.error:
                pass
    return False
