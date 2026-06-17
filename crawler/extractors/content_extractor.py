"""HTML → structured text extraction using BeautifulSoup4."""

from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path
from typing import List, Optional
from urllib.parse import urljoin, urlparse

import yaml
from bs4 import BeautifulSoup

from crawler.models import PageContent, PageLinks

log = logging.getLogger(__name__)

_BOILERPLATE_TAGS = {"nav", "header", "footer", "aside", "script", "style",
                     "noscript", "iframe", "form", "button", "input", "select"}

_UNWANTED_CLASSES = re.compile(
    r"\b(navigation|main-nav|site-header|site-footer|cookie-banner|cookie-notice|"
    r"popup-overlay|modal-overlay|ad-container|advertisement|social-share|social-links|"
    r"widget-area|sidebar-widget)\b", re.I
)

# Bootstrap nav terms — used on the very first crawl before SiteMetadataRegistry
# has been populated. Wide enough to cover most common enterprise site nav labels.
_BOOTSTRAP_NAV_TERMS = [
    "Services", "Industries", "Resources", "Solutions", "Products",
    "About", "About Us", "Careers", "Contact", "Contact Us",
    "Blog", "News", "Events",
    "Pricing", "Partners", "Support", "Documentation", "Docs",
    "Home", "Login", "Sign In", "Sign Up", "Get Started",
]

_nav_terms_cache: Optional[re.Pattern] = None


def _build_nav_terms_pattern() -> re.Pattern:
    global _nav_terms_cache
    if _nav_terms_cache is not None:
        return _nav_terms_cache

    # Priority 1: SiteMetadataRegistry (populated after first crawl)
    terms: list = []
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            terms = registry.get_nav_terms()
    except Exception:
        pass

    # Priority 2: settings.yaml nav_filter_terms (optional static override)
    if not terms:
        path_env = os.getenv("SETTINGS_PATH", "")
        settings_path = Path(path_env) if path_env else Path(__file__).parent.parent.parent / "config" / "settings.yaml"
        try:
            if settings_path.exists():
                with open(settings_path) as f:
                    settings = yaml.safe_load(f) or {}
                loaded = settings.get("crawler", {}).get("nav_filter_terms", [])
                if loaded:
                    terms = loaded
        except Exception as e:
            log.warning("Failed to load nav_filter_terms from settings.yaml: %s", e)

    # Priority 3: bootstrap fallback
    if not terms:
        terms = _BOOTSTRAP_NAV_TERMS

    escaped = [re.escape(t) for t in terms]
    _nav_terms_cache = re.compile(r"^(" + "|".join(escaped) + r")$", re.I)
    return _nav_terms_cache


def _get_nav_terms() -> re.Pattern:
    return _build_nav_terms_pattern()


def _invalidate_nav_terms_cache() -> None:
    """Reset nav terms cache so next call picks up new registry data."""
    global _nav_terms_cache
    _nav_terms_cache = None

# Never decompose these even if class matches
_SAFE_TAGS = {"body", "html", "main", "article", "section", "div", "p", "h1", "h2", "h3",
              "h4", "h5", "h6", "ul", "ol", "li", "table", "tbody", "tr", "td", "th"}


def extract_content(html: str, url: str) -> tuple[PageContent, PageLinks]:
    """Parse HTML and return structured PageContent + PageLinks."""
    soup_full = BeautifulSoup(html, "lxml")
    soup_clean = BeautifulSoup(html, "lxml")

    internal_links, internal_with_text = _extract_internal_links(soup_full, url)

    # Supplement <a>-tag links with URLs found in the __NEXT_DATA__ SSR blob.
    # This surfaces article URLs that are pre-loaded in the JS payload but whose
    # <a> tags are rendered client-side and therefore invisible to BeautifulSoup.
    next_data = _extract_nextjs_data(soup_full)
    if next_data:
        nextjs_urls = _extract_nextjs_urls(next_data, url)
        seen_links = set(internal_links)
        for nurl in nextjs_urls:
            if nurl not in seen_links:
                seen_links.add(nurl)
                internal_links.append(nurl)
                internal_with_text.append((nurl, ""))

    _remove_boilerplate(soup_clean)

    headings  = _extract_headings(soup_clean)
    paragraphs = _extract_paragraphs(soup_clean, min_len=4)
    lists     = _extract_lists(soup_clean)
    tables    = _extract_tables(soup_clean)

    path = urlparse(url).path
    is_person_page = any(
        pat in path for pat in ["/about-us", "/about", "/leadership", "/team", "/people"]
    )

    image_alts = _extract_image_alt_texts(soup_clean) if is_person_page else []

    # Build DOM-order blocks (no OCR blocks at extraction time — added by crawler after fetch)
    ordered_blocks = _extract_ordered_blocks(soup_clean, ocr_blocks=[])
    # Inject image_alts as pseudo-blocks for person pages so they appear in full_text
    if image_alts:
        for alt in image_alts:
            ordered_blocks.append({
                "type": "image_alt",
                "text": alt,
                "content_source": "html_text",
                "section_heading": "",
                "order_index": len(ordered_blocks),
            })
    full_text = _blocks_to_full_text(ordered_blocks)

    # Rescue path: if DOM text is thin but __NEXT_DATA__ has article content, use it
    if len(full_text) < 300 and next_data:
        rescued = _extract_article_content_from_nextjs(next_data)
        if rescued and len(rescued) > len(full_text):
            log.debug(
                "NextJS content rescue: DOM=%d chars → pageProps=%d chars for %s",
                len(full_text), len(rescued), url,
            )
            full_text = rescued
            ordered_blocks = [
                {
                    "type": "paragraph",
                    "text": p.strip(),
                    "content_source": "nextjs_props",
                    "section_heading": "",
                    "order_index": i,
                }
                for i, p in enumerate(rescued.split("\n\n"))
                if p.strip()
            ]

    person_records: List[dict] = []
    if is_person_page:
        if next_data:
            person_records = _extract_persons_from_nextjs(next_data)
        if not person_records:
            person_records = extract_leadership_cards(soup_clean)

    content = PageContent(
        full_text=full_text,
        headings=headings,
        paragraphs=paragraphs,
        lists=lists,
        tables=tables,
        person_records=person_records,
        ordered_blocks=ordered_blocks,
    )
    links = PageLinks(internal=internal_links, internal_with_text=internal_with_text)
    return content, links


def rebuild_full_text_with_ocr(html: str, ocr_blocks: List[dict]) -> tuple[List[dict], str]:
    """Re-compute ordered_blocks and full_text with OCR blocks merged in.

    Called by the crawler after OCR extraction to inject image text into the
    document in DOM order (immediately after the matching section heading).
    Returns (ordered_blocks, full_text).
    """
    soup_clean = BeautifulSoup(html, "lxml")
    _remove_boilerplate(soup_clean)
    ordered_blocks = _extract_ordered_blocks(soup_clean, ocr_blocks=ocr_blocks)
    full_text = _blocks_to_full_text(ordered_blocks)
    return ordered_blocks, full_text


def _is_nav_list(tag) -> bool:
    """Return True if this ul/ol is a site navigation menu."""
    # Never strip lists inside main content containers — they are card grids,
    # article lists, or structured content, not navigation menus.
    for ancestor in tag.parents:
        if ancestor.name in ("main", "article", "section"):
            return False
        if ancestor.name in ("nav", "header", "footer"):
            break
    items = [li.get_text(strip=True) for li in tag.find_all("li", recursive=False)]
    if not items:
        items = [li.get_text(strip=True) for li in tag.find_all("li")]
    if len(items) < 3:
        return False
    nav_count = sum(1 for item in items if _get_nav_terms().match(item))
    return nav_count / len(items) > 0.6


def _remove_boilerplate(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(_BOILERPLATE_TAGS):
        tag.decompose()
    # Snapshot to avoid mutating during iteration; skip already-decomposed tags
    for tag in list(soup.find_all(True)):
        if tag.parent is None:
            continue  # already decomposed
        if tag.name in _SAFE_TAGS:
            continue  # never strip content-bearing tags
        try:
            cls_list = tag.attrs.get("class", []) if tag.attrs else []
            cls = " ".join(cls_list or [])
        except Exception:
            continue
        if _UNWANTED_CLASSES.search(cls):
            tag.decompose()

    # Strip nav lists rendered as <ul>/<li> that slip past the class filter
    for ul in list(soup.find_all(["ul", "ol"])):
        if ul.parent is None:
            continue
        if _is_nav_list(ul):
            ul.decompose()


def _extract_headings(soup: BeautifulSoup) -> List[dict]:
    headings = []
    for level in range(1, 7):
        for tag in soup.find_all(f"h{level}"):
            text = tag.get_text(separator=" ", strip=True)
            if text:
                headings.append({"level": level, "text": text})
    return headings


def _extract_paragraphs(soup: BeautifulSoup, min_len: int = 4) -> List[str]:
    return [
        p.get_text(separator=" ", strip=True)
        for p in soup.find_all("p")
        if len(p.get_text(strip=True)) >= min_len
    ]


def _extract_lists(soup: BeautifulSoup) -> List[str]:
    result = []
    for lst in soup.find_all(["ul", "ol"]):
        items = [li.get_text(separator=" ", strip=True) for li in lst.find_all("li")]
        if items:
            result.append("\n".join(f"• {item}" for item in items))
    return result


def _extract_tables(soup: BeautifulSoup) -> List[str]:
    result = []
    for table in soup.find_all("table"):
        rows = []
        for tr in table.find_all("tr"):
            cells = [td.get_text(separator=" ", strip=True) for td in tr.find_all(["th", "td"])]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            result.append("\n".join(rows))
    return result


def _build_full_text(headings, paragraphs, lists, tables,
                     image_alts: Optional[List[str]] = None) -> str:
    parts = []
    parts.extend(h["text"] for h in headings)
    if image_alts:
        parts.extend(image_alts)
    parts.extend(paragraphs)
    parts.extend(lists)
    parts.extend(tables)
    return "\n\n".join(p for p in parts if p.strip())


def _extract_ordered_blocks(soup: BeautifulSoup, ocr_blocks: List[dict] = None) -> List[dict]:
    """Walk the cleaned DOM in document order and emit content blocks.

    OCR blocks are injected immediately after the heading that matches their
    section_heading, preserving the chunker's ability to assign heading context.
    """
    blocks: List[dict] = []
    order_index = 0
    current_heading = ""

    # Index OCR blocks by the section heading they belong to
    ocr_by_section: dict[str, List[dict]] = {}
    if ocr_blocks:
        for b in ocr_blocks:
            key = b.get("section_heading", "")
            ocr_by_section.setdefault(key, []).append(b)

    headings_emitted: set = set()

    for element in soup.find_all(True):
        tag = element.name

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = element.get_text(separator=" ", strip=True)
            if text and text not in headings_emitted:
                level = int(tag[1])
                blocks.append({
                    "type": "heading",
                    "text": text,
                    "level": level,
                    "content_source": "html_text",
                    "section_heading": current_heading,
                    "order_index": order_index,
                })
                order_index += 1
                current_heading = text
                headings_emitted.add(text)

                # Immediately emit any OCR blocks that belong to this section
                for ocr_block in ocr_by_section.pop(text, []):
                    block = dict(ocr_block)
                    block["order_index"] = order_index
                    blocks.append(block)
                    order_index += 1

        elif tag == "p" and element.parent and element.parent.name not in ("li", "td", "th"):
            text = element.get_text(separator=" ", strip=True)
            if text and len(text) >= 4:
                blocks.append({
                    "type": "paragraph",
                    "text": text,
                    "content_source": "html_text",
                    "section_heading": current_heading,
                    "order_index": order_index,
                })
                order_index += 1

        elif tag in ("ul", "ol"):
            items = [
                li.get_text(separator=" ", strip=True)
                for li in element.find_all("li", recursive=False)
            ]
            if items:
                text = "\n".join(f"• {item}" for item in items if item)
                if text.strip():
                    blocks.append({
                        "type": "list",
                        "text": text,
                        "content_source": "html_text",
                        "section_heading": current_heading,
                        "order_index": order_index,
                    })
                    order_index += 1

        elif tag == "table":
            rows = []
            for tr in element.find_all("tr"):
                cells = [
                    td.get_text(separator=" ", strip=True)
                    for td in tr.find_all(["th", "td"])
                ]
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append({
                    "type": "table",
                    "text": "\n".join(rows),
                    "content_source": "html_text",
                    "section_heading": current_heading,
                    "order_index": order_index,
                })
                order_index += 1

    # Append any OCR blocks whose section heading was not matched in the DOM
    for remaining in ocr_by_section.values():
        for ocr_block in remaining:
            block = dict(ocr_block)
            block["order_index"] = order_index
            blocks.append(block)
            order_index += 1

    return blocks


def _blocks_to_full_text(blocks: List[dict]) -> str:
    """Convert ordered blocks to a single full_text string."""
    parts = [b["text"] for b in blocks if b.get("text", "").strip()]
    return "\n\n".join(parts)


def _root_domain(netloc: str) -> str:
    return netloc.lower().removeprefix("www.")


def _extract_internal_links(soup: BeautifulSoup, base_url: str) -> tuple[List[str], List[tuple]]:
    parsed_base = urlparse(base_url)
    base_root = _root_domain(parsed_base.netloc)

    seen: set[str] = set()
    internal: List[str] = []
    with_text: List[tuple] = []

    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"].strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        abs_url = urljoin(base_url, href)
        parsed = urlparse(abs_url)

        if _root_domain(parsed.netloc) != base_root:
            continue

        # Normalize: remove fragment, strip trailing slash, lowercase scheme
        normalized = parsed._replace(fragment="", scheme=parsed.scheme.lower()).geturl()
        normalized = normalized.rstrip("/") if normalized.endswith("/") and len(normalized) > len(parsed.scheme) + 3 else normalized

        if normalized not in seen:
            seen.add(normalized)
            internal.append(normalized)
            text = a_tag.get_text(separator=" ", strip=True) or ""
            with_text.append((normalized, text))

    return internal, with_text


_NAME_RE = re.compile(r"^[A-Za-z\s\-'\.]+$")
_DECORATIVE_ALT_RE = re.compile(
    r"^(icon|logo|arrow|chevron|image|photo|picture|banner|hero|background|"
    r"placeholder|thumbnail|avatar|svg|webp|png|jpg|gif|close|menu|search|"
    r"next|prev|previous|left|right|up|down|check|star|dot)$", re.I
)


def _is_person_name(text: str) -> bool:
    """Return True if text looks like a 2–4 word human name."""
    words = text.strip().split()
    return (2 <= len(words) <= 4
            and bool(_NAME_RE.match(text.strip()))
            and text[0].isupper())


def extract_leadership_cards(soup: BeautifulSoup) -> List[dict]:
    """Three-pass extraction for leadership person cards.

    Pass A: img[alt] + sibling <p> tags  (primary — works for any heading level,
            handles Next.js Tailwind CSS card pattern where names are <p> not <h3>)
    Pass B: any h2/h3/h4/h5 heading scan  (fallback for heading-based layouts)
    Pass C: consecutive <p> uppercase-role → Title-Case-name pattern  (final fallback)
    """
    records: List[dict] = []
    seen: set = set()

    # ── Pass A: img[alt] as primary name source ──────────────────────────────
    for img in soup.find_all("img"):
        alt = (img.get("alt") or "").strip()
        if not _is_person_name(alt):
            continue
        if _DECORATIVE_ALT_RE.match(alt):
            continue

        name = alt
        role = ""
        bio = ""
        parent = img.parent
        # Widen to grandparent if the immediate parent has no <p> children
        ps = parent.find_all("p", recursive=True) if parent else []
        if len(ps) < 1 and parent and parent.parent:
            parent = parent.parent
            ps = parent.find_all("p", recursive=True)

        role_found = False
        for p in ps:
            text = p.get_text(strip=True)
            if text and 3 <= len(text) <= 80:
                if not role_found:
                    role = text
                    role_found = True
                elif len(text) > 20 and text != text.upper():
                    bio = text
                    break

        key = (name, role)
        if key not in seen:
            seen.add(key)
            records.append({"name": name, "title": role, "bio": bio})

    if len(records) >= 2:
        return records

    # ── Pass B: any heading level h2–h5 scan ────────────────────────────────
    records = []
    seen = set()
    for level in range(2, 6):
        for heading in soup.find_all(f"h{level}"):
            name = heading.get_text(strip=True)
            if not _is_person_name(name):
                continue
            role = ""
            bio = ""
            sibling_p_count = 0
            for sibling in heading.next_siblings:
                if not hasattr(sibling, "name"):
                    continue
                if sibling.name == "p":
                    text = sibling.get_text(strip=True)
                    if text and len(text) > 5:
                        if sibling_p_count == 0:
                            role = text
                        elif sibling_p_count == 1 and len(text) > 20 and text != text.upper():
                            bio = text
                        sibling_p_count += 1
                        if sibling_p_count >= 2:
                            break
                if sibling.name in ("h1", "h2", "h3", "h4", "h5"):
                    break
            key = (name, role)
            if key not in seen:
                seen.add(key)
                records.append({"name": name, "title": role, "bio": bio})
        if len(records) >= 2:
            return records

    # ── Pass C: consecutive <p> uppercase-role → Title-Case-name pattern ─────
    records = []
    seen = set()
    all_ps = soup.find_all("p")
    i = 0
    while i < len(all_ps) - 1:
        p1 = all_ps[i].get_text(strip=True)
        p2 = all_ps[i + 1].get_text(strip=True)
        # p1 = role (uppercase, ≤80 chars), p2 = name (Title Case, 2–4 words)
        if (p1 == p1.upper() and 3 <= len(p1) <= 80
                and _is_person_name(p2)):
            bio = ""
            if i + 2 < len(all_ps):
                bio_candidate = all_ps[i + 2].get_text(strip=True)
                if len(bio_candidate) > 20 and bio_candidate != bio_candidate.upper():
                    bio = bio_candidate
            key = (p2, p1)
            if key not in seen:
                seen.add(key)
                records.append({"name": p2, "title": p1, "bio": bio})
            i += 3  # skip role + name + bio paragraph
            continue
        i += 1

    return records


def _extract_image_alt_texts(soup: BeautifulSoup,
                              min_words: int = 2,
                              max_words: int = 4) -> List[str]:
    """Extract person names from img[alt] on leadership/about pages.

    Only returns alt text that passes the _is_person_name() check (Title Case,
    2–4 alphabetic words) so decorative labels like 'hero background' are
    automatically excluded.
    """
    results = []
    seen: set = set()
    for img in soup.find_all("img"):
        alt = (img.get("alt") or "").strip()
        if not alt:
            continue
        words = alt.split()
        if not (min_words <= len(words) <= max_words):
            continue
        # Reject if any single word is a known decorative term
        if any(_DECORATIVE_ALT_RE.match(w) for w in words):
            continue
        if not _is_person_name(alt):
            continue
        if alt not in seen:
            seen.add(alt)
            results.append(alt)
    return results


def _extract_nextjs_data(soup: BeautifulSoup) -> dict:
    """Extract __NEXT_DATA__ JSON from Next.js pages. Returns {} if absent."""
    import json as _json
    script = soup.find("script", {"id": "__NEXT_DATA__"})
    if not script:
        return {}
    try:
        return _json.loads(script.get_text(strip=True))
    except (ValueError, AttributeError):
        return {}


def _extract_nextjs_urls(next_data: dict, base_url: str) -> List[str]:
    """Walk __NEXT_DATA__ looking for internal URL strings.

    Returns a list of absolute URLs found inside the JSON blob.  This is a
    third URL-discovery path (after <a> links and sitemap) that surfaces article
    URLs pre-loaded into the Next.js SSR payload even when the <a> tags are
    JS-rendered and therefore invisible to BeautifulSoup.
    """
    parsed_base = urlparse(base_url)
    base_domain = parsed_base.netloc.lower().removeprefix("www.")
    urls: List[str] = []
    _walk_for_urls(next_data, base_url, base_domain, urls, seen=set())
    return urls


_NEXTDATA_SKIP_PREFIXES = ("/api/", "/_next/", "/static/", "/cdn-cgi/")


def _walk_for_urls(obj, base_url: str, base_domain: str, results: list, seen: set, depth: int = 0) -> None:
    """Recursively walk JSON looking for internal path/URL strings."""
    if depth > 8:
        return
    if isinstance(obj, str):
        # Match strings that look like internal paths or full URLs
        if obj.startswith("/") and len(obj) > 1 and not obj.startswith("/_"):
            # Skip API routes, Next.js internals, and static assets — they have no page content
            if any(obj.startswith(p) for p in _NEXTDATA_SKIP_PREFIXES):
                return
            # Use origin only (scheme + netloc) to avoid doubled path construction when
            # base_url itself has a path (e.g. base_url = "https://host/resources/case-studies")
            _parsed_base = urlparse(base_url)
            _origin = f"{_parsed_base.scheme}://{_parsed_base.netloc}"
            abs_url = _origin + obj.split("?")[0].split("#")[0]
            if abs_url not in seen:
                seen.add(abs_url)
                results.append(abs_url)
        elif obj.startswith("http") and base_domain in obj:
            clean = obj.split("?")[0].split("#")[0]
            parsed_path = urlparse(clean).path
            if any(parsed_path.startswith(p) for p in _NEXTDATA_SKIP_PREFIXES):
                return
            if clean not in seen:
                seen.add(clean)
                results.append(clean)
    elif isinstance(obj, dict):
        for val in obj.values():
            _walk_for_urls(val, base_url, base_domain, results, seen, depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _walk_for_urls(item, base_url, base_domain, results, seen, depth + 1)


def _extract_article_content_from_nextjs(next_data: dict) -> Optional[str]:
    """Extract article body text from Next.js pageProps as a rescue path.

    For SSR/SSG pages the article content is pre-serialized in __NEXT_DATA__
    even before React hydrates the DOM. Returns plain text or None.
    """
    props = next_data.get("props", {}).get("pageProps", {})
    if not props:
        return None

    parts: list[str] = []

    def _walk(obj: object, depth: int = 0) -> None:
        if depth > 6 or not obj:
            return
        if isinstance(obj, str) and len(obj) > 10:
            if not obj.startswith(("http", "data:")) and "://" not in obj[:20]:
                parts.append(obj)
        elif isinstance(obj, dict):
            for val in obj.values():
                _walk(val, depth + 1)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item, depth + 1)

    _walk(props)

    seen: set[str] = set()
    deduped = [p.strip() for p in parts if p.strip() and p.strip() not in seen
               and not seen.add(p.strip())]  # type: ignore[func-returns-value]
    text = "\n\n".join(deduped)
    return text if len(text) > 80 else None


def _extract_persons_from_nextjs(next_data: dict) -> List[dict]:
    """Walk __NEXT_DATA__ pageProps looking for person arrays."""
    props = next_data.get("props", {}).get("pageProps", {})
    candidates: List[dict] = []
    _walk_for_persons(props, candidates)
    return candidates


def _walk_for_persons(obj, results: list, depth: int = 0) -> None:
    """Recursively walk a JSON structure looking for person-like dicts."""
    if depth > 5:
        return
    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict):
                name = (item.get("name") or item.get("fullName")
                        or item.get("personName") or "")
                role = (item.get("role") or item.get("title")
                        or item.get("position") or "")
                bio = (item.get("bio") or item.get("description") or item.get("summary")
                       or item.get("excerpt") or item.get("about") or "")
                if name and isinstance(name, str) and _is_person_name(name):
                    results.append({"name": name, "title": role, "bio": bio})
            else:
                _walk_for_persons(item, results, depth + 1)
    elif isinstance(obj, dict):
        for val in obj.values():
            _walk_for_persons(val, results, depth + 1)


def compute_content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
