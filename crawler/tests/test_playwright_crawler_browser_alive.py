"""Unit tests for PlaywrightCrawler._ensure_browser_alive() and
BrowserUnavailableError — the browser-crash-detection-and-restart logic
added so a crashed/disconnected Chromium browser triggers a safe restart
attempt before the next fetch, and is reported as an explicit failure
(rather than silently falling back to plain HTTP) if that restart also
fails.

These use a minimal fake Browser/Playwright stub instead of a real
Playwright instance — the crawler's own fetch methods are exercised
elsewhere (test_crawler.py); here we only need to pin down the
connect/restart/raise state machine in _ensure_browser_alive() itself.
"""

import pytest

from crawler.crawler.playwright_crawler import BrowserUnavailableError, PlaywrightCrawler


class _FakeBrowser:
    def __init__(self, connected: bool):
        self._connected = connected

    def is_connected(self) -> bool:
        return self._connected


class _FakePlaywright:
    """Stand-in for the real `Playwright` object — only needs to be truthy."""


def _crawler() -> PlaywrightCrawler:
    return PlaywrightCrawler(user_agent="test-agent")


@pytest.mark.asyncio
async def test_ensure_browser_alive_raises_if_playwright_not_initialized():
    crawler = _crawler()
    # _playwright is None — never entered __aenter__ / not started yet.
    with pytest.raises(RuntimeError, match="Playwright not initialized"):
        await crawler._ensure_browser_alive()


@pytest.mark.asyncio
async def test_ensure_browser_alive_noop_when_already_connected():
    crawler = _crawler()
    crawler._playwright = _FakePlaywright()
    crawler._browser = _FakeBrowser(connected=True)

    restart_calls = []
    crawler.restart_browser = lambda: restart_calls.append(1)  # should never be called

    await crawler._ensure_browser_alive()

    assert restart_calls == []


@pytest.mark.asyncio
async def test_ensure_browser_alive_restarts_on_disconnect():
    crawler = _crawler()
    crawler._playwright = _FakePlaywright()
    crawler._browser = _FakeBrowser(connected=False)

    async def fake_restart():
        crawler._browser = _FakeBrowser(connected=True)

    crawler.restart_browser = fake_restart

    await crawler._ensure_browser_alive()

    assert crawler._browser.is_connected()


@pytest.mark.asyncio
async def test_ensure_browser_alive_raises_browser_unavailable_when_restart_fails():
    crawler = _crawler()
    crawler._playwright = _FakePlaywright()
    crawler._browser = _FakeBrowser(connected=False)

    async def failing_restart():
        raise RuntimeError("Chromium launch failed: no such file")

    crawler.restart_browser = failing_restart

    with pytest.raises(BrowserUnavailableError):
        await crawler._ensure_browser_alive()


@pytest.mark.asyncio
async def test_ensure_browser_alive_raises_browser_unavailable_when_restart_silently_fails():
    """restart_browser() raising nothing but still leaving a disconnected
    browser must also be treated as unavailable — not assumed healed just
    because no exception was raised."""
    crawler = _crawler()
    crawler._playwright = _FakePlaywright()
    crawler._browser = _FakeBrowser(connected=False)

    async def noop_restart():
        pass  # leaves crawler._browser as the same disconnected fake

    crawler.restart_browser = noop_restart

    with pytest.raises(BrowserUnavailableError):
        await crawler._ensure_browser_alive()


def test_browser_unavailable_error_is_a_runtime_error():
    # main.py's except clause ordering relies on BrowserUnavailableError
    # being distinguishable from (and caught before) generic Exception/
    # RuntimeError handling for plain Playwright fetch failures.
    assert issubclass(BrowserUnavailableError, RuntimeError)
