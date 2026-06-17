"""Targeted re-crawl and re-ingest for a single URL.

Usage:
    python scripts/recrawl_page.py https://victorious-sea-0ad9c3c0f.7.azurestaticapps.net/ai-studio

    # Force Playwright rendering (for JS-heavy pages with tab components):
    python scripts/recrawl_page.py <URL> --playwright

Steps:
  1. Fetches the current live HTML for the URL (Playwright by default for JS-rendered pages)
  2. Runs it through the extractor + metadata extractor
  3. Updates pages.jsonl with the fresh content
  4. Rebuilds pages_enriched.jsonl via ContextMerger (reads all pages, fast file I/O)
  5. Deletes old pgvector chunks for the URL and re-ingests fresh ones
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s — %(message)s")
log = logging.getLogger("recrawl_page")

# URL path fragments that need Playwright (JS-rendered tab/carousel components)
_PLAYWRIGHT_PATTERNS = ["/industries", "/about-us", "/about", "/leadership", "/services"]

_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


# ── Step 1: Fetch ──────────────────────────────────────────────────────────────

def _needs_playwright(url: str) -> bool:
    """Return True if the URL likely has JS-rendered content requiring Playwright."""
    return any(pat in url for pat in _PLAYWRIGHT_PATTERNS)


async def _fetch_with_playwright(url: str) -> str:
    """Fetch fully-rendered HTML using Playwright.

    After the page loads, iterates over ALL tab triggers ([role='tab']) and
    clicks each one so their panel content is injected into the DOM before
    we snapshot the HTML.  This captures every tab panel (e.g. the three
    solution cards on industry pages) rather than only the first active one.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        log.warning("playwright not installed — falling back to requests. "
                    "Run: pip install playwright && playwright install chromium")
        return _fetch_with_requests(url)

    log.info("Playwright rendering %s …", url)
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent=_USER_AGENT)
        page = await context.new_page()
        try:
            await page.goto(url, timeout=30_000, wait_until="networkidle")

            # Click every tab trigger so inactive panel content enters the DOM
            tab_triggers = await page.query_selector_all('[role="tab"]')
            if tab_triggers:
                log.info("  Found %d tab triggers — clicking each to reveal content", len(tab_triggers))
                for trigger in tab_triggers:
                    try:
                        await trigger.click()
                        await page.wait_for_timeout(300)
                    except Exception:
                        pass  # non-fatal — some triggers may be decorative

            # Also try Radix-style data-state triggers
            radix_triggers = await page.query_selector_all('[data-radix-collection-item]')
            if radix_triggers and not tab_triggers:
                for trigger in radix_triggers:
                    try:
                        await trigger.click()
                        await page.wait_for_timeout(300)
                    except Exception:
                        pass

            html = await page.content()
            log.info("  Playwright fetched %d chars of HTML", len(html))
            return html
        finally:
            await context.close()
            await browser.close()


def _fetch_with_requests(url: str) -> str:
    import requests
    resp = requests.get(url, headers={"User-Agent": _USER_AGENT}, timeout=20)
    resp.raise_for_status()
    return resp.text


def fetch_html(url: str, force_playwright: bool = False) -> str:
    """Fetch page HTML.  Uses Playwright for JS-heavy URLs; requests otherwise."""
    if force_playwright or _needs_playwright(url):
        return asyncio.get_event_loop().run_until_complete(_fetch_with_playwright(url))
    return _fetch_with_requests(url)


# ── Step 2 & 3: Extract + update pages.jsonl ──────────────────────────────────

def recrawl_page(url: str, pages_jsonl: Path, force_playwright: bool = False) -> None:
    from crawler.extractors.content_extractor import extract_content
    from crawler.extractors.metadata_extractor import extract_metadata
    from bs4 import BeautifulSoup

    log.info("Fetching %s …", url)
    html = fetch_html(url, force_playwright=force_playwright)

    soup = BeautifulSoup(html, "lxml")
    metadata = extract_metadata(soup, url, depth=0)
    content, links = extract_content(html, url)

    ft = content.full_text
    log.info(
        "Extracted: page_type=%s  full_text=%d chars  headings=%d",
        metadata.page_type, len(ft), len(content.headings),
    )

    for name in ["NanoVox", "IntelliForge", "SentiCore"]:
        idx = ft.find(name)
        if idx >= 0:
            snippet = ft[max(0, idx - 40):idx + 150].replace("\n", " ")
            log.info("  ✓ %-15s → …%s…", name, snippet)
        else:
            log.warning("  ✗ %-15s NOT FOUND in extracted text", name)

    new_record = {
        "id": url,
        "url": url,
        "parent_url": None,
        "crawled_at": datetime.now(timezone.utc).isoformat(),
        "content_hash": hashlib.sha256(ft[:2000].encode()).hexdigest(),
        "metadata": metadata.model_dump(),
        "content": content.model_dump(),
        "links": {
            "internal": links.internal,
            "internal_with_text": links.internal_with_text,
        },
        "crawl_status": "success",
    }

    lines = []
    replaced = False
    if pages_jsonl.exists():
        with open(pages_jsonl) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    page = json.loads(line)
                    if page.get("url") == url:
                        lines.append(json.dumps(new_record))
                        replaced = True
                        log.info("Replaced existing entry in pages.jsonl for %s", url)
                    else:
                        lines.append(line)
                except json.JSONDecodeError:
                    lines.append(line)

    if not replaced:
        lines.append(json.dumps(new_record))
        log.info("Appended new entry to pages.jsonl for %s", url)

    with open(pages_jsonl, "w") as f:
        for line in lines:
            f.write(line + "\n")

    log.info("pages.jsonl updated (%d pages total)", len(lines))


# ── Step 4: Re-build pages_enriched.jsonl ─────────────────────────────────────

def rebuild_enriched(data_dir: Path) -> None:
    from crawler.graph.context_merger import ContextMerger
    log.info("Rebuilding pages_enriched.jsonl via ContextMerger …")
    merger = ContextMerger(str(data_dir))
    count = merger.build_enriched_documents()
    log.info("pages_enriched.jsonl rebuilt (%d docs)", count)


# ── Step 5: Re-ingest into pgvector ───────────────────────────────────────────

async def reingest(url: str) -> None:
    from chatbot.ingestion.pipeline import reingest_url
    result = await reingest_url(url)
    if "error" in result:
        log.error("Re-ingestion failed: %s", result["error"])
    else:
        log.info("Re-ingestion complete: %d chunks indexed for %s", result["indexed"], url)


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="URL to re-crawl and re-ingest")
    parser.add_argument(
        "--data-dir",
        default="data/crawled",
        help="Directory containing pages.jsonl and pages_enriched.jsonl (default: data/crawled)",
    )
    parser.add_argument(
        "--skip-ingest",
        action="store_true",
        help="Update JSONL files only; skip pgvector ingestion (useful for testing extraction)",
    )
    parser.add_argument(
        "--playwright",
        action="store_true",
        help="Force Playwright rendering even for URLs not in the default JS-pattern list.",
    )
    args = parser.parse_args()

    data_dir = Path(args.data_dir)

    # 1 + 2 + 3: fetch, extract, update pages.jsonl
    recrawl_page(args.url, data_dir / "pages.jsonl", force_playwright=args.playwright)

    # 4: rebuild pages_enriched.jsonl
    rebuild_enriched(data_dir)

    # 5: re-ingest into pgvector
    if not args.skip_ingest:
        log.info("Re-ingesting into pgvector …")
        asyncio.run(reingest(args.url))
    else:
        log.info("Skipping pgvector ingest (--skip-ingest).")

    log.info("Done. Restart the chatbot server to clear any in-process caches.")


if __name__ == "__main__":
    main()
