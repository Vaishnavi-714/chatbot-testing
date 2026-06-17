"""Parent-child aware hierarchical chunker — produces three chunk stream types."""

from __future__ import annotations

import logging
import re
import uuid
from typing import List, Optional
from chatbot.config import ChunkingConfig
from chatbot.models.ingestion import Chunk, ChunkMetadata

log = logging.getLogger(__name__)


# URL path fragments that indicate structured person/list pages.
# Generic bootstrap set — used when SiteMetadataRegistry has no data yet.
_BOOTSTRAP_PERSON_PAGE_PATTERNS = {"/leadership", "/careers", "/team", "/about", "/our-team"}


def _get_person_page_patterns() -> set:
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            patterns = registry.get_person_page_patterns()
            if patterns:
                return patterns
    except Exception:
        pass
    return _BOOTSTRAP_PERSON_PAGE_PATTERNS


def _get_blog_root_paths() -> set:
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            paths = registry.get_blog_root_paths()
            if paths:
                return paths
    except Exception:
        pass
    return {"/blog", "/news", "/insights", "/articles", "/resources/insights"}


def _get_case_studies_root_paths() -> set:
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            paths = registry.get_case_studies_root_paths() if hasattr(registry, "get_case_studies_root_paths") else set()
            if paths:
                return paths
    except Exception:
        pass
    return {"/case-studies", "/resources/case-studies"}


def _get_services_root_paths() -> set:
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            paths = registry.get_services_root_paths() if hasattr(registry, "get_services_root_paths") else set()
            if paths:
                return paths
    except Exception:
        pass
    return {"/services", "/solutions", "/what-we-do"}

# Terms that indicate a paragraph is a job title/role (not a bio sentence)
_TITLE_PATTERN = re.compile(
    r"\b(Partner|CEO|President|Director|Manager|VP|Vice President|"
    r"Head|Lead|Officer|Consultant|Specialist|Engineer|Architect|"
    r"Founder|Co-Founder|CTO|CFO|COO|Principal|Managing|Executive)\b", re.I
)


def chunk_enriched_document(doc: dict, config: ChunkingConfig) -> List[Chunk]:
    """Process an EnrichedDocument dict into parent, child, summary, and entity chunks."""
    all_chunks: List[Chunk] = []
    doc_id = doc.get("id", str(uuid.uuid4()))
    url = str(doc.get("url", ""))
    content = doc.get("content", {})
    metadata = doc.get("metadata", {})
    parent_url = str(doc.get("parent_url", "")) or None
    child_context = doc.get("child_context", [])

    title = metadata.get("title", "")
    page_type = metadata.get("page_type", "page")
    depth = metadata.get("depth", 0)
    content_hash = doc.get("content_hash", "")
    headings = content.get("headings", [])

    # Stream 1: Parent-own chunks
    # Use section-aware chunking when ordered_blocks are available (preserves heading→content
    # grouping so each semantic section gets its own chunk rather than sliding-window splits
    # that mix unrelated sections together and degrade embedding quality).
    ordered_blocks = content.get("ordered_blocks", [])
    base_meta = ChunkMetadata(
        url=url, title=title, page_type=page_type,
        content_hash=content_hash, parent_url=parent_url,
        relationship_type="parent", depth=depth,
        child_count=len(child_context),
    )
    if ordered_blocks:
        parent_chunks = _chunk_by_sections(
            blocks=ordered_blocks,
            doc_id=doc_id,
            base_meta=base_meta,
            config=config,
            page_title=title,
        )
    else:
        parent_chunks = _chunk_text(
            text=content.get("full_text", ""),
            doc_id=doc_id,
            base_meta=base_meta,
            headings=headings,
            config=config,
            prefix="parent",
            page_title=title,
        )
    all_chunks.extend(parent_chunks)

    # Blog / case-studies index summary chunks: synthesize a human-readable anchor chunk
    # from child article titles so generic queries have a relevant match.
    parsed_path = url.split("?")[0].rstrip("/")
    is_blog_root = any(
        parsed_path == root.rstrip("/") or parsed_path.endswith(root.rstrip("/"))
        for root in _get_blog_root_paths()
    )
    is_case_studies_root = any(
        parsed_path == root.rstrip("/") or parsed_path.endswith(root.rstrip("/"))
        for root in _get_case_studies_root_paths()
    )
    if is_blog_root and child_context:
        blog_titles = [
            child.get("metadata", {}).get("title", child.get("link_text", ""))
            for child in child_context[:15]
        ]
        summary = (
            f"{title} — articles and insights.\n"
            "Topics covered include:\n" + "\n".join(f"- {t}" for t in blog_titles if t)
        )
        all_chunks.append(Chunk(
            id=f"{doc_id}_blog_index_summary",
            text=summary,
            embed_text=f"[{title}]\n{summary}",
            metadata=ChunkMetadata(
                url=url, title=title, page_type="blog_index",
                chunk_index=0, content_hash=content_hash,
                parent_url=parent_url,
                relationship_type="summary", depth=depth,
                child_count=len(child_context),
            ),
        ))
    if is_case_studies_root and child_context:
        cs_titles = [
            child.get("metadata", {}).get("title", child.get("link_text", ""))
            for child in child_context[:20]
        ]
        summary = (
            f"{title} — client success stories and case studies.\n"
            "Featured case studies:\n" + "\n".join(f"- {t}" for t in cs_titles if t)
        )
        all_chunks.append(Chunk(
            id=f"{doc_id}_case_studies_index_summary",
            text=summary,
            embed_text=f"[{title}]\n{summary}",
            metadata=ChunkMetadata(
                url=url, title=title, page_type="case_studies_index",
                chunk_index=0, content_hash=content_hash,
                parent_url=parent_url,
                relationship_type="summary", depth=depth,
                child_count=len(child_context),
            ),
        ))

    is_services_root = any(
        parsed_path == root.rstrip("/") or parsed_path.endswith(root.rstrip("/"))
        for root in _get_services_root_paths()
    )
    if is_services_root and child_context:
        svc_items = [
            child.get("metadata", {}).get("title", child.get("link_text", ""))
            for child in child_context[:20]
        ]
        svc_paras = []
        for child in child_context[:20]:
            paras = child.get("content", {}).get("paragraphs", [])
            svc_paras.append(paras[0][:150] if paras else "")
        lines = [f"- {t}: {p}" if p else f"- {t}" for t, p in zip(svc_items, svc_paras) if t]
        svc_summary = f"{title} — all services offered.\n" + "\n".join(lines)
        all_chunks.append(Chunk(
            id=f"{doc_id}_services_index_summary",
            text=svc_summary,
            embed_text=f"[{title}]\n{svc_summary}",
            metadata=ChunkMetadata(
                url=url, title=title, page_type="services_index",
                chunk_index=0, content_hash=content_hash,
                parent_url=parent_url,
                relationship_type="summary", depth=depth,
                child_count=len(child_context),
            ),
        ))

    # Stream 3: Parent-summary chunk (parent overview + one-liner per child)
    if child_context:
        paragraphs = content.get("paragraphs", [])
        first_para = paragraphs[0] if paragraphs else ""
        summary_lines = [f"{title}\n{first_para}"]
        for child in child_context:
            child_meta = child.get("metadata", {})
            child_content = child.get("content", {})
            child_paras = child_content.get("paragraphs", [])
            link_text = child.get("link_text", child_meta.get("title", ""))
            first = child_paras[0][:200] if child_paras else ""
            summary_lines.append(f"{link_text}: {first}")

        summary_text = "\n".join(summary_lines)
        all_chunks.append(Chunk(
            id=f"{doc_id}_parent_with_children_0",
            text=summary_text[:config.max_chunk_tokens * 4],
            metadata=ChunkMetadata(
                url=url, title=title, page_type=page_type,
                chunk_index=0, content_hash=content_hash,
                parent_url=parent_url,
                relationship_type="parent_with_children",
                depth=depth, child_count=len(child_context),
            ),
        ))

    # OCR chunks — one chunk per OCR/SVG block extracted from visual content
    ocr_chunks = _ocr_chunks_from_blocks(doc, config)
    all_chunks.extend(ocr_chunks)

    # Entity chunks — prefer structured person_records (card-level extraction) when
    # available; fall back to heading/paragraph positional pairing.
    if content.get("person_records"):
        entity_chunks = _entity_chunk_from_records(doc, config)
    else:
        entity_chunks = _entity_chunk_page(doc, config)
    all_chunks.extend(entity_chunks)

    # Zero-chunk guard: warn if a content page produced no indexable chunks
    if page_type in ("blog_post", "case_study") and not any(
        c.metadata.relationship_type == "parent" for c in all_chunks
    ):
        log.warning(
            "ZERO_CHUNKS page_type=%s url=%s — no parent chunks produced; "
            "page may be JS-rendered or below quality threshold",
            page_type, url,
        )

    # Stream 2: Child-own chunks (one level only — no recursion since every page is its own doc)
    for child in child_context:
        child_meta = child.get("metadata", {})
        child_content = child.get("content", {})
        link_text = child.get("link_text", child_meta.get("title", ""))
        child_title = child_meta.get("title", link_text)
        prefix_text = f"{title} > {link_text}: "
        child_full = prefix_text + child_content.get("full_text", "")
        child_id = child.get("id", str(uuid.uuid4()))
        child_url = str(child.get("url", ""))

        child_chunks = _chunk_text(
            text=child_full,
            doc_id=child_id,
            base_meta=ChunkMetadata(
                url=child_url,
                title=child_title,
                page_type=child_meta.get("page_type", "page"),
                content_hash=child.get("content_hash", ""),
                parent_url=url,
                relationship_type="child",
                depth=child_meta.get("depth", depth + 1),
                child_count=len(child.get("child_context", [])),
            ),
            headings=child_content.get("headings", []),
            config=config,
            prefix="child",
            page_title=child_title,
        )
        all_chunks.extend(child_chunks)

    return all_chunks


def _ocr_chunks_from_blocks(doc: dict, config: ChunkingConfig) -> List[Chunk]:
    """Create one chunk per OCR/SVG block, preserving section heading context."""
    url = doc.get("url", "")
    content = doc.get("content", {})
    ocr_blocks = content.get("ocr_blocks", [])
    if not ocr_blocks:
        return []

    metadata_base = doc.get("metadata", {})
    page_title = metadata_base.get("title", "")
    page_type = metadata_base.get("page_type", "page")
    doc_id = doc.get("id", str(uuid.uuid4()))
    content_hash = doc.get("content_hash", "")
    depth = metadata_base.get("depth", 0)
    max_chars = config.max_chunk_tokens * 4

    chunks: List[Chunk] = []
    for i, block in enumerate(ocr_blocks):
        # block may be a dict (from JSON) or an OcrBlock pydantic model
        if hasattr(block, "model_dump"):
            block = block.model_dump()
        text = block.get("text", "").strip()
        if len(text) < 20:
            continue
        text = text[:max_chars]
        section = block.get("section_heading", "")
        embed_text = (
            f"[{page_title}]\n[Section: {section}]\n{text}"
            if section
            else f"[{page_title}]\n{text}"
        )
        chunks.append(Chunk(
            id=f"{doc_id}_ocr_{i}",
            text=text,
            embed_text=embed_text,
            metadata=ChunkMetadata(
                url=url,
                title=page_title,
                page_type=page_type,
                chunk_index=i,
                heading_context=section,
                content_hash=content_hash,
                parent_url=doc.get("parent_url"),
                relationship_type="parent",
                depth=depth,
                child_count=0,
                content_source=block.get("content_source", "image_ocr"),
                image_url=block.get("image_url") or None,
                image_alt=block.get("image_alt") or None,
                order_index=block.get("order_index", i),
                section_heading=section or None,
            ),
        ))
    return chunks


def _entity_chunk_from_records(doc: dict, config: ChunkingConfig) -> List[Chunk]:
    """Create one entity chunk per person from card-level person_records.

    This path is preferred over _entity_chunk_page() because it uses name/title
    pairs extracted card-by-card from the DOM, so there is no positional pairing
    ambiguity and no risk of a shared title causing an offset shift.
    """
    url = doc.get("url", "")
    content = doc.get("content", {})
    person_records = content.get("person_records", [])
    if not person_records:
        return []

    metadata = doc.get("metadata", {})
    page_title = metadata.get("title", "")
    doc_id = doc.get("id", str(uuid.uuid4()))
    content_hash = doc.get("content_hash", "")
    depth = metadata.get("depth", 0)

    chunks = []
    for i, record in enumerate(person_records):
        name = record.get("name", "")
        role = record.get("title", "")
        bio  = record.get("bio", "")
        if not name:
            continue

        parts = [name]
        if role:
            parts.append(role)
        if bio:
            parts.append(bio)
        display_text = "\n".join(parts)
        embed_text = f"[{page_title}]\n{display_text}"

        chunks.append(Chunk(
            id=f"{doc_id}_entity_{i}",
            text=display_text,
            embed_text=embed_text,
            metadata=ChunkMetadata(
                url=url,
                title=page_title,
                page_type="leadership",
                chunk_index=i,
                heading_context=name,
                content_hash=content_hash,
                parent_url=doc.get("parent_url"),
                relationship_type="entity",
                depth=depth,
                child_count=0,
                person_name=name,
                role_title=role,
                entity_type="person",
            ),
        ))
    return chunks


def _entity_chunk_page(doc: dict, config: ChunkingConfig) -> List[Chunk]:
    """Create entity-aware chunks for structured person/list pages (e.g. /leadership)."""
    url = doc.get("url", "")
    if not any(pattern in url for pattern in _get_person_page_patterns()):
        return []

    content = doc.get("content", {})
    headings = content.get("headings", [])
    paragraphs = content.get("paragraphs", [])
    title = doc.get("metadata", {}).get("title", "")
    doc_id = doc.get("id", str(uuid.uuid4()))
    content_hash = doc.get("content_hash", "")
    depth = doc.get("metadata", {}).get("depth", 0)

    # Look for H3 headings that are short (1–3 words) — likely person names
    person_heads = [
        h for h in headings
        if 2 <= h.get("level", 10) <= 5 and 1 <= len(h.get("text", "").split()) <= 4
    ]
    if len(person_heads) < 2:
        return []

    # Collect short paragraphs that look like job titles, in order
    title_paras = [
        p for p in paragraphs
        if len(p.split()) < 20 and _TITLE_PATTERN.search(p)
    ]

    # Build an index from title paragraph → next non-title paragraph (bio candidate)
    title_para_set = set(title_paras)
    para_bio_map: dict = {}
    for j, para in enumerate(paragraphs):
        if para in title_para_set:
            # Find next paragraph that is NOT a title
            for k in range(j + 1, len(paragraphs)):
                candidate = paragraphs[k]
                if candidate not in title_para_set and len(candidate.split()) > 5:
                    para_bio_map[para] = candidate
                    break

    chunks = []
    for i, head in enumerate(person_heads):
        name = head["text"]
        bio_parts = []
        # Strict positional pairing: person_heads[i] always maps to title_paras[i].
        if i < len(title_paras):
            bio_parts.append(title_paras[i])

        role = bio_parts[0] if bio_parts else ""

        # Append bio paragraph if found for this role title
        if role and role in para_bio_map:
            bio_parts.append(para_bio_map[role])

        display_text = f"{name}\n" + "\n".join(bio_parts)
        embed_text = f"[{title}]\n{name}\n" + "\n".join(bio_parts)

        chunks.append(Chunk(
            id=f"{doc_id}_entity_{i}",
            text=display_text,
            embed_text=embed_text,
            metadata=ChunkMetadata(
                url=url,
                title=title,
                page_type="leadership",
                chunk_index=i,
                heading_context=name,
                content_hash=content_hash,
                parent_url=doc.get("parent_url"),
                relationship_type="entity",
                depth=depth,
                child_count=0,
                person_name=name,
                role_title=role,
                entity_type="person",
            ),
        ))
    return chunks


def _chunk_by_sections(
    blocks: list,
    doc_id: str,
    base_meta: ChunkMetadata,
    config: ChunkingConfig,
    page_title: str = "",
) -> List[Chunk]:
    """Section-aware chunker — groups ordered_blocks by heading→content.

    Strategy:
    - Each heading starts a new section (heading + following non-heading blocks).
    - Sections that meet the min size threshold are emitted as individual chunks.
    - Sections that are too short are accumulated into a buffer and merged with
      adjacent short sections, producing one combined chunk.  This handles pages
      where each "card" is only a heading + 1-2 sentence description (e.g. AI
      capabilities, product accelerators) — merging keeps all related cards in one
      chunk so a query like "AI capabilities" retrieves all eight capabilities at once.
    - Sections that exceed max_chars are split at paragraph boundaries.
    """
    if not blocks:
        return []

    max_chars = config.max_chunk_tokens * 4
    min_chars = config.min_chunk_tokens * 4

    # ── Pass 1: build section list ─────────────────────────────────────────────
    # Each section dict: {"heading": str, "lines": list[str], "group": str}
    # "group" is the most recent heading that had no direct content (e.g. "What
    # we deliver.") — used in Pass 2 to flush the buffer when the conceptual
    # group changes, so AI Studio feature cards and service cards don't merge
    # into the same buffer chunk.
    sections: list = []
    current: dict = {"heading": "", "lines": [], "group": ""}
    parent_group: str = ""   # last heading that had no content of its own
    for block in blocks:
        if hasattr(block, "model_dump"):
            block = block.model_dump()
        btype = block.get("type", "")
        text = (block.get("text") or "").strip()
        if not text:
            continue
        if btype == "heading":
            if current["lines"]:
                sections.append(dict(current))
                parent_group = ""  # reset group tracker after a section with content
            else:
                # Empty heading (no direct content) — treat as a group/section
                # boundary marker so the next batch of short sections gets its
                # own buffer group distinct from the previous batch.
                parent_group = current["heading"] if current["heading"] else parent_group
            current = {"heading": text, "lines": [], "group": parent_group}
        else:
            current["lines"].append(text)
    if current["lines"]:
        sections.append(current)
    if not sections:
        return []

    def _section_text(s: dict) -> str:
        h, lines = s["heading"], s["lines"]
        body = "\n\n".join(lines)
        return (h + "\n\n" + body) if h else body

    # ── Pass 2: merge small sections, split large ones, emit chunks ───────────
    chunks: List[Chunk] = []
    chunk_index = 0
    buf_sections: list = []   # accumulates short sections
    buf_len: int = 0
    buf_first_heading: str = ""
    buf_group: str = ""       # "group" of sections currently in the buffer

    def _flush_buffer() -> None:
        nonlocal chunk_index, buf_sections, buf_len, buf_first_heading, buf_group
        if not buf_sections:
            return
        combined = "\n\n".join(_section_text(s) for s in buf_sections)
        if combined.strip():
            # Prefer the parent-group label (e.g. "What we deliver.") over the
            # first sub-heading (e.g. "AI Led Business Transformation") so the
            # section context in embed_text is semantically meaningful.
            heading_ctx = buf_group or buf_first_heading
            embed_text = (
                f"[{page_title}]\n[Section: {heading_ctx}]\n{combined}"
                if heading_ctx and page_title
                else f"[{page_title}]\n{combined}"
                if page_title
                else combined
            )
            meta = base_meta.model_copy(update={
                "chunk_index": chunk_index,
                "heading_context": heading_ctx or None,
            })
            chunks.append(Chunk(
                id=f"{doc_id}_section_{chunk_index}",
                text=combined,
                embed_text=embed_text,
                metadata=meta,
            ))
            chunk_index += 1
        buf_sections = []
        buf_len = 0
        buf_first_heading = ""
        buf_group = ""

    for section in sections:
        stext = _section_text(section)
        slen = len(stext)

        if not stext.strip():
            continue

        if slen >= min_chars and slen <= max_chars:
            # Standalone section — flush any buffered short sections first
            _flush_buffer()
            heading = section["heading"]
            embed_text = (
                f"[{page_title}]\n[Section: {heading}]\n{stext}"
                if heading and page_title
                else f"[{page_title}]\n{stext}"
                if page_title
                else stext
            )
            meta = base_meta.model_copy(update={
                "chunk_index": chunk_index,
                "heading_context": heading or None,
            })
            chunks.append(Chunk(
                id=f"{doc_id}_section_{chunk_index}",
                text=stext,
                embed_text=embed_text,
                metadata=meta,
            ))
            chunk_index += 1

        elif slen > max_chars:
            # Oversized — flush buffer, then split this section
            _flush_buffer()
            sub_chunks = _split_long_section(
                section_text=stext,
                heading=section["heading"],
                doc_id=doc_id,
                base_meta=base_meta,
                config=config,
                page_title=page_title,
                start_index=chunk_index,
            )
            chunks.extend(sub_chunks)
            chunk_index += len(sub_chunks)

        else:
            # Short section — accumulate into buffer
            section_group = section.get("group", "")
            if buf_len + slen > max_chars:
                # Buffer would overflow — flush it first
                _flush_buffer()
            elif buf_sections and section_group and section_group != buf_group:
                # New conceptual group (e.g. switching from AI Studio feature
                # cards to "What we deliver." service cards) — flush so each
                # group gets its own chunk with an accurate section label.
                _flush_buffer()
            if not buf_sections:
                buf_first_heading = section["heading"]
                buf_group = section_group
            buf_sections.append(section)
            buf_len += slen

    # Flush any remaining buffered sections
    _flush_buffer()

    return chunks


def _split_long_section(
    section_text: str,
    heading: str,
    doc_id: str,
    base_meta: ChunkMetadata,
    config: ChunkingConfig,
    page_title: str,
    start_index: int,
) -> List[Chunk]:
    """Split a single oversized section using paragraph boundaries."""
    max_chars = config.max_chunk_tokens * 4
    min_chars = config.min_chunk_tokens * 4
    overlap_chars = config.overlap_tokens * 4

    chunks: List[Chunk] = []
    chunk_index = start_index
    start = 0
    text = section_text

    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            for sep in ["\n\n", ".\n", ". ", "\n"]:
                pos = text.rfind(sep, start, end)
                if pos > start + min_chars:
                    end = pos + len(sep)
                    break
        chunk_text = text[start:end].strip()
        if len(chunk_text) >= min_chars:
            embed_text = (
                f"[{page_title}]\n[Section: {heading}]\n{chunk_text}"
                if heading and page_title
                else f"[{page_title}]\n{chunk_text}"
                if page_title
                else chunk_text
            )
            meta = base_meta.model_copy(update={
                "chunk_index": chunk_index,
                "heading_context": heading or None,
            })
            chunks.append(Chunk(
                id=f"{doc_id}_section_{chunk_index}",
                text=chunk_text,
                embed_text=embed_text,
                metadata=meta,
            ))
            chunk_index += 1
        start = end - overlap_chars if end < len(text) else len(text)

    return chunks


def _chunk_text(
    text: str,
    doc_id: str,
    base_meta: ChunkMetadata,
    headings: list,
    config: ChunkingConfig,
    prefix: str = "chunk",
    page_title: str = "",
) -> List[Chunk]:
    if not text or not text.strip():
        return []

    max_chars = config.max_chunk_tokens * 4
    overlap_chars = config.overlap_tokens * 4
    min_chars = config.min_chunk_tokens * 4

    chunks = []
    start = 0
    chunk_index = 0
    current_heading = _get_initial_heading(headings)

    while start < len(text):
        end = min(start + max_chars, len(text))

        if end < len(text):
            for sep in [". ", ".\n", "\n\n", "\n"]:
                pos = text.rfind(sep, start, end)
                if pos > start + min_chars:
                    end = pos + len(sep)
                    break

        chunk_text = text[start:end].strip()
        if len(chunk_text) >= min_chars:
            heading_ctx = _find_heading_context(text, start, headings)
            meta = base_meta.model_copy(update={
                "chunk_index": chunk_index,
                "heading_context": heading_ctx or current_heading,
            })
            # Prepend page title for embedding so short chunks embed with page context
            embed_text = (f"[{page_title}]\n{chunk_text}" if page_title else None)
            chunks.append(Chunk(
                id=f"{doc_id}_{prefix}_{chunk_index}",
                text=chunk_text,
                embed_text=embed_text,
                metadata=meta,
            ))
            chunk_index += 1

        start = end - overlap_chars if end < len(text) else len(text)

    return chunks


def _get_initial_heading(headings: list) -> Optional[str]:
    for h in headings:
        if h.get("level", 10) <= 2:
            return h.get("text", "")
    return None


def _find_heading_context(text: str, position: int, headings: list) -> Optional[str]:
    """Return the last heading that appears before `position` in the text."""
    best = None
    for h in headings:
        heading_text = h.get("text", "")
        if not heading_text:
            continue
        idx = text.find(heading_text)
        if 0 <= idx < position:
            best = heading_text
    return best
