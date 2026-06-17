"""Unit tests for Insights & Case Studies chunking fixes (Section 10.2)."""

from __future__ import annotations

import uuid

import pytest

from chatbot.config import ChunkingConfig
from chatbot.ingestion.chunker import chunk_enriched_document

_CFG = ChunkingConfig()


def _make_doc(
    url: str,
    page_type: str,
    full_text: str = "",
    paragraphs: list | None = None,
    headings: list | None = None,
    title: str = "Test Page",
    child_context: list | None = None,
) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "url": url,
        "parent_url": None,
        "content_hash": "abc123",
        "metadata": {
            "title": title,
            "page_type": page_type,
            "depth": 1,
        },
        "content": {
            "full_text": full_text,
            "paragraphs": paragraphs or [],
            "headings": headings or [],
            "ordered_blocks": [],
        },
        "child_context": child_context or [],
    }


# ──────────────────────────────────────────────────────────────────────────────
# 10.2.1  blog_index summary chunk is emitted when children are present
# ──────────────────────────────────────────────────────────────────────────────

def test_blog_index_summary_chunk_generated():
    children = [
        {"id": str(uuid.uuid4()), "url": f"https://technossus.com/resources/insights/post-{i}",
         "link_text": f"Insight {i}", "content_hash": "x",
         "metadata": {"title": f"Insight Article {i}", "page_type": "blog_post", "depth": 2},
         "content": {"full_text": "body", "paragraphs": ["body"], "headings": [], "ordered_blocks": []},
         "child_context": []}
        for i in range(3)
    ]
    doc = _make_doc(
        url="https://technossus.com/resources/insights",
        page_type="blog_index",
        full_text="Insights listing page.",
        title="Technossus Insights",
        child_context=children,
    )
    chunks = chunk_enriched_document(doc, _CFG)
    summary_chunks = [c for c in chunks if c.id.endswith("_blog_index_summary")]
    assert len(summary_chunks) == 1, "Expected exactly one blog_index_summary chunk"
    assert "Insight Article 0" in summary_chunks[0].text or "Insight 0" in summary_chunks[0].text


def test_blog_index_summary_not_emitted_without_children():
    doc = _make_doc(
        url="https://technossus.com/resources/insights",
        page_type="blog_index",
        full_text="Insights page with no children.",
        title="Technossus Insights",
    )
    chunks = chunk_enriched_document(doc, _CFG)
    summary_chunks = [c for c in chunks if c.id.endswith("_blog_index_summary")]
    assert len(summary_chunks) == 0


# ──────────────────────────────────────────────────────────────────────────────
# 10.2.2  case_studies_index summary chunk
# ──────────────────────────────────────────────────────────────────────────────

def test_case_studies_index_summary_chunk_generated():
    children = [
        {"id": str(uuid.uuid4()), "url": f"https://technossus.com/resources/case-studies/cs-{i}",
         "link_text": f"Case Study {i}", "content_hash": "y",
         "metadata": {"title": f"Client Success Story {i}", "page_type": "case_study", "depth": 2},
         "content": {"full_text": "body", "paragraphs": ["body"], "headings": [], "ordered_blocks": []},
         "child_context": []}
        for i in range(4)
    ]
    doc = _make_doc(
        url="https://technossus.com/resources/case-studies",
        page_type="case_studies_index",
        full_text="Case studies listing.",
        title="Case Studies",
        child_context=children,
    )
    chunks = chunk_enriched_document(doc, _CFG)
    summary_chunks = [c for c in chunks if c.id.endswith("_case_studies_index_summary")]
    assert len(summary_chunks) == 1, "Expected exactly one case_studies_index_summary chunk"
    summary_text = summary_chunks[0].text
    assert "case stud" in summary_text.lower()


# ──────────────────────────────────────────────────────────────────────────────
# 10.2.3  blog_post page produces at least one chunk
# ──────────────────────────────────────────────────────────────────────────────

def test_insight_produces_at_least_one_chunk():
    doc = _make_doc(
        url="https://technossus.com/resources/insights/gen-ai-evolution",
        page_type="blog_post",
        full_text=(
            "The Evolution of Generative AI\n\n"
            "Generative AI has transformed enterprise software over the past three years. "
            "From large language models to multimodal systems, the landscape has shifted. "
            "Enterprises now deploy AI agents at scale, automating complex workflows. "
            "Technossus has helped multiple clients navigate this transformation. "
            "In this article, we explore key milestones and future directions."
        ),
        title="The Evolution of Generative AI",
    )
    chunks = chunk_enriched_document(doc, _CFG)
    assert len(chunks) >= 1, f"Expected at least 1 chunk from blog_post, got {len(chunks)}"


# ──────────────────────────────────────────────────────────────────────────────
# 10.2.4  case_study page produces chunks
# ──────────────────────────────────────────────────────────────────────────────

def test_case_study_produces_at_least_one_chunk():
    doc = _make_doc(
        url="https://technossus.com/resources/case-studies/healthcare-mobile",
        page_type="case_study",
        full_text=(
            "Healthcare Mobile Platform\n\n"
            "Challenge\n"
            "The client needed a mobile app to manage clinical trial data across 50 sites. "
            "Legacy systems were paper-based, causing delays and data errors.\n\n"
            "Solution\n"
            "Technossus built a React Native mobile platform integrated with Azure Health APIs. "
            "The solution included offline sync, biometric authentication, and real-time dashboards.\n\n"
            "Results\n"
            "Data capture time reduced by 60%. Errors dropped by 80%. "
            "FDA audit readiness achieved within 6 months of deployment."
        ),
        title="Healthcare Mobile Platform",
        headings=[
            {"level": 1, "text": "Healthcare Mobile Platform"},
            {"level": 2, "text": "Challenge"},
            {"level": 2, "text": "Solution"},
            {"level": 2, "text": "Results"},
        ],
    )
    chunks = chunk_enriched_document(doc, _CFG)
    assert len(chunks) >= 1, f"Expected at least 1 chunk from case_study, got {len(chunks)}"


# ──────────────────────────────────────────────────────────────────────────────
# 10.2.5  Chunk metadata has required fields on content pages
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("page_type,url", [
    ("blog_post", "https://technossus.com/resources/insights/gen-ai"),
    ("case_study", "https://technossus.com/resources/case-studies/fintech-platform"),
])
def test_chunk_metadata_has_url_title_page_type_and_hash(page_type, url):
    long_text = (
        "Sample content for testing metadata completeness. "
        "This paragraph has enough text to exceed the minimum chunk size threshold "
        "and should produce at least one indexable chunk in the output stream. "
        "We include additional sentences here to ensure the total character count "
        "is well above the 320-character minimum required by the default ChunkingConfig. "
        "Generative AI, cloud platforms, and data engineering are key focus areas. "
        "Technossus has delivered solutions across healthcare, finance, and retail. "
        "Our engineers build scalable, secure systems that meet enterprise standards. "
        "This content exists purely to satisfy the chunker minimum length threshold."
    )
    doc = _make_doc(
        url=url,
        page_type=page_type,
        full_text=long_text,
        title="Sample Content Page",
    )
    chunks = chunk_enriched_document(doc, _CFG)
    assert chunks, f"No chunks produced for {page_type}"
    for chunk in chunks:
        meta = chunk.metadata
        assert meta.url, f"chunk.metadata.url is empty for {chunk.id}"
        assert meta.title, f"chunk.metadata.title is empty for {chunk.id}"
        assert meta.page_type, f"chunk.metadata.page_type is empty for {chunk.id}"
        assert meta.content_hash, f"chunk.metadata.content_hash is empty for {chunk.id}"


# ──────────────────────────────────────────────────────────────────────────────
# 10.2.6  Indexer serializes new fields
# ──────────────────────────────────────────────────────────────────────────────

def test_serialized_metadata_includes_new_fields():
    from chatbot.ingestion.indexer import _serialize_metadata
    from chatbot.models.ingestion import Chunk, ChunkMetadata

    chunk = Chunk(
        id="test_001",
        text="sample text",
        metadata=ChunkMetadata(
            url="https://technossus.com/resources/insights/ai-trends",
            title="AI Trends",
            page_type="blog_post",
            content_hash="deadbeef",
            section_heading="Key Findings",
            slug="ai-trends",
            content_source="html_text",
            order_index=3,
            parent_page_type="blog_index",
        ),
    )
    serialized = _serialize_metadata(chunk)
    assert serialized["section_heading"] == "Key Findings"
    assert serialized["slug"] == "ai-trends"
    assert serialized["content_source"] == "html_text"
    assert serialized["order_index"] == 3
    assert serialized["parent_page_type"] == "blog_index"
