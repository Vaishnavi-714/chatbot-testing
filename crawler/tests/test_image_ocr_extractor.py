"""Unit tests for image OCR extraction, filtering, and section heading preservation."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch


# ── image_detector tests ─────────────────────────────────────────────────────

def test_meaningful_image_included():
    """Images with section heading context and adequate size are flagged as meaningful."""
    from crawler.extractors.image_detector import is_meaningful_image
    from bs4 import BeautifulSoup

    html = '<img src="timeline.png" alt="Company history timeline" width="800" height="400">'
    soup = BeautifulSoup(html, "lxml")
    img = soup.find("img")
    assert is_meaningful_image(img, section_heading="Our History", rendered_width=800, rendered_height=400)


def test_decorative_image_excluded():
    """Social media icons and logos are filtered out."""
    from crawler.extractors.image_detector import is_meaningful_image
    from bs4 import BeautifulSoup

    html = '<img src="/assets/icon-twitter.svg" alt="Twitter" width="24" height="24">'
    soup = BeautifulSoup(html, "lxml")
    img = soup.find("img")
    assert not is_meaningful_image(img, section_heading="", rendered_width=24, rendered_height=24)


def test_meaningful_filename_keyword_triggers_include():
    """An image filename containing 'timeline' is always included regardless of alt or size."""
    from crawler.extractors.image_detector import is_meaningful_image
    from bs4 import BeautifulSoup

    html = '<img src="/images/company-timeline.png" alt="" width="0" height="0">'
    soup = BeautifulSoup(html, "lxml")
    img = soup.find("img")
    assert is_meaningful_image(img, section_heading="", rendered_width=0, rendered_height=0)


def test_large_image_without_alt_included():
    """Large images (>= 300px wide) are included even without descriptive alt text."""
    from crawler.extractors.image_detector import is_meaningful_image
    from bs4 import BeautifulSoup

    html = '<img src="/images/hero.jpg" alt="" width="1200" height="600">'
    soup = BeautifulSoup(html, "lxml")
    img = soup.find("img")
    assert is_meaningful_image(img, section_heading="", rendered_width=1200, rendered_height=600)


def test_logo_filename_excluded():
    """Images with 'logo' in the filename are always excluded."""
    from crawler.extractors.image_detector import is_meaningful_image
    from bs4 import BeautifulSoup

    html = '<img src="/assets/company-logo.png" alt="Technossus" width="400" height="200">'
    soup = BeautifulSoup(html, "lxml")
    img = soup.find("img")
    assert not is_meaningful_image(img, section_heading="About Us", rendered_width=400, rendered_height=200)


# ── image_ocr_extractor tests ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_ocr_block_section_heading_preserved():
    """OCR blocks must carry the section heading of their surrounding DOM section."""
    from crawler.extractors.image_ocr_extractor import extract_ocr_blocks

    html = """
    <html><body>
      <h2>Our History</h2>
      <img src="http://example.com/timeline.png" alt="Company history timeline" width="800" height="400">
    </body></html>
    """
    with patch(
        "crawler.extractors.image_ocr_extractor._ocr_image_url",
        new=AsyncMock(return_value="2010 - Founded\n2015 - Series A"),
    ):
        blocks = await extract_ocr_blocks(html, "http://example.com/about-us", "http://example.com")

    assert len(blocks) >= 1
    assert blocks[0]["section_heading"] == "Our History"
    assert "2010" in blocks[0]["text"]


@pytest.mark.asyncio
async def test_ocr_failure_does_not_crash():
    """If OCR fails for one image, empty string is returned and crawl continues."""
    from crawler.extractors.image_ocr_extractor import _ocr_image_url

    with patch("httpx.AsyncClient.get", side_effect=Exception("network error")):
        result = await _ocr_image_url("http://example.com/bad.png", "http://example.com")
    assert result == ""


@pytest.mark.asyncio
async def test_decorative_image_skipped_in_extract_ocr_blocks():
    """Decorative icon images must not produce OCR blocks."""
    from crawler.extractors.image_ocr_extractor import extract_ocr_blocks

    html = """
    <html><body>
      <img src="http://example.com/icon-twitter.png" alt="Twitter" width="24" height="24">
    </body></html>
    """
    mock_ocr = AsyncMock(return_value="some text")
    with patch("crawler.extractors.image_ocr_extractor._ocr_image_url", new=mock_ocr):
        blocks = await extract_ocr_blocks(html, "http://example.com/", "http://example.com")

    mock_ocr.assert_not_called()
    assert blocks == []


@pytest.mark.asyncio
async def test_svg_text_extracted_without_ocr():
    """SVG <text> nodes must be captured directly without triggering Tesseract."""
    from crawler.extractors.image_ocr_extractor import extract_ocr_blocks

    html = """
    <html><body>
      <svg width="400" height="200">
        <text x="10" y="40">2010 Founded</text>
        <tspan>2015 Series A raised</tspan>
      </svg>
    </body></html>
    """
    blocks = await extract_ocr_blocks(html, "http://example.com/about-us", "http://example.com")
    svg_blocks = [b for b in blocks if b["content_source"] == "svg_text"]
    assert len(svg_blocks) >= 1
    assert "2010" in svg_blocks[0]["text"]


# ── chunker OCR chunk tests ───────────────────────────────────────────────────

def test_ocr_chunk_metadata_fields():
    """OCR chunks must have content_source, image_url, section_heading metadata."""
    from chatbot.ingestion.chunker import _ocr_chunks_from_blocks
    from chatbot.config import ChunkingConfig

    doc = {
        "id": "test-doc",
        "url": "http://example.com/about-us",
        "content": {
            "ocr_blocks": [{
                "text": "2010 Founded. 2015 Series A raised. 2020 International expansion.",
                "image_url": "http://example.com/timeline.png",
                "image_alt": "Timeline",
                "section_heading": "Our History",
                "order_index": 5,
                "content_source": "image_ocr",
            }]
        },
        "metadata": {"title": "About Us", "page_type": "about", "depth": 1},
        "content_hash": "abc123",
    }
    chunks = _ocr_chunks_from_blocks(doc, ChunkingConfig())
    assert len(chunks) == 1
    assert chunks[0].metadata.content_source == "image_ocr"
    assert chunks[0].metadata.section_heading == "Our History"
    assert chunks[0].metadata.image_url == "http://example.com/timeline.png"
    assert chunks[0].metadata.heading_context == "Our History"


def test_ocr_chunk_embed_text_includes_section():
    """embed_text for OCR chunks must include [Section: <heading>] prefix."""
    from chatbot.ingestion.chunker import _ocr_chunks_from_blocks
    from chatbot.config import ChunkingConfig

    doc = {
        "id": "doc-1",
        "url": "http://example.com/about-us",
        "content": {
            "ocr_blocks": [{
                "text": "2010 Founded. 2015 Series A raised. 2020 Expansion.",
                "image_url": "",
                "image_alt": "",
                "section_heading": "Our History",
                "order_index": 0,
                "content_source": "image_ocr",
            }]
        },
        "metadata": {"title": "About Us", "page_type": "about", "depth": 0},
        "content_hash": "",
    }
    chunks = _ocr_chunks_from_blocks(doc, ChunkingConfig())
    assert chunks[0].embed_text is not None
    assert "[Section: Our History]" in chunks[0].embed_text


def test_ocr_chunk_short_text_skipped():
    """OCR blocks with text shorter than 20 chars must not produce chunks."""
    from chatbot.ingestion.chunker import _ocr_chunks_from_blocks
    from chatbot.config import ChunkingConfig

    doc = {
        "id": "doc-short",
        "url": "http://example.com/about-us",
        "content": {
            "ocr_blocks": [{"text": "Hi", "section_heading": "", "order_index": 0, "content_source": "image_ocr"}]
        },
        "metadata": {"title": "About Us", "page_type": "about", "depth": 0},
        "content_hash": "",
    }
    chunks = _ocr_chunks_from_blocks(doc, ChunkingConfig())
    assert chunks == []


def test_ocr_chunks_empty_when_no_ocr_blocks():
    """chunk_enriched_document must not crash when ocr_blocks is absent."""
    from chatbot.ingestion.chunker import _ocr_chunks_from_blocks
    from chatbot.config import ChunkingConfig

    doc = {
        "id": "doc-no-ocr",
        "url": "http://example.com/page",
        "content": {},
        "metadata": {"title": "Page", "page_type": "page", "depth": 0},
        "content_hash": "",
    }
    assert _ocr_chunks_from_blocks(doc, ChunkingConfig()) == []


# ── content_extractor ordered_blocks tests ───────────────────────────────────

def test_ordered_blocks_ocr_follows_heading():
    """OCR block must appear immediately after its section heading in ordered_blocks."""
    from crawler.extractors.content_extractor import _extract_ordered_blocks
    from bs4 import BeautifulSoup

    html = "<h2>Our History</h2><p>Some intro.</p>"
    soup = BeautifulSoup(html, "lxml")
    ocr_blocks = [{
        "text": "2010 Founded",
        "section_heading": "Our History",
        "order_index": 0,
        "content_source": "image_ocr",
        "image_url": "",
        "image_alt": "",
    }]
    blocks = _extract_ordered_blocks(soup, ocr_blocks)
    heading_idx = next(i for i, b in enumerate(blocks) if b.get("type") == "heading" and "History" in b["text"])
    ocr_idx = next(i for i, b in enumerate(blocks) if b.get("content_source") == "image_ocr")
    assert ocr_idx == heading_idx + 1, "OCR block must immediately follow its section heading"


def test_blocks_to_full_text_joins_blocks():
    """_blocks_to_full_text must join non-empty block texts with double newlines."""
    from crawler.extractors.content_extractor import _blocks_to_full_text

    blocks = [
        {"text": "First block", "type": "heading"},
        {"text": "", "type": "paragraph"},
        {"text": "Second block", "type": "paragraph"},
    ]
    result = _blocks_to_full_text(blocks)
    assert result == "First block\n\nSecond block"
