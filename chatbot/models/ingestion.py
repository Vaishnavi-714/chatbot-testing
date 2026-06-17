"""Ingestion pipeline data models — chunks for pgvector indexing."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel


class ChunkMetadata(BaseModel):
    url: str
    title: str
    page_type: str = "page"
    chunk_index: int = 0
    heading_context: Optional[str] = None
    content_hash: str = ""
    parent_url: Optional[str] = None
    relationship_type: Literal["parent", "child", "parent_with_children", "entity", "summary"] = "parent"
    depth: int = 0
    child_count: int = 0
    person_name: Optional[str] = None   # set on leadership entity chunks
    role_title: Optional[str] = None    # set on leadership entity chunks
    entity_type: Optional[str] = None   # "person" for leadership entity chunks
    # OCR / visual content fields
    content_source: str = "html_text"   # "html_text" | "image_ocr" | "svg_text" | "card_text"
    image_url: Optional[str] = None     # source image URL for OCR chunks
    image_alt: Optional[str] = None     # alt text of the source image
    order_index: int = 0                # position in DOM order on the page
    section_heading: Optional[str] = None  # section heading under which this chunk falls
    slug: Optional[str] = None           # URL path slug (last path segment)
    parent_page_type: Optional[str] = None  # page_type of the parent document


class Chunk(BaseModel):
    id: str
    text: str
    embed_text: Optional[str] = None  # if set, use this for embedding instead of text
    metadata: ChunkMetadata
