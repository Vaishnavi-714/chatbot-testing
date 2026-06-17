"""Crawler configuration loader — reads settings.yaml with env var overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import yaml


@dataclass
class CrawlerConfig:
    base_url: str = ""  # Must be set via CRAWLER_BASE_URL env var or settings.yaml
    max_depth: int = 10
    max_pages: int = 1000
    concurrency: int = 5
    politeness_delay_ms: int = 1500
    user_agent: str = "TechnoAI-Crawler/1.0"
    skip_paths: List[str] = field(default_factory=lambda: [
        "/admin", "/login", "/chat-bot", "/cdn-cgi", "/api", "/case-studies",
    ])
    skip_path_patterns: List[str] = field(default_factory=lambda: [
        r"_next/",
        r"/assets/",
        r"\.(js|css|woff|woff2|ttf|eot|map)$",
    ])
    skip_extensions: List[str] = field(default_factory=lambda: [
        ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".mp4", ".svg", ".ico", ".webp"
    ])
    output_dir: str = "data/crawled"
    request_timeout: int = 15
    # Playwright-specific navigation settings (independent of HTTP request_timeout)
    nav_timeout: int = 30  # seconds for page.goto() — distinct from HTTP socket timeout
    nav_wait_until: str = "load"  # load | domcontentloaded | networkidle
    content_stable_selector: str = "main, article, [class*='content'], body"
    scroll_for_lazy: bool = True
    max_retries: int = 3
    min_content_length: int = 0   # All visited URLs are saved; quality is observability only
    language: str = "en"
    # "requests" = plain HTTP (fast, works for SSR/SSG sites)
    # "playwright" = headless browser (needed for JS-heavy SPAs)
    # "auto" = try requests first; fall back to playwright on empty/short content
    render_mode: str = "playwright"
    ocr_enabled: bool = False
    playwright_page_patterns: List[str] = field(default_factory=lambda: [
        "/about-us", "/about", "/leadership",
        "/services", "/services/",
        "/industries", "/industries/",
        "/resources/insights", "/resources/insights/",
        "/resources/case-studies", "/resources/case-studies/",
        "/resources", "/accelerator", "/accelerator/",
        "/ai-studio", "/use-case", "/careers", "/contact-us",
    ])
    listing_page_patterns: List[str] = field(default_factory=lambda: [
        "/resources/insights", "/resources/case-studies",
    ])
    listing_seed_urls: List[str] = field(default_factory=lambda: [
        "/resources/insights", "/resources/case-studies",
    ])
    load_more_selector: str = (
        "button:has-text('Load More'), button:has-text('load more'), "
        "button:has-text('View More'), button:has-text('See More'), "
        "button:has-text('Show More'), button:has-text('Load All'), "
        "button:has-text('View All'), button:has-text('See All'), "
        "[class*='load-more'], [class*='loadmore'], [class*='load_more'], "
        "a[rel='next'], .pagination-next, [data-cy='load-more'], "
        "[class*='btn-load'], [class*='btn-more'], [class*='view-more']"
    )
    playwright_extra_delay_ms: int = 3000
    ocr_cache_dir: str = "data/crawled/ocr_cache"
    ocr_timeout: int = 15
    # OOM mitigation (relevant on constrained Azure App Service plans where the
    # crawl subprocess shares CPU/RAM with the Gunicorn API workers): restart
    # the Chromium browser instance every N Playwright-fetched pages, and also
    # proactively if this process's RSS crosses the given threshold. Lower
    # both if the App Service plan is small (e.g. B1/S1).
    playwright_max_pages_per_browser: int = 25
    playwright_memory_restart_mb: int = 500
    # Pagination tolerance for fetch_paginated()'s "Load More" loop. Azure's
    # CPU is slower than localhost, so transient mid-pagination errors (page
    # navigating from a click, a slow in-page fetch) are more frequent there;
    # raising max_transient_errors gives a few more retries (each with a
    # longer linear backoff — see playwright_crawler.py) before giving up,
    # so pagination doesn't stop early on transient Azure slowness. max_pages
    # bounds how many Load-More iterations a single listing page can take
    # (previously hardcoded to 20 inside fetch_paginated with no way to tune
    # it per-environment).
    pagination_max_pages: int = 20
    pagination_max_transient_errors: int = 5


def load_config(config_path: Optional[str] = None, base_url: Optional[str] = None) -> CrawlerConfig:
    """Load crawler config from settings.yaml, then apply env var overrides.

    base_url: explicit override (highest priority — takes precedence over env var and YAML).
    """
    root = Path(__file__).parent.parent
    path = Path(config_path) if config_path else root / "config" / "settings.yaml"

    raw: dict = {}
    if path.exists():
        with open(path) as f:
            data = yaml.safe_load(f)
            raw = data.get("crawler", {})

    cfg = CrawlerConfig(
        base_url=base_url or os.getenv("CRAWLER_BASE_URL", raw.get("base_url", "")),
        max_depth=int(raw.get("max_depth", 10)),
        max_pages=int(raw.get("max_pages", 1000)),
        concurrency=int(raw.get("concurrency", 5)),
        politeness_delay_ms=int(raw.get("politeness_delay_ms", 1500)),
        user_agent=raw.get("user_agent", "TechnoAI-Crawler/1.0"),
        skip_paths=raw.get("skip_paths", [
            "/admin", "/login", "/chat-bot", "/cdn-cgi", "/api", "/case-studies",
        ]),
        skip_path_patterns=raw.get("skip_path_patterns", [
            r"_next/", r"/assets/", r"\.(js|css|woff|woff2|ttf|eot|map)$",
        ]),
        skip_extensions=raw.get("skip_extensions", [".pdf", ".png", ".jpg", ".zip"]),
        output_dir=os.getenv("CRAWLER_OUTPUT_DIR", raw.get("output_dir", "data/crawled")),
        # Env var overrides let an Azure App Service deployment raise these
        # independently of localhost (via App Settings) without touching
        # settings.yaml or affecting local crawls — slower CPU/network
        # conditions there can legitimately need more headroom than what's
        # tuned for localhost.
        request_timeout=int(os.getenv("CRAWLER_REQUEST_TIMEOUT", raw.get("request_timeout", 15))),
        nav_timeout=int(os.getenv("CRAWLER_NAV_TIMEOUT", raw.get("nav_timeout", 30))),
        nav_wait_until=os.getenv("CRAWLER_NAV_WAIT_UNTIL", raw.get("nav_wait_until", "load")),
        content_stable_selector=raw.get("content_stable_selector", "main, article, [class*='content'], body"),
        scroll_for_lazy=bool(raw.get("scroll_for_lazy", True)),
        max_retries=int(raw.get("max_retries", 3)),
        min_content_length=int(raw.get("min_content_length", 0)),
        language=raw.get("language", "en"),
        render_mode=os.getenv("CRAWLER_RENDER_MODE", raw.get("render_mode", "playwright")),
        ocr_enabled=raw.get("ocr_enabled", False),
        playwright_page_patterns=raw.get("playwright_page_patterns", [
            "/about-us", "/about", "/leadership",
            "/services", "/services/",
            "/industries", "/industries/",
            "/resources/insights", "/resources/insights/",
            "/resources/case-studies", "/resources/case-studies/",
            "/resources", "/accelerator", "/accelerator/",
            "/ai-studio", "/use-case", "/careers",
        ]),
        listing_page_patterns=raw.get("listing_page_patterns", [
            "/resources/insights", "/resources/case-studies",
        ]),
        listing_seed_urls=raw.get("listing_seed_urls", [
            "/resources/insights", "/resources/case-studies",
        ]),
        load_more_selector=raw.get("load_more_selector",
            "button:has-text('Load More'), button:has-text('load more'), "
            "button:has-text('View More'), button:has-text('See More'), "
            "button:has-text('Show More'), button:has-text('Load All'), "
            "button:has-text('View All'), button:has-text('See All'), "
            "[class*='load-more'], [class*='loadmore'], [class*='load_more'], "
            "a[rel='next'], .pagination-next, [data-cy='load-more'], "
            "[class*='btn-load'], [class*='btn-more'], [class*='view-more']"),
        playwright_extra_delay_ms=int(raw.get("playwright_extra_delay_ms", 3000)),
        ocr_cache_dir=os.getenv(
            "CRAWLER_OCR_CACHE_DIR",
            raw.get("ocr_cache_dir", os.path.join(
                os.getenv("CRAWLER_OUTPUT_DIR", "data/crawled"), "ocr_cache"
            )),
        ),
        ocr_timeout=int(raw.get("ocr_timeout", 15)),
        playwright_max_pages_per_browser=int(raw.get("playwright_max_pages_per_browser", 25)),
        playwright_memory_restart_mb=int(raw.get("playwright_memory_restart_mb", 500)),
        pagination_max_pages=int(
            os.getenv("CRAWLER_PAGINATION_MAX_PAGES", raw.get("pagination_max_pages", 20))
        ),
        pagination_max_transient_errors=int(
            os.getenv(
                "CRAWLER_PAGINATION_MAX_TRANSIENT_ERRORS",
                raw.get("pagination_max_transient_errors", 5),
            )
        ),
    )
    if not cfg.base_url:
        raise ValueError(
            "Crawler base_url is not set. "
            "Provide it via the CRAWLER_BASE_URL environment variable or crawler.base_url in settings.yaml."
        )
    return cfg
