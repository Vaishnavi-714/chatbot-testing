"""Unit tests for Insights & Case Studies crawl and chunking fixes (Section 10.1)."""

from __future__ import annotations

import hashlib


from crawler.config import CrawlerConfig
from crawler.extractors.content_extractor import compute_content_hash
from crawler.extractors.metadata_extractor import _infer_page_type


# ──────────────────────────────────────────────────────────────────────────────
# 10.1.1  Playwright patterns include resources paths
# ──────────────────────────────────────────────────────────────────────────────

def test_playwright_patterns_include_resources():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    assert "/resources/insights" in cfg.playwright_page_patterns
    assert "/resources/case-studies" in cfg.playwright_page_patterns


# ──────────────────────────────────────────────────────────────────────────────
# 10.1.2  Page type inference for listing pages
# ──────────────────────────────────────────────────────────────────────────────

def test_insights_index_page_type():
    page_type = _infer_page_type("https://technossus.com/resources/insights")
    assert page_type == "blog_index", f"Expected blog_index, got {page_type}"


def test_case_studies_index_page_type():
    page_type = _infer_page_type("https://technossus.com/resources/case-studies")
    assert page_type == "case_studies_index", f"Expected case_studies_index, got {page_type}"


def test_insight_article_page_type():
    page_type = _infer_page_type(
        "https://technossus.com/resources/insights/evolution-of-generative-ai"
    )
    assert page_type == "blog_post", f"Expected blog_post, got {page_type}"


def test_case_study_article_page_type():
    page_type = _infer_page_type(
        "https://technossus.com/resources/case-studies/healthcare-mobile-platform"
    )
    assert page_type == "case_study", f"Expected case_study, got {page_type}"


# ──────────────────────────────────────────────────────────────────────────────
# 10.1.3  Nav list ancestor guard
# ──────────────────────────────────────────────────────────────────────────────

def test_is_nav_list_does_not_strip_main_content():
    """A <ul> inside <main> must never be removed as a nav list."""
    from crawler.extractors.content_extractor import extract_content

    html = """
    <html><body>
    <nav><ul><li>Home</li><li>Services</li><li>Insights</li></ul></nav>
    <main>
      <h1>Evolution of Generative AI</h1>
      <p>Generative AI has transformed enterprise software.</p>
      <ul>
        <li>Large Language Models</li>
        <li>Multimodal AI</li>
        <li>AI Agents</li>
      </ul>
      <p>These capabilities are now widely adopted.</p>
    </main>
    </body></html>
    """
    content, _ = extract_content(html, "https://technossus.com/resources/insights/gen-ai")
    assert "Large Language Models" in content.full_text, (
        "List items inside <main> should not be stripped as nav links"
    )


# ──────────────────────────────────────────────────────────────────────────────
# 10.1.4  Content hash uses full text (not first 2000 chars)
# ──────────────────────────────────────────────────────────────────────────────

def test_content_hash_uses_full_text():
    """Two pages differing only after char 2000 must produce different hashes."""
    prefix = "A" * 2001
    text_a = prefix + "UNIQUE_SUFFIX_A"
    text_b = prefix + "UNIQUE_SUFFIX_B"
    assert compute_content_hash(text_a) != compute_content_hash(text_b), (
        "Content hash must use full text, not a prefix"
    )


def test_content_hash_is_sha256():
    text = "hello world"
    expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert compute_content_hash(text) == expected


# ──────────────────────────────────────────────────────────────────────────────
# 10.1.5  Listing seed URLs are set by default
# ──────────────────────────────────────────────────────────────────────────────

def test_listing_seed_urls_default():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    assert "/resources/insights" in cfg.listing_seed_urls
    assert "/resources/case-studies" in cfg.listing_seed_urls


def test_listing_page_patterns_default():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    assert "/resources/insights" in cfg.listing_page_patterns
    assert "/resources/case-studies" in cfg.listing_page_patterns
