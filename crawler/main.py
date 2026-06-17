"""Crawler entry point — concurrent graph traversal with parent-child tracking."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from crawler.config import CrawlerConfig, load_config
from crawler.crawler.playwright_crawler import BrowserUnavailableError
from crawler.crawler.requests_crawler import RequestsCrawler
from crawler.extractors.content_extractor import (
    _remove_boilerplate,
    compute_content_hash,
    extract_content,
    rebuild_full_text_with_ocr,
)
from crawler.extractors.link_extractor import is_same_domain, matches_skip_pattern
from crawler.extractors.metadata_extractor import extract_metadata
from crawler.graph.context_merger import ContextMerger
from crawler.graph.graph_builder import GraphBuilder
from crawler.graph.relationship_store import RelationshipStore
from crawler.memory_diagnostics import collect_process_tree_metrics, log_memory
from crawler.models import CrawledDocument, FailedPage, FrontierEntry, OcrBlock
from crawler.processors.cleaner import clean_document
from crawler.processors.deduplicator import Deduplicator
from crawler.processors.validator import meets_quality_threshold
from crawler.storage.failed_store import FailedStore
from crawler.storage.json_store import JsonStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
log = logging.getLogger(__name__)


def _is_listing_url(url: str, listing_patterns: list[str]) -> bool:
    """Exact-match check — prevents article slugs from being treated as listing pages."""
    path = urlparse(url).path.rstrip("/")
    return any(path == pat.rstrip("/") for pat in listing_patterns)


_ARTICLE_PATH_PREFIXES = (
    "/resources/insights/",
    "/resources/case-studies/",
    "/leadership",
    "/about-us",
    "/ai-studio/accelerator/",
)

_LISTING_ARTICLE_PATTERNS: dict[str, str] = {
    "/resources/insights": "/resources/insights/",
    "/resources/case-studies": "/resources/case-studies/",
}


def _is_article_url(url: str) -> bool:
    path = urlparse(url).path
    return any(path.startswith(p) for p in _ARTICLE_PATH_PREFIXES)


def _wants_playwright(
    url: str,
    force_pw: bool,
    is_listing_page: bool,
    playwright_patterns: list[str],
    render_mode: str,
) -> bool:
    """True if this URL *should* be rendered via Playwright, independent of
    whether a Playwright browser is actually available right now.

    Used both to choose the fetch method (when a browser is available) and,
    when it is not (`pw_crawler is None`), to detect and count pages that
    are being silently degraded to a plain HTTP fetch — the exact failure
    mode that let Azure crawls "succeed" while quietly skipping most
    JS-rendered content.
    """
    return (
        force_pw
        or is_listing_page
        or any(pat in url for pat in playwright_patterns)
        or render_mode == "playwright"
    )


def _get_process_rss_mb() -> Optional[float]:
    """Return this process's resident memory in MB, or None if unavailable.

    Historically this read /proc/self/status directly, which is Linux-only —
    it silently returned None on macOS dev with no indication why, which is
    exactly what produced the "baseline_rss=unknown" / "final_rss=unknown"
    log lines this module's memory diagnostics now fix. Delegates to
    crawler.memory_diagnostics, which prefers psutil (cross-platform) and
    falls back to the stdlib `resource` module, always with an explicit
    `error` reason attached when something can't be measured. Kept as a
    thin wrapper for the one remaining internal caller below
    (_maybe_restart_playwright_browser) — the memory-restart *threshold
    logic* is unchanged, only the accuracy of the RSS reading feeding it
    improves (it now also works on macOS, not just Linux).
    """
    return collect_process_tree_metrics().get("parent_rss_mb")


async def parse_sitemap(base_url: str, crawler: RequestsCrawler) -> list[str]:
    """Parse sitemap, recursing into sitemap index entries."""
    page_urls: list[str] = []

    async def _fetch_and_parse(sitemap_url: str) -> None:
        try:
            xml = await crawler.fetch(sitemap_url)
            soup = BeautifulSoup(xml, "lxml-xml")
        except Exception as e:
            log.debug(f"Sitemap fetch failed ({sitemap_url}): {e}")
            return

        if soup.find("sitemapindex"):
            for loc in soup.find_all("loc"):
                child_url = loc.get_text(strip=True)
                if child_url and child_url != sitemap_url:
                    await _fetch_and_parse(child_url)
        else:
            for loc in soup.find_all("loc"):
                url = loc.get_text(strip=True)
                if url and is_same_domain(url, base_url):
                    page_urls.append(url)

    for path in ["/sitemap.xml", "/sitemap_index.xml"]:
        await _fetch_and_parse(base_url.rstrip("/") + path)
        if page_urls:
            log.info(f"Sitemap seeded {len(page_urls)} URLs")
            break

    return page_urls


async def crawl(
    config: Optional[CrawlerConfig] = None,
    extra_seeds: Optional[list[str]] = None,
    seeds_only: bool = False,
) -> dict:
    """Main crawl entrypoint. Returns crawl metadata dict.

    extra_seeds: additional URLs to enqueue alongside the default seeds.
    seeds_only:  when True, skip sitemap + base_url seeding and crawl only
                 the URLs provided in `extra_seeds`.
    """
    if config is None:
        config = load_config()

    output_dir = config.output_dir
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    run_id = str(uuid.uuid4())
    started_at = datetime.utcnow()

    # ── Memory diagnostics (observational only — see crawler/memory_diagnostics.py) ──
    _peak_parent_rss_mb = 0.0
    _peak_total_tree_rss_mb = 0.0

    def _track_memory(stage: str) -> dict:
        nonlocal _peak_parent_rss_mb, _peak_total_tree_rss_mb
        metrics = log_memory(stage)
        if metrics.get("parent_rss_mb") is not None:
            _peak_parent_rss_mb = max(_peak_parent_rss_mb, metrics["parent_rss_mb"])
        if metrics.get("total_tree_rss_mb") is not None:
            _peak_total_tree_rss_mb = max(_peak_total_tree_rss_mb, metrics["total_tree_rss_mb"])
        return metrics

    _track_memory("crawler_startup")

    visited: set[str] = set()
    visited_lock = asyncio.Lock()
    quality_filtered = 0
    skipped_duplicate = 0
    max_depth_seen = 0

    dedup = Deduplicator()
    graph_builder = GraphBuilder()
    json_store = JsonStore(output_dir)
    failed_store = FailedStore(output_dir)

    queue: asyncio.PriorityQueue = asyncio.PriorityQueue()

    playwright_patterns = getattr(config, "playwright_page_patterns", [])
    listing_patterns = getattr(config, "listing_page_patterns", [])
    extra_delay_ms = getattr(config, "playwright_extra_delay_ms", 3000)

    # Periodic + memory-triggered Playwright browser restart (OOM mitigation).
    # One Chromium instance otherwise lives for the entire crawl job and its
    # memory (cache, detached frames, leaked listeners) only grows — on a
    # constrained Azure App Service plan sharing the instance with 2-4
    # Gunicorn workers, that growth can trigger an OS OOM-kill mid-crawl,
    # silently truncating the run. Restarting the browser bounds the growth;
    # restarting the helper count is intentionally conservative (every 25
    # pages) since a restart costs ~1-2s of relaunch time.
    _pw_pages_since_restart = 0
    _pw_restart_lock = asyncio.Lock()
    _pw_max_pages_per_browser = getattr(config, "playwright_max_pages_per_browser", 25)
    _pw_memory_restart_mb = getattr(config, "playwright_memory_restart_mb", 700)

    async def _maybe_restart_playwright_browser() -> None:
        """Called after every Playwright-driven fetch attempt (success or failure).

        Not safe to call concurrently with an in-flight fetch on the same
        browser — fine while config.concurrency stays at 1 (current default
        after the earlier Azure fix), but if concurrency is ever raised this
        needs a barrier that waits for in-flight fetches to drain before
        swapping the browser out from under them.
        """
        nonlocal _pw_pages_since_restart
        if pw_crawler is None:
            return
        async with _pw_restart_lock:
            _pw_pages_since_restart += 1
            rss_mb = _get_process_rss_mb()
            if _pw_pages_since_restart >= _pw_max_pages_per_browser:
                log.info(
                    "Restarting Playwright browser after %d pages (periodic, rss=%s)",
                    _pw_pages_since_restart,
                    f"{rss_mb:.0f}MB" if rss_mb is not None else "unknown",
                )
                _track_memory("before_browser_restart")
                await pw_crawler.restart_browser()
                _track_memory("after_browser_restart")
                _pw_pages_since_restart = 0
            elif rss_mb is not None and rss_mb >= _pw_memory_restart_mb:
                log.warning(
                    "Process RSS %.0fMB >= restart threshold %.0fMB — restarting "
                    "Playwright browser proactively to avoid an OS OOM-kill",
                    rss_mb, _pw_memory_restart_mb,
                )
                _track_memory("before_browser_restart")
                await pw_crawler.restart_browser()
                _track_memory("after_browser_restart")
                _pw_pages_since_restart = 0

    pw_crawler = None
    playwright_launch_error: Optional[str] = None
    pages_degraded_no_playwright = 0
    try:
        from crawler.crawler.playwright_crawler import PlaywrightCrawler as _PWC
        if playwright_patterns:
            _track_memory("before_playwright_launch")
            pw_crawler = _PWC(
                user_agent=config.user_agent,
                timeout=config.request_timeout,
                nav_timeout=getattr(config, "nav_timeout", 30),
                nav_wait_until=getattr(config, "nav_wait_until", "load"),
                content_stable_selector=getattr(
                    config, "content_stable_selector",
                    "main, article, [class*='content'], body"
                ),
                scroll_for_lazy=getattr(config, "scroll_for_lazy", True),
                max_retries=config.max_retries,
            )
            await pw_crawler.__aenter__()
            log.info("CHROMIUM LAUNCH OK — Playwright crawler initialised for patterns: %s", playwright_patterns)
            _track_memory("after_playwright_launch")
    except Exception as _pw_err:
        # This must never be a quiet degrade: if Chromium can't launch, every
        # JS-rendered page on a Next.js/SPA site gets fetched as plain HTML
        # instead, typically a near-empty client-render shell — which then
        # either gets silently treated as "duplicate content" (every shell
        # hashes the same) or padded out as a real but thin page. Both look
        # like a normal completed crawl unless this is logged loudly and
        # carried through to the result metadata (playwright_launch_error /
        # crawl_degraded below), which is what /admin/crawl/status surfaces.
        playwright_launch_error = f"{type(_pw_err).__name__}: {_pw_err}"
        log.error(
            "CHROMIUM LAUNCH FAILED — %s. JS-rendered pages (patterns=%s) will be fetched via "
            "plain HTTP and will likely come back thin/empty for Next.js/SPA content. This run "
            "will be marked crawl_degraded=true in crawl_metadata.json. Check that Playwright "
            "and Chromium are installed (playwright install chromium) and that all required OS "
            "shared libraries are present (see startup.sh).",
            playwright_launch_error, playwright_patterns,
            exc_info=True,
        )
        pw_crawler = None

    async with RequestsCrawler(
        user_agent=config.user_agent,
        timeout=config.request_timeout,
        max_retries=config.max_retries,
    ) as req_crawler:

        # ── Seed queue ──────────────────────────────────────────────────────
        if not seeds_only:
            sitemap_urls = await parse_sitemap(config.base_url, req_crawler)
            for url in sitemap_urls:
                await queue.put(FrontierEntry(priority=0, url=url, parent_url=None, depth=0))
            await queue.put(FrontierEntry(priority=0, url=config.base_url, parent_url=None, depth=0))

            for path in getattr(config, "listing_seed_urls", []):
                seed_url = config.base_url.rstrip("/") + path
                # force_playwright=True so hub routes navigate via browser even if they
                # 404 on plain HTTP (Next.js client-side routing)
                await queue.put(FrontierEntry(
                    priority=0, url=seed_url, parent_url=None, depth=0,
                    force_playwright=True,
                ))
                log.info("Seeded: %s", seed_url)

        for url in extra_seeds or []:
            await queue.put(FrontierEntry(priority=0, url=url, parent_url=None, depth=0))

        # ── Per-URL processing coroutine ────────────────────────────────────
        async def _process(entry: FrontierEntry) -> None:
            nonlocal max_depth_seen, quality_filtered, skipped_duplicate, pages_degraded_no_playwright

            url = entry.url
            parent_url = entry.parent_url
            depth = entry.depth
            force_pw = entry.force_playwright

            # Deduplicate and guard under lock
            async with visited_lock:
                if url in visited:
                    return
                if not is_same_domain(url, config.base_url):
                    log.debug("SKIP domain_mismatch url=%s", url)
                    return
                if matches_skip_pattern(
                    url, config.skip_paths, config.skip_extensions,
                    getattr(config, "skip_path_patterns", None)
                ):
                    log.debug("SKIP skip_pattern url=%s", url)
                    return
                if len(visited) >= config.max_pages:
                    return
                visited.add(url)
                max_depth_seen = max(max_depth_seen, depth)

            if parent_url:
                graph_builder.add_edge(parent_url, url, entry.link_text, depth)

            # Choose fetcher (C-6: exact-match for listing pages; C-4: force_playwright)
            is_listing_page = _is_listing_url(url, listing_patterns)
            # settings.yaml documents render_mode: "playwright" as forcing Playwright
            # for every page, but until now this condition never checked render_mode
            # at all — pages outside playwright_page_patterns (most importantly
            # config.base_url / the homepage itself, the very first seed, which
            # matches none of the listed prefixes) silently fell through to plain
            # requests. The "auto-fallback" thin-content detector below can't catch
            # this either, since it's gated on render_mode == "auto" specifically.
            # On a Next.js SPA, a requests-only homepage fetch can return a
            # near-empty client-render shell with few/no real nav links, which caps
            # how much of the site the BFS frontier can ever reach from that seed.
            _wants_pw = _wants_playwright(
                url, force_pw, is_listing_page, playwright_patterns,
                getattr(config, "render_mode", "auto"),
            )
            use_playwright = pw_crawler is not None and _wants_pw
            if _wants_pw and pw_crawler is None:
                pages_degraded_no_playwright += 1
                log.warning(
                    "DEGRADED no_playwright url=%s — Chromium is unavailable; this page needed "
                    "JS rendering but will be fetched via plain HTTP and may come back thin or "
                    "empty (see CHROMIUM LAUNCH FAILED at crawl start).",
                    url,
                )
            if use_playwright:
                log.debug("Using Playwright for %s (listing=%s, forced=%s)", url, is_listing_page, force_pw)

            # ── Fetch ───────────────────────────────────────────────────────
            html: str = ""
            _fetch_start = time.monotonic()
            _fetch_method = "playwright_paginated" if (use_playwright and is_listing_page) else (
                "playwright" if use_playwright else "requests"
            )
            try:
                if use_playwright and is_listing_page:
                    load_more_sel = getattr(config, "load_more_selector", "")
                    _art_pat = next(
                        (v for k, v in _LISTING_ARTICLE_PATTERNS.items() if k in url), ""
                    )
                    html = await pw_crawler.fetch_paginated(
                        url,
                        load_more_selector=load_more_sel,
                        max_pages=getattr(config, "pagination_max_pages", 20),
                        extra_delay_ms=extra_delay_ms,
                        article_link_pattern=_art_pat,
                        max_transient_errors=getattr(config, "pagination_max_transient_errors", 5),
                    )
                elif use_playwright:
                    html = await pw_crawler.fetch(
                        url,
                        extra_wait_ms=extra_delay_ms,
                        is_article=_is_article_url(url),
                    )
                else:
                    html = await req_crawler.fetch(url)

                log.info(
                    "FETCH ok url=%s method=%s elapsed_ms=%d",
                    url, _fetch_method, int((time.monotonic() - _fetch_start) * 1000),
                )

                if use_playwright:
                    await _maybe_restart_playwright_browser()

                # Auto-fallback: detect Next.js empty shells (C-3)
                if (
                    not use_playwright
                    and pw_crawler is not None
                    and getattr(config, "render_mode", "auto") == "auto"
                ):
                    _probe_soup = BeautifulSoup(html, "lxml")
                    _remove_boilerplate(_probe_soup)
                    _probe = _probe_soup.get_text(separator=" ", strip=True)
                    _is_nextjs_shell = '"__NEXT_DATA__"' in html and len(_probe) < 500
                    if _is_nextjs_shell or len(_probe) < config.min_content_length:
                        log.debug(
                            "Auto-fallback to Playwright (thin=%d, nextjs_shell=%s): %s",
                            len(_probe), _is_nextjs_shell, url,
                        )
                        try:
                            html = await pw_crawler.fetch(
                                url,
                                extra_wait_ms=extra_delay_ms,
                                is_article=_is_article_url(url),
                            )
                            use_playwright = True
                            await _maybe_restart_playwright_browser()
                        except Exception as _pw_err:
                            log.debug("Playwright fallback failed for %s: %s", url, _pw_err)

            except BrowserUnavailableError as browser_err:
                # The browser is dead and a restart attempt already failed inside
                # PlaywrightCrawler — per the Azure root-cause fix, this must NOT
                # fall through to the plain-HTTP fallback path below, since that
                # would silently index unrendered content for a page that needs
                # JS, indistinguishable from a normal successful crawl. Mark it
                # failed outright instead.
                _elapsed_ms = int((time.monotonic() - _fetch_start) * 1000)
                log.error(
                    "FETCH failed url=%s method=%s elapsed_ms=%d reason=browser_unavailable "
                    "error=%s — marking page failed (no HTTP fallback for a browser-crash case)",
                    url, _fetch_method, _elapsed_ms, browser_err,
                )
                failed_store.append(FailedPage(
                    url=url, parent_url=parent_url,
                    error_code=None,
                    error_message=f"playwright browser unavailable: {browser_err}",
                    retry_count=config.max_retries,
                ))
                return

            except Exception as pw_or_req_err:
                _nav_wait_used = getattr(config, "nav_wait_until", "load")
                _nav_to_used = getattr(config, "nav_timeout", 30) * 1000
                _elapsed_ms = int((time.monotonic() - _fetch_start) * 1000)
                _timeout_suspected = (
                    "timeout" in str(pw_or_req_err).lower() or _elapsed_ms >= _nav_to_used
                )
                log.warning(
                    "FETCH failed url=%s method=%s elapsed_ms=%d timeout_suspected=%s error=%s",
                    url, _fetch_method, _elapsed_ms, _timeout_suspected, pw_or_req_err,
                )

                if use_playwright:
                    log.warning(
                        "Playwright failed | url=%s | wait_until=%s | timeout=%dms | error=%s"
                        " — attempting HTTP fallback",
                        url, _nav_wait_used, _nav_to_used, pw_or_req_err,
                    )
                    try:
                        html = await req_crawler.fetch(url)
                        use_playwright = False
                        log.info("HTTP fallback succeeded for %s", url)
                        soup = BeautifulSoup(html, "lxml")
                        content, links = extract_content(html, url)
                        metadata = extract_metadata(soup, url, depth)
                        content_hash = compute_content_hash(content.full_text)
                        doc = CrawledDocument(
                            url=url, parent_url=parent_url,
                            content_hash=content_hash, metadata=metadata,
                            content=content, links=links, crawl_status="success",
                        )
                        doc = clean_document(doc)
                        if not meets_quality_threshold(doc, config):
                            quality_filtered += 1
                            log.info(
                                "QUALITY thin_content (HTTP fallback) url=%s chars=%d "
                                "reason=below_min_content_length(%d); Playwright failed for this "
                                "page and the HTTP fallback also returned thin content",
                                url, len(doc.content.full_text), config.min_content_length,
                            )
                        if dedup.check_and_add(content_hash):
                            skipped_duplicate += 1
                            log.info(
                                "SKIP duplicate_content (HTTP fallback) url=%s hash=%s content_chars=%d",
                                url, content_hash[:12], len(doc.content.full_text),
                            )
                        else:
                            json_store.append(doc)
                            log.info("[%d] Crawled via HTTP fallback (depth=%d): %s",
                                     len(visited), depth, url)
                            if json_store.count % 5 == 0:
                                _track_memory("every_5_pages")
                        if depth < config.max_depth:
                            for link_url, link_text in links.internal_with_text:
                                async with visited_lock:
                                    already = link_url in visited
                                if not already:
                                    await queue.put(FrontierEntry(
                                        priority=depth + 1, url=link_url,
                                        parent_url=url, depth=depth + 1, link_text=link_text,
                                    ))
                        await asyncio.sleep(config.politeness_delay_ms / 1000)
                        return
                    except Exception as http_err:
                        err_code = getattr(getattr(http_err, "response", None), "status_code", None)
                        failed_store.append(FailedPage(
                            url=url, parent_url=parent_url,
                            error_code=err_code,
                            error_message=f"playwright={pw_or_req_err}; http={http_err}",
                            retry_count=config.max_retries,
                        ))
                        log.warning(
                            "Both methods failed | url=%s | pw=%s | http=%s",
                            url, pw_or_req_err, http_err,
                        )
                        return
                else:
                    err_code = getattr(
                        getattr(pw_or_req_err, "response", None), "status_code", None
                    )
                    failed_store.append(FailedPage(
                        url=url, parent_url=parent_url,
                        error_code=err_code,
                        error_message=str(pw_or_req_err),
                        retry_count=config.max_retries,
                    ))
                    log.warning("Failed to fetch %s: %s", url, pw_or_req_err)
                    return

            # Playwright returns "" for HTTP 404 pages — skip without saving
            if not html.strip():
                log.warning("SKIP empty_response (likely 404) url=%s parent=%s", url, parent_url)
                failed_store.append(FailedPage(
                    url=url, parent_url=parent_url,
                    error_code=404,
                    error_message="empty HTML response (HTTP 404)",
                    retry_count=0,
                ))
                await asyncio.sleep(config.politeness_delay_ms / 1000)
                return

            # ── Extract ─────────────────────────────────────────────────────
            # Everything from here through clean_document() used to be
            # unguarded. Any exception (bad encoding, a malformed-HTML edge
            # case in BeautifulSoup/lxml, etc.) fell through to _worker()'s
            # outer `except Exception: log.error(...)` — which recorded the
            # page nowhere (not failed_store, not json_store, not dedup) and
            # — critically — never reached the child-link enqueue below, so
            # that page's entire link subtree silently disappeared from
            # discovery too. This was indistinguishable from a clean run
            # (total_pages_failed stayed 0) while total_pages_visited and
            # total_pages_crawled quietly diverged. Catching it here makes
            # these failures show up in failed_store / the log stream instead
            # of vanishing.
            try:
                soup = BeautifulSoup(html, "lxml")
                content, links = extract_content(html, url)
                metadata = extract_metadata(soup, url, depth)
                content_hash = compute_content_hash(content.full_text)

                doc = CrawledDocument(
                    url=url, parent_url=parent_url,
                    content_hash=content_hash, metadata=metadata,
                    content=content, links=links, crawl_status="success",
                )

                # OCR enrichment
                if (
                    getattr(config, "ocr_enabled", False)
                    and any(pat in url for pat in playwright_patterns)
                ):
                    try:
                        from crawler.extractors.image_ocr_extractor import extract_ocr_blocks
                        from pathlib import Path as _Path
                        ocr_cache = _Path(config.ocr_cache_dir) if getattr(config, "ocr_cache_dir", None) else None
                        raw_ocr = await extract_ocr_blocks(
                            html, url, config.base_url,
                            ocr_cache_dir=ocr_cache,
                            timeout=getattr(config, "ocr_timeout", 15),
                        )
                        if raw_ocr:
                            doc.content.ocr_blocks = [OcrBlock(**b) for b in raw_ocr]
                            ordered_blocks, full_text = rebuild_full_text_with_ocr(html, raw_ocr)
                            doc.content.ordered_blocks = ordered_blocks
                            doc.content.full_text = full_text
                            content_hash = compute_content_hash(full_text)
                            doc.content_hash = content_hash
                            log.info("OCR enriched %s with %d blocks", url, len(raw_ocr))
                    except Exception as exc:
                        log.warning("OCR enrichment failed for %s (non-fatal): %s", url, exc)

                doc = clean_document(doc)
            except Exception as extract_err:
                failed_store.append(FailedPage(
                    url=url, parent_url=parent_url,
                    error_code=None,
                    error_message=f"extraction failed: {extract_err}",
                    retry_count=0,
                ))
                log.warning("Extraction failed for %s: %s", url, extract_err)
                await asyncio.sleep(config.politeness_delay_ms / 1000)
                return

            # Quality is observability-only (config.min_content_length default 0) —
            # flag thin/likely-unrendered pages (e.g. JS shells when Playwright is
            # unavailable) without blocking the save, so the gap between
            # total_pages_visited and total_pages_crawled is explainable instead
            # of silently absorbed into the duplicate-content bucket below.
            if not meets_quality_threshold(doc, config):
                quality_filtered += 1
                _thin_reason = f"below_min_content_length({config.min_content_length})"
                if pw_crawler is None and _wants_pw:
                    _thin_reason += (
                        " — Chromium unavailable, page needed JS rendering but was fetched via "
                        "plain HTTP"
                    )
                log.info(
                    "QUALITY thin_content url=%s chars=%d reason=%s",
                    url, len(doc.content.full_text), _thin_reason,
                )

            # Dedup by content hash — skip only if exact duplicate content already saved.
            # Tracked via an explicit counter (not dedup.count - json_store.count, which
            # is always 0 since every check_and_add() that returns False is immediately
            # followed by a json_store.append() below — that subtraction can never
            # reveal a real duplicate count).
            if dedup.check_and_add(content_hash):
                skipped_duplicate += 1
                log.info(
                    "SKIP duplicate_content url=%s hash=%s content_chars=%d",
                    url, content_hash[:12], len(doc.content.full_text),
                )
                await asyncio.sleep(config.politeness_delay_ms / 1000)
                return

            # Save unconditionally — every visited URL with a non-duplicate response is persisted
            json_store.append(doc)
            log.info("[%d] Crawled (depth=%d): %s", len(visited), depth, url)
            if json_store.count % 5 == 0:
                _track_memory("every_5_pages")

            # Enqueue discovered links
            if depth < config.max_depth:
                for link_url, link_text in links.internal_with_text:
                    async with visited_lock:
                        already = link_url in visited
                    if not already:
                        await queue.put(FrontierEntry(
                            priority=depth + 1, url=link_url,
                            parent_url=url, depth=depth + 1, link_text=link_text,
                        ))

            await asyncio.sleep(config.politeness_delay_ms / 1000)

        # ── Concurrent worker pool (C-1) ────────────────────────────────────
        async def _worker() -> None:
            while True:
                entry = await queue.get()
                try:
                    await _process(entry)
                except Exception as exc:
                    log.error("Unhandled worker error processing %s: %s", entry.url, exc)
                finally:
                    queue.task_done()

        n_workers = max(1, getattr(config, "concurrency", 5))
        workers = [asyncio.create_task(_worker()) for _ in range(n_workers)]
        log.info("Started %d concurrent crawl workers", n_workers)

        await queue.join()

        for w in workers:
            w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)

    # ── Shut down Playwright ────────────────────────────────────────────────
    if pw_crawler is not None:
        try:
            await pw_crawler.__aexit__(None, None, None)
        except Exception:
            pass

    # ── Persist graph ───────────────────────────────────────────────────────
    rel_store = RelationshipStore(output_dir)
    rel_store.write(graph_builder.edges)

    merger = ContextMerger(output_dir)
    enriched_count = merger.build_enriched_documents()

    try:
        from crawler.analyzers.site_analyzer import SiteAnalyzer
        analyzer = SiteAnalyzer(output_dir=output_dir, base_url=config.base_url)
        # Writes site_metadata.pending.json only. We intentionally do NOT
        # reload SiteMetadataRegistry here — crawling must stay fully
        # independent of what the live chatbot serves. The pending metadata
        # is only promoted to the canonical site_metadata.json (and the
        # registry reloaded) by a successful ingestion run.
        analyzer.analyze()
    except Exception as exc:
        log.warning("SiteAnalyzer failed (non-fatal): %s", exc)

    finished_at = datetime.utcnow()
    total_chars = sum(len(doc.content.full_text) for doc in _load_jsonl(
        Path(output_dir) / "pages.jsonl"
    ))

    _final_memory = _track_memory("crawl_completion")

    metadata_out = {
        "run_id": run_id,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "base_url": config.base_url,
        "total_urls_found": queue.qsize() + len(visited),
        "total_pages_crawled": json_store.count,
        "total_pages_failed": failed_store.count,
        "total_pages_quality_filtered": quality_filtered,
        "total_pages_skipped_duplicate": skipped_duplicate,
        "total_pages_visited": len(visited),
        "total_graph_edges": graph_builder.edge_count,
        "max_depth_reached": max_depth_seen,
        "total_chars_extracted": total_chars,
        "enrichment_run": True,
        "enriched_docs": enriched_count,
        # Observability for the Azure-vs-localhost crawl-count gap: a crawl
        # can finish "successfully" (no exception, terminal status written)
        # while still having silently degraded every JS-rendered page to a
        # plain HTTP fetch if Chromium never launched. These fields make
        # that state visible in /admin/crawl/status's last_result instead of
        # only showing up as a smaller total_pages_crawled with no obvious
        # cause.
        "playwright_available": pw_crawler is not None,
        "playwright_launch_error": playwright_launch_error,
        "pages_degraded_no_playwright": pages_degraded_no_playwright,
        "crawl_degraded": bool(playwright_launch_error) or pages_degraded_no_playwright > 0,
        # Diagnostic-only memory metrics (crawler/memory_diagnostics.py) — surfaced
        # here so crawl_runner.py can log a [MEMORY_SUMMARY] without duplicating
        # peak-tracking state. Does not affect crawl behavior.
        "peak_parent_rss_mb": _peak_parent_rss_mb or None,
        "peak_total_tree_rss_mb": _peak_total_tree_rss_mb or None,
        "final_parent_rss_mb": _final_memory.get("parent_rss_mb"),
        "final_total_tree_rss_mb": _final_memory.get("total_tree_rss_mb"),
        "memory_error": _final_memory.get("error"),
    }

    metadata_path = Path(output_dir) / "crawl_metadata.json"
    with open(metadata_path, "w") as f:
        json.dump(metadata_out, f, indent=2)

    if metadata_out["crawl_degraded"]:
        log.error(
            "CRAWL DEGRADED — playwright_launch_error=%s, %d page(s) fetched without Playwright "
            "despite needing JS rendering. Pages: %d, Edges: %d. This run completed without "
            "raising, but is NOT equivalent to a normal crawl — see crawl_metadata.json.",
            playwright_launch_error, pages_degraded_no_playwright,
            json_store.count, graph_builder.edge_count,
        )
    else:
        log.info("Crawl complete. Pages: %d, Edges: %d", json_store.count, graph_builder.edge_count)
    return metadata_out


def _load_jsonl(path: Path):
    if not path.exists():
        return []
    docs = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    from crawler.models import CrawledDocument
                    docs.append(CrawledDocument.model_validate_json(line))
                except Exception:
                    pass
    return docs


if __name__ == "__main__":
    asyncio.run(crawl())
