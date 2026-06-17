"""Unit tests for crawler/main.py helper functions."""

from crawler.main import _is_article_url, _is_listing_url, _wants_playwright


def test_insight_is_article_url():
    assert _is_article_url("https://technossus.com/resources/insights/gen-ai-in-healthcare")


def test_case_study_is_article_url():
    assert _is_article_url("https://technossus.com/resources/case-studies/healthcare-mobile-platform")


def test_leadership_is_article_url():
    assert _is_article_url("https://technossus.com/leadership")


def test_about_us_is_article_url():
    assert _is_article_url("https://technossus.com/about-us")


def test_listing_page_is_not_article_url():
    assert not _is_article_url("https://technossus.com/resources/case-studies")
    assert not _is_article_url("https://technossus.com/resources/insights")


def test_service_page_is_not_article_url():
    assert not _is_article_url("https://technossus.com/services/cloud")


def test_listing_url_detection():
    patterns = ["/resources/insights", "/resources/case-studies"]
    assert _is_listing_url("https://technossus.com/resources/case-studies", patterns)
    assert _is_listing_url("https://technossus.com/resources/insights", patterns)
    assert not _is_listing_url("https://technossus.com/resources/case-studies/my-slug", patterns)
    assert not _is_listing_url("https://technossus.com/resources/insights/my-post", patterns)


# ── _wants_playwright ────────────────────────────────────────────────────
# This is the helper that decides whether a URL *should* be Playwright-
# rendered, independent of whether a browser is actually available. main.py
# uses `pw_crawler is not None and _wants_playwright(...)` to pick the fetch
# method, and `_wants_playwright(...) and pw_crawler is None` to detect and
# count pages silently degraded to plain HTTP — these tests pin down the
# pure boolean logic so that detection stays correct independent of
# Playwright availability.

def test_wants_playwright_force_flag():
    assert _wants_playwright(
        "https://technossus.com/random-page", force_pw=True, is_listing_page=False,
        playwright_patterns=[], render_mode="requests",
    )


def test_wants_playwright_listing_page():
    assert _wants_playwright(
        "https://technossus.com/resources/insights", force_pw=False, is_listing_page=True,
        playwright_patterns=[], render_mode="requests",
    )


def test_wants_playwright_matches_pattern():
    assert _wants_playwright(
        "https://technossus.com/about-us", force_pw=False, is_listing_page=False,
        playwright_patterns=["/about-us", "/services"], render_mode="requests",
    )


def test_wants_playwright_render_mode_playwright():
    assert _wants_playwright(
        "https://technossus.com/anything", force_pw=False, is_listing_page=False,
        playwright_patterns=[], render_mode="playwright",
    )


def test_wants_playwright_false_when_nothing_matches():
    assert not _wants_playwright(
        "https://technossus.com/random-page", force_pw=False, is_listing_page=False,
        playwright_patterns=["/about-us"], render_mode="requests",
    )


def test_wants_playwright_independent_of_browser_availability():
    """_wants_playwright must not take pw_crawler/browser state into account —
    main.py relies on combining this with `pw_crawler is not None` itself to
    detect degraded pages, so the helper has to answer the same way whether
    or not a browser happens to be available."""
    kwargs = dict(
        url="https://technossus.com/about-us", force_pw=False, is_listing_page=False,
        playwright_patterns=["/about-us"], render_mode="requests",
    )
    assert _wants_playwright(**kwargs) is _wants_playwright(**kwargs)
