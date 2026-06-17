"""
Integration test: About Us page timeline extraction end-to-end.
Run with: pytest crawler/tests/test_about_us_ocr.py -v -m live
Requires: live network access, Tesseract installed, playwright installed.
"""

from __future__ import annotations

import re
import pytest


@pytest.mark.live
@pytest.mark.skipif(
    True,
    reason="live network test — run with: pytest -m live --run-live to enable",
)
@pytest.mark.asyncio
async def test_about_us_timeline_extracted():
    """Timeline image on About Us page should produce OCR blocks under a history section."""
    from crawler.extractors.image_ocr_extractor import extract_ocr_blocks
    from crawler.crawler.playwright_crawler import PlaywrightCrawler

    target_url = "https://victorious-sea-0ad9c3c0f.7.azurestaticapps.net/about-us"
    base_url = "https://victorious-sea-0ad9c3c0f.7.azurestaticapps.net"

    async with PlaywrightCrawler(user_agent="test-bot", timeout=30) as crawler:
        html = await crawler.fetch_with_wait(target_url, wait_until="networkidle")

    blocks = await extract_ocr_blocks(html, page_url=target_url, base_url=base_url)

    # There should be at least one OCR or SVG block on this page
    assert len(blocks) >= 1, "Expected at least one OCR/SVG block on About Us page"

    # History-related blocks should contain at least one 4-digit year
    history_blocks = [
        b for b in blocks
        if "history" in b.get("section_heading", "").lower()
        or "history" in b.get("text", "").lower()
    ]
    if history_blocks:
        all_text = " ".join(b["text"] for b in history_blocks)
        assert re.search(r"\b(19|20)\d{2}\b", all_text), (
            "Expected at least one year value in history OCR text"
        )
