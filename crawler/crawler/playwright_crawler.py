"""Playwright-based crawler for JS-rendered pages."""

from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger(__name__)


class BrowserUnavailableError(RuntimeError):
    """Raised when the Chromium browser is disconnected/crashed and an
    attempted restart_browser() also failed to bring it back.

    crawler/main.py treats this distinctly from a normal per-page fetch
    failure: it means *no* Playwright fetch can succeed right now, so the
    page is marked failed outright instead of being silently handed to the
    plain-HTTP fallback path — which would otherwise index unrendered
    content for a JS-dependent page without anything flagging it.
    """

# Selectors tried in order when waiting for stable content after navigation.
# First match wins; all are soft (TimeoutError is caught and ignored).
_CONTENT_SELECTORS = [
    "main",
    "article",
    "[class*='content']",
    "[class*='page']",
    "body",
]

# Selectors checked for actual rendered text on Next.js article pages.
# Ordered from most specific to least; first one with >100 chars of text wins.
_ARTICLE_CONTENT_SELECTORS = [
    "article",
    "main [class*='content']",
    "main [class*='article']",
    "main [class*='post']",
    "main p",
    "main",
]

# Page-title / early-body substrings that indicate a bot-detection interstitial
# (Cloudflare-style JS challenge, generic WAF block page, CAPTCHA gate) was
# served instead of the real page. Checked after every navigation so a page
# that "succeeds" by loading a challenge screen is treated as a failure and
# retried / handed to the HTTP fallback, instead of being silently indexed.
_INTERSTITIAL_MARKERS = (
    "just a moment",
    "checking your browser",
    "attention required",
    "cf-browser-verification",
    "ddos protection by",
    "access denied",
    "request blocked",
    "are you a robot",
    "are you human",
    "verify you are human",
    "enable javascript and cookies",
    "please enable cookies",
)

# Injected into every Playwright context before any navigation. Patches the
# most commonly checked headless-browser tells (navigator.webdriver, missing
# window.chrome, empty plugins/languages) so basic bot-detection heuristics
# see a normal-looking browser instead of an obviously automated one. This
# does not defeat real CAPTCHA/JS-challenge systems — it only removes the
# cheapest signals that get a request flagged before it even gets that far.
_STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
window.chrome = window.chrome || { runtime: {} };
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
"""


class PlaywrightCrawler:
    """Async Playwright crawler for JavaScript-rendered pages.

    nav_timeout    : seconds to wait for page.goto() (default 30).
    nav_wait_until : Playwright waitUntil strategy — "domcontentloaded" (default),
                     "load", or "networkidle".  Use "domcontentloaded" for JS-heavy
                     pages that keep background XHR alive; use "networkidle" only
                     when you *need* all requests to settle.
    content_stable_selector : CSS selector confirming main content has painted.
    scroll_for_lazy : scroll to bottom after load to trigger lazy-loaded content.
    """

    # Real Chrome UA used for all Playwright contexts.
    # Cloudflare and other bot-detection systems score requests partly on
    # user-agent; an explicit crawler UA on a datacenter IP triggers blocks.
    # This UA is used regardless of config.user_agent so that Playwright
    # contexts always look like a real browser to the CDN.
    _BROWSER_UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )

    # Standard browser headers added to every Playwright context.
    # Absent headers (Accept, Accept-Language) are another bot signal.
    _BROWSER_HEADERS = {
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/avif,image/webp,*/*;q=0.8"
        ),
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "DNT": "1",
    }

    # Resource types aborted on every Playwright navigation below. A slow or
    # unreachable image/font/video host can otherwise leave a request pending
    # for the entire nav_timeout. Scripts and stylesheets are deliberately
    # never blocked — blocking scripts would break the JS-rendered content
    # Playwright exists to capture in the first place.
    _BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}

    def __init__(
        self,
        user_agent: str,
        timeout: int = 15,
        nav_timeout: int = 30,
        nav_wait_until: str = "domcontentloaded",
        content_stable_selector: str = "main, article, [class*='content'], body",
        scroll_for_lazy: bool = True,
        max_retries: int = 3,
    ):
        self._user_agent = user_agent
        self._timeout = timeout * 1000          # ms — kept for HTTP-level ops
        self._nav_timeout = nav_timeout * 1000  # ms — Playwright page.goto()
        self._nav_wait_until = nav_wait_until
        self._content_stable_selector = content_stable_selector
        self._scroll_for_lazy = scroll_for_lazy
        self._max_retries = max_retries
        self._browser = None
        self._playwright = None

    @staticmethod
    def _chromium_launch_args() -> list[str]:
        """Launch args shared by initial launch and restart_browser().

        Beyond --no-sandbox/--disable-dev-shm-usage (required for Chromium to
        run at all under the container's restricted permissions), the rest
        trim memory/CPU overhead that matters specifically on a constrained
        Azure App Service instance sharing CPU/RAM with several Gunicorn
        workers:
          --disable-features=site-per-process,IsolateOrigins
              Chromium's default site-isolation model spins up a separate
              renderer process per origin. A crawler has no security need for
              that isolation (it's not running untrusted cross-origin content
              side by side) and this is the single biggest per-navigation
              process/memory cost it can shed.
          --js-flags=--max-old-space-size=256
              Caps the V8 heap per renderer so one heavy page can't balloon
              memory unbounded; a page that genuinely needs more will fail
              that one page (caught by the existing retry/HTTP-fallback path)
              rather than pushing the whole instance toward an OOM-kill.
        The rest (--disable-gpu etc.) just remove background work/features the
        crawler never uses; none of them change what gets rendered.
        """
        return [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-software-rasterizer",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-default-apps",
            "--disable-sync",
            "--disable-translate",
            "--mute-audio",
            "--disable-features=site-per-process,IsolateOrigins",
            "--js-flags=--max-old-space-size=256",
        ]

    async def __aenter__(self):
        # Do NOT catch exceptions here — let ImportError (playwright not installed)
        # and BrowserError (Chromium not found) propagate to crawler/main.py's outer
        # try/except, which sets pw_crawler=None and falls back to requests.
        # Previously this silently swallowed ImportError, left self._browser=None,
        # and caused every playwright-pattern page to fail with RuntimeError on Azure.
        from playwright.async_api import async_playwright
        self._playwright = await async_playwright().__aenter__()
        self._browser = await self._playwright.chromium.launch(
            headless=True,
            args=self._chromium_launch_args(),
        )
        return self

    async def __aexit__(self, *_):
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.__aexit__(None, None, None)

    async def restart_browser(self) -> None:
        """Close and relaunch the underlying Chromium browser.

        Each page fetch already opens/closes its own context, but the browser
        *process* itself otherwise lives for the entire crawl job, and its
        memory (disk cache, detached frames, accumulated listeners) only
        grows over a long run. crawler/main.py calls this periodically (every
        N pages) and proactively when process RSS crosses a threshold, to
        bound that growth instead of risking an OS OOM-kill mid-crawl.

        Not safe to call while another fetch is using self._browser
        concurrently — callers must serialize this against in-flight fetches
        (crawler/main.py does so via a lock, valid as long as Playwright
        concurrency stays at 1).
        """
        if not self._playwright:
            raise RuntimeError("Playwright not initialized")
        try:
            if self._browser:
                await self._browser.close()
        except Exception as e:
            log.debug("Error closing browser during restart (non-fatal): %s", e)
        self._browser = await self._playwright.chromium.launch(
            headless=True,
            args=self._chromium_launch_args(),
        )

    async def _ensure_browser_alive(self) -> None:
        """Verify the Chromium browser is connected before using it; restart
        it if not.

        Chromium can crash mid-crawl (renderer/OOM, an OS-level kill
        unrelated to the page being fetched, etc.) without the crawl
        *process* itself dying. Each fetch already closes its own context in
        a finally block, so a dead browser would otherwise only surface as a
        generic "Target page, context or browser has been closed" error on
        the *next* fetch attempt. Checking explicitly here gives a precise,
        named failure (BrowserUnavailableError) and one chance to self-heal
        before that happens, instead of silently limping on or falling back
        to an un-rendered HTTP fetch for a page that needs JS.
        """
        if not self._playwright:
            raise RuntimeError("Playwright not initialized")
        if self._browser is not None and self._browser.is_connected():
            return
        log.warning(
            "Playwright browser is disconnected (crashed) — attempting restart before next fetch"
        )
        try:
            await self.restart_browser()
        except Exception as e:
            log.error(
                "Browser restart after crash FAILED — Chromium is unavailable until the next "
                "successful restart attempt: %s",
                e,
                exc_info=True,
            )
            raise BrowserUnavailableError(f"Chromium browser crashed and restart failed: {e}") from e
        if self._browser is None or not self._browser.is_connected():
            raise BrowserUnavailableError(
                "Chromium browser restart did not produce a connected browser"
            )
        log.info("Playwright browser restarted successfully after crash detection")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _stable_wait(self, page, url: str) -> None:
        """Wait for the first matching content selector (soft — never raises)."""
        for sel in _CONTENT_SELECTORS:
            try:
                await page.wait_for_selector(sel, timeout=5_000)
                log.debug("Content selector '%s' found for %s", sel, url)
                return
            except Exception:
                continue
        log.debug("No content selector matched for %s — proceeding anyway", url)

    async def _wait_for_article_content(
        self, page, url: str, timeout_ms: int = 15_000
    ) -> None:
        """Poll until meaningful text is visible, or timeout (soft — never raises).

        Replaces wait_for_selector("main") which exits immediately on the empty
        Next.js shell before React has hydrated the article body.

        Deliberately avoids checking bare "main" — on Next.js pages, <main> exists
        in the server-side shell and always has >100 chars from navigation/skeleton
        content, so it fires before React hydration is complete.  Only checks
        specific content containers (article, content divs) and paragraphs.
        """
        deadline = asyncio.get_event_loop().time() + timeout_ms / 1000
        while asyncio.get_event_loop().time() < deadline:
            for sel in _ARTICLE_CONTENT_SELECTORS:
                try:
                    els = await page.query_selector_all(sel)
                    for el in els[:3]:
                        txt = (await el.inner_text()).strip()
                        # Higher threshold for generic selectors to avoid
                        # triggering on navigation/skeleton text in the shell
                        min_len = 500 if sel == "main" else 100
                        if len(txt) > min_len:
                            log.debug(
                                "Article content ready (%d chars) via '%s': %s",
                                len(txt), sel, url,
                            )
                            return
                except Exception:
                    pass
            await page.wait_for_timeout(500)
        log.debug("Article content wait timed out after %dms: %s", timeout_ms, url)

    async def _block_non_essential_resources(self, context) -> None:
        """Abort image/media/font requests for every page created from this context.

        Registered before navigation starts so a slow/hung asset host can never
        stall page.goto() — only network-level blocking on the *document* request
        itself (or a synchronous script the document references) can still do
        that, which is what wait_until="commit" below addresses separately.
        """
        async def _handle_route(route):
            try:
                if route.request.resource_type in self._BLOCKED_RESOURCE_TYPES:
                    await route.abort()
                else:
                    await route.continue_()
            except Exception:
                # Route can be torn down mid-flight if the page navigates away
                # or the context closes; never let routing itself raise.
                pass

        await context.route("**/*", _handle_route)

    async def _apply_stealth(self, context) -> None:
        """Patch common headless-detection tells before any page navigates.

        Registered on the context (not the page) so it applies to every page
        created from it, before that page's own scripts run.
        """
        try:
            await context.add_init_script(_STEALTH_INIT_SCRIPT)
        except Exception as e:
            log.debug("Stealth init script registration failed (non-fatal): %s", e)

    async def _check_interstitial(self, page, url: str) -> None:
        """Raise if the loaded page looks like a bot-detection challenge/block page.

        wait_until="commit" only waits for response headers, so a Cloudflare-style
        JS challenge or WAF block page is otherwise indistinguishable from a real
        page — both return 200 and both satisfy _stable_wait()'s "body" selector
        almost instantly, which would silently index challenge-page HTML as if it
        were the real content. Raising here instead re-enters the existing
        retry-with-backoff loop and, if every attempt is challenged, the
        HTTP-fallback path in crawler/main.py — the same safety net that already
        exists for hard timeouts.

        Soft on its own errors (page.title() can throw if the page already
        navigated away) — never lets a check failure mask a real result.
        """
        try:
            title = (await page.title() or "").strip().lower()
        except Exception:
            return
        if not title:
            return
        for marker in _INTERSTITIAL_MARKERS:
            if marker in title:
                raise RuntimeError(
                    f"Bot-detection interstitial suspected for {url} "
                    f"(page title matched '{marker}': '{title}')"
                )

    async def _scroll_page(self, page, extra_wait_ms: int = 800) -> None:
        """Scroll to bottom then back to top to trigger lazy-loaded content."""
        try:
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(extra_wait_ms)
            await page.evaluate("window.scrollTo(0, 0)")
        except Exception as e:
            log.debug("Scroll failed (non-fatal): %s", e)

    async def _scroll_page_incremental(self, page, extra_wait_ms: int = 300) -> None:
        """Scroll in viewport-height steps to trigger IntersectionObserver callbacks.

        An instant scrollTo(0, scrollHeight) does not fire IntersectionObserver on
        elements that cross the viewport threshold during the scroll; stepping through
        the page does, which is required for Next.js Load More buttons that render
        only when the user scrolls near the bottom.

        After reaching the bottom, waits `extra_wait_ms` for API responses (infinite
        scroll), then re-checks if the page grew.  If it grew, continues scrolling —
        this handles multi-batch infinite scroll where the sentinel resets each load.
        """
        try:
            step = await page.evaluate("window.innerHeight || 800")
            pos = 0
            while True:
                pos += step
                await page.evaluate(f"window.scrollTo(0, {pos})")
                await page.wait_for_timeout(200)
                total_height = await page.evaluate("document.body.scrollHeight")
                if pos >= total_height:
                    # Wait for any XHR/fetch responses triggered by scrolling
                    await page.wait_for_timeout(extra_wait_ms)
                    new_height = await page.evaluate("document.body.scrollHeight")
                    if new_height > total_height:
                        # Infinite scroll loaded more content — continue scrolling
                        log.debug(
                            "Infinite scroll: height grew %d→%d, continuing scroll",
                            total_height, new_height,
                        )
                        continue  # keep scrolling with the new height
                    break
            await page.evaluate("window.scrollTo(0, 0)")
        except Exception as e:
            log.debug("Incremental scroll failed (non-fatal): %s", e)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def fetch(self, url: str, extra_wait_ms: int = 0, is_article: bool = False) -> str:
        """Fetch a URL with Playwright and return rendered HTML.

        extra_wait_ms: additional delay after navigation for JS hydration to settle.
        is_article: when True, use domcontentloaded + content-aware polling wait
                    instead of the configured wait strategy, ensuring React-hydrated
                    article bodies are captured before DOM capture.
        """
        await self._ensure_browser_alive()

        for attempt in range(self._max_retries):
            context = None
            _attempt_start = time.monotonic()
            try:
                context = await self._browser.new_context(
                    user_agent=self._BROWSER_UA,
                    java_script_enabled=True,
                    extra_http_headers=self._BROWSER_HEADERS,
                    viewport={"width": 1280, "height": 800},
                    locale="en-US",
                )
                await self._block_non_essential_resources(context)
                await self._apply_stealth(context)
                page = await context.new_page()

                # Use domcontentloaded for articles (faster); configured strategy for others
                # — kept for logging only. The actual goto() below always uses "commit"
                # (response headers received) rather than waiting for full HTML parse,
                # because domcontentloaded/load block on any synchronous <script> the
                # page references; a slow or unreachable blocking script previously hung
                # the full nav_timeout here even though the page was reachable instantly
                # via plain HTTP. _stable_wait()/_wait_for_article_content() below already
                # poll for real rendered content with their own bounded timeouts, so this
                # does not change what content ends up being captured.
                wait_until = "domcontentloaded" if is_article else self._nav_wait_until

                log.debug(
                    "Playwright fetch | url=%s | wait_until=%s (nav uses commit) | timeout=%dms | is_article=%s | attempt=%d/%d",
                    url, wait_until, self._nav_timeout, is_article, attempt + 1, self._max_retries,
                )
                response = await page.goto(
                    url,
                    timeout=self._nav_timeout,
                    wait_until="commit",
                )
                if response and response.status == 404:
                    log.warning("HTTP 404 — skipping %s", url)
                    return ""

                # commit only confirms headers arrived — confirm this isn't a
                # challenge/block page before spending time on content waits.
                await self._check_interstitial(page, url)

                if is_article:
                    await self._wait_for_article_content(
                        page, url, timeout_ms=max(extra_wait_ms, 15_000)
                    )
                    # After content is detected, scroll the page to trigger any lazy
                    # components and give React extra time to finish rendering
                    await self._scroll_page(page, extra_wait_ms=3_000)
                else:
                    await self._stable_wait(page, url)
                    if self._scroll_for_lazy:
                        scroll_wait = max(800, extra_wait_ms)
                        await self._scroll_page(page, extra_wait_ms=scroll_wait)
                    elif extra_wait_ms > 0:
                        await page.wait_for_timeout(extra_wait_ms)

                content = await page.content()
                _elapsed_ms = int((time.monotonic() - _attempt_start) * 1000)
                log.info(
                    "Playwright fetch OK | url=%s | elapsed_ms=%d | attempt=%d/%d",
                    url, _elapsed_ms, attempt + 1, self._max_retries,
                )
                return content

            except Exception as e:
                _elapsed_ms = int((time.monotonic() - _attempt_start) * 1000)
                _timeout_suspected = "timeout" in str(e).lower() or _elapsed_ms >= self._nav_timeout
                log.warning(
                    "Playwright fetch failed | url=%s | wait_until=%s | timeout=%dms"
                    " | elapsed_ms=%d | timeout_suspected=%s | attempt=%d/%d | error=%s",
                    url, self._nav_wait_until, self._nav_timeout,
                    _elapsed_ms, _timeout_suspected, attempt + 1, self._max_retries, e,
                )
                if attempt < self._max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                else:
                    raise
            finally:
                if context:
                    await context.close()

        raise RuntimeError(f"Failed to fetch {url} after {self._max_retries} attempts")

    async def fetch_paginated(
        self,
        url: str,
        load_more_selector: str = "",
        max_pages: int = 20,
        extra_delay_ms: int = 500,
        article_link_pattern: str = "",
        max_transient_errors: int = 3,
    ) -> str:
        """Fetch a listing page, clicking 'Load More' / next-page until exhausted.

        Strategy A: try each comma-separated load_more_selector variant in turn.
        Strategy B: if no button matched, count links matching article_link_pattern;
                    stop when count is stable across two consecutive iterations.

        max_transient_errors: how many consecutive Strategy-B exceptions (page
        mid-navigation, slow in-page fetch, etc.) to tolerate before giving up
        and treating pagination as done. Azure's CPU is slower than localhost,
        so these transient hiccups are more frequent there — callers can pass
        a higher value (wired from config.pagination_max_transient_errors) so
        a few consecutive blips don't truncate pagination early. Each retry
        backs off linearly (1.5s, 3s, 4.5s, ...) to give the page more room
        to settle on slower hardware.

        Navigation uses "load" (not "networkidle") so analytics pings don't block it.
        """
        await self._ensure_browser_alive()

        _nav_wait = "load"

        for attempt in range(self._max_retries):
            context = None
            _attempt_start = time.monotonic()
            try:
                context = await self._browser.new_context(
                    user_agent=self._BROWSER_UA,
                    java_script_enabled=True,
                    extra_http_headers=self._BROWSER_HEADERS,
                    viewport={"width": 1280, "height": 800},
                    locale="en-US",
                )
                await self._block_non_essential_resources(context)
                await self._apply_stealth(context)
                page = await context.new_page()

                log.debug(
                    "Playwright fetch_paginated | url=%s | wait_until=%s | timeout=%dms | attempt=%d/%d",
                    url, _nav_wait, self._nav_timeout, attempt + 1, self._max_retries,
                )
                response = await page.goto(url, timeout=self._nav_timeout, wait_until=_nav_wait)
                if response and response.status == 404:
                    log.warning("HTTP 404 — skipping %s", url)
                    return ""

                await self._check_interstitial(page, url)

                await self._stable_wait(page, url)
                # Wait for React to mount dynamic button elements before the loop starts
                try:
                    await page.wait_for_load_state("networkidle", timeout=8_000)
                except Exception:
                    pass  # Some sites never reach networkidle; continue regardless

                iteration = 0
                last_link_count = 0
                stable_count = 0  # consecutive iterations where link count didn't change
                transient_errors = 0  # consecutive Strategy-B exceptions (network blip, not "done")

                while iteration < max_pages:
                    # Incremental scroll triggers IntersectionObserver-based Load More rendering
                    await self._scroll_page_incremental(page, extra_wait_ms=extra_delay_ms)

                    # Strategy A: named CSS selectors
                    button_clicked = False
                    if load_more_selector:
                        for sel in [s.strip() for s in load_more_selector.split(",")]:
                            if not sel:
                                continue
                            try:
                                btn = page.locator(sel).first
                                if await btn.is_visible(timeout=5_000):
                                    await btn.click()
                                    try:
                                        await page.wait_for_load_state("networkidle", timeout=20_000)
                                    except Exception:
                                        await page.wait_for_timeout(3_000)
                                    button_clicked = True
                                    iteration += 1
                                    log.debug(
                                        "Load More click #%d via selector '%s' for %s",
                                        iteration, sel, url,
                                    )
                                    break
                            except Exception:
                                continue

                    # Strategy A-JS: find any visible button by keyword text (non-standard buttons)
                    if not button_clicked:
                        try:
                            clicked_text = await page.evaluate("""
                                () => {
                                    const KEYWORDS = [
                                        'load more', 'view more', 'show more', 'see more',
                                        'load all', 'view all', 'see all', 'show all',
                                        'more articles', 'more posts', 'more case studies',
                                        'more insights', 'more results'
                                    ];
                                    const candidates = Array.from(document.querySelectorAll(
                                        'button, [role="button"], a.btn, a.button, [class*="btn"]'
                                    ));
                                    for (const el of candidates) {
                                        if (!el.offsetParent) continue;
                                        const text = (el.textContent || '').trim().toLowerCase();
                                        if (text.length > 2 && text.length < 80 &&
                                                KEYWORDS.some(k => text.includes(k))) {
                                            el.click();
                                            return text;
                                        }
                                    }
                                    return null;
                                }
                            """)
                            if clicked_text:
                                log.debug(
                                    "JS-click broad Load More (text='%s') for %s",
                                    clicked_text, url,
                                )
                                try:
                                    await page.wait_for_load_state("networkidle", timeout=20_000)
                                except Exception:
                                    await page.wait_for_timeout(3_000)
                                button_clicked = True
                                iteration += 1
                        except Exception:
                            pass

                    if not button_clicked:
                        # Strategy B: count article links after waiting for any pending API calls.
                        # Break only when link count is stable for 2+ consecutive iterations.
                        if article_link_pattern:
                            try:
                                # Let XHR/fetch responses triggered by scrolling complete
                                try:
                                    await page.wait_for_load_state("networkidle", timeout=20_000)
                                except Exception:
                                    pass
                                els = await page.query_selector_all(
                                    f"a[href*='{article_link_pattern}']"
                                )
                                current_count = len(els)
                                log.debug(
                                    "Strategy B: %d links (was %d, stable_count=%d) for %s",
                                    current_count, last_link_count, stable_count, url,
                                )
                                if current_count == last_link_count and iteration > 0:
                                    stable_count += 1
                                    if stable_count >= 2:
                                        log.debug(
                                            "fetch_paginated: link count stable at %d after %d "
                                            "iterations — done for %s",
                                            current_count, iteration, url,
                                        )
                                        break
                                else:
                                    stable_count = 0
                                last_link_count = current_count
                                transient_errors = 0  # reset — a clean read means the page recovered
                                iteration += 1
                                continue
                            except Exception as e:
                                # query_selector_all / wait_for_load_state can throw transiently
                                # ("Execution context was destroyed", "Target closed", etc.) when
                                # the page is mid-navigation from a click or a slow in-page fetch —
                                # this is far more common under Azure's network/CPU conditions than
                                # locally. Previously this was silently swallowed and fell straight
                                # into the unconditional `break` below, ending discovery after a
                                # single hiccup instead of giving the page a chance to settle —
                                # which is why lowering concurrency/raising timeouts had zero effect:
                                # the loop wasn't timing out, it was exception-exiting.
                                transient_errors += 1
                                log.warning(
                                    "Strategy B transient error (iteration=%d, consecutive=%d/%d) "
                                    "for %s: %s",
                                    iteration, transient_errors, max_transient_errors, url, e,
                                )
                                if transient_errors < max_transient_errors:
                                    iteration += 1
                                    backoff_ms = 1_500 * transient_errors
                                    log.debug(
                                        "Strategy B: backing off %dms before retry for %s",
                                        backoff_ms, url,
                                    )
                                    await page.wait_for_timeout(backoff_ms)
                                    continue
                                log.warning(
                                    "Strategy B: giving up after %d consecutive transient errors "
                                    "(limit=%d) for %s (stopped at %d links) — raise "
                                    "pagination_max_transient_errors in settings.yaml if this site "
                                    "is just slow under load, not actually done paginating",
                                    transient_errors, max_transient_errors, url, last_link_count,
                                )
                        break  # no button, no pattern, or unrecoverable errors — done

                if extra_delay_ms > 0:
                    await page.wait_for_timeout(extra_delay_ms)

                content = await page.content()
                _elapsed_ms = int((time.monotonic() - _attempt_start) * 1000)
                log.info(
                    "fetch_paginated OK | url=%s | iterations=%d | bytes=%d | elapsed_ms=%d",
                    url, iteration, len(content), _elapsed_ms,
                )
                return content

            except Exception as e:
                _elapsed_ms = int((time.monotonic() - _attempt_start) * 1000)
                _timeout_suspected = "timeout" in str(e).lower() or _elapsed_ms >= self._nav_timeout
                log.warning(
                    "Playwright fetch_paginated failed | url=%s | wait_until=%s | timeout=%dms"
                    " | elapsed_ms=%d | timeout_suspected=%s | attempt=%d/%d | error=%s",
                    url, _nav_wait, self._nav_timeout,
                    _elapsed_ms, _timeout_suspected, attempt + 1, self._max_retries, e,
                )
                if attempt < self._max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                else:
                    raise
            finally:
                if context:
                    await context.close()

        raise RuntimeError(f"Failed to fetch_paginated {url} after {self._max_retries} attempts")

    async def fetch_with_wait(self, url: str, wait_until: str = "load") -> str:
        """Fetch a page waiting for the given load event so lazy images resolve.

        wait_until: "load" | "domcontentloaded" | "networkidle"
        Falls back to fetch() if Playwright is not initialised.
        """
        await self._ensure_browser_alive()

        for attempt in range(self._max_retries):
            context = None
            _attempt_start = time.monotonic()
            try:
                context = await self._browser.new_context(
                    user_agent=self._BROWSER_UA,
                    java_script_enabled=True,
                    extra_http_headers=self._BROWSER_HEADERS,
                    viewport={"width": 1280, "height": 800},
                    locale="en-US",
                )
                await self._apply_stealth(context)
                page = await context.new_page()

                log.debug(
                    "Playwright fetch_with_wait | url=%s | wait_until=%s | timeout=%dms | attempt=%d/%d",
                    url, wait_until, self._nav_timeout, attempt + 1, self._max_retries,
                )
                await page.goto(url, timeout=self._nav_timeout, wait_until=wait_until)

                await self._check_interstitial(page, url)

                await self._stable_wait(page, url)

                if self._scroll_for_lazy:
                    await self._scroll_page(page)

                content = await page.content()
                _elapsed_ms = int((time.monotonic() - _attempt_start) * 1000)
                log.info(
                    "Playwright fetch_with_wait OK | url=%s | elapsed_ms=%d | attempt=%d/%d",
                    url, _elapsed_ms, attempt + 1, self._max_retries,
                )
                return content

            except Exception as e:
                _elapsed_ms = int((time.monotonic() - _attempt_start) * 1000)
                _timeout_suspected = "timeout" in str(e).lower() or _elapsed_ms >= self._nav_timeout
                log.warning(
                    "Playwright fetch_with_wait failed | url=%s | wait_until=%s | timeout=%dms"
                    " | elapsed_ms=%d | timeout_suspected=%s | attempt=%d/%d | error=%s",
                    url, wait_until, self._nav_timeout,
                    _elapsed_ms, _timeout_suspected, attempt + 1, self._max_retries, e,
                )
                if attempt < self._max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                else:
                    raise
            finally:
                if context:
                    await context.close()

        raise RuntimeError(f"Failed to fetch_with_wait {url} after {self._max_retries} attempts")
