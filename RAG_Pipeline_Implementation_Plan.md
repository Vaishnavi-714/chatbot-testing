# TechnoAI Chatbot — RAG Pipeline Diagnosis & Implementation Plan

**Date:** June 5, 2026  
**Scope:** Ingestion → Chunking → Embedding → Indexing → Retrieval → Answer Generation

---

## Executive Summary

The chatbot fails to answer questions about specific leaders (e.g., "Who is Giri Kalluri?") and other site-specific content even though 82 pages were successfully crawled. The audit identified 7 defects spanning enrichment, content extraction, chunking, and retrieval. Two are critical and account for most failures.

---

## Section 1 — Pipeline Audit

### 1.1 Crawl Layer — `pages.jsonl` ✅

| Field | Value |
|---|---|
| Pages scraped | 82 (2 failed: `/cdn-cgi/l/email-protection`, `/leadership-team` — both 404) |
| Graph edges | 83 edges in `page_graph.jsonl` |
| Total content | ~235 KB across all pages |
| Status | **Healthy** — all reachable pages captured |

---

### 1.2 Enrichment Layer — `pages_enriched.jsonl` 🔴 CRITICAL

| Field | Value |
|---|---|
| Documents written | **1** (expected: 82) |
| Root cause | `ContextMerger.build_enriched_documents()` only writes pages that do **not** appear as `child_url` in `page_graph.jsonl`. Since the homepage links to every other page, all 81 others appear as children — making the homepage the only root. |
| Impact | Ingestion pipeline processes 1 document. The chunker recursively reaches all children (~168 chunks total), but every non-homepage page is indexed as an anonymous child fragment with no standalone retrieval identity. |
| Evidence | `crawl_metadata.json`: `enriched_docs = 1`. `wc -l pages_enriched.jsonl` = 1. |

---

### 1.3 Content Extraction — Navigation Boilerplate 🔴 CRITICAL

| Field | Value |
|---|---|
| File | `crawler/extractors/content_extractor.py` |
| What's stripped | `_BOILERPLATE_TAGS` removes `<nav>`, `<header>`, `<footer>`. `_UNWANTED_CLASSES` targets common CMS class names. |
| What leaks through | Technossus renders its site-wide nav as **`<ul><li>` lists**, not inside `<nav>`. Since `<ul>` and `<li>` are in `_SAFE_TAGS`, they are never removed. |
| Result | Every page ends with 400–600 chars of identical nav text: `• About Our Mission Leadership Careers • Industries Financial Aerospace...` |
| Consequence | The word "leadership" appears in the nav boilerplate of all 82 pages. A query for "leadership team" returns noise from every page before finding the actual `/leadership` page. |

---

### 1.4 Chunking Layer 🟠 HIGH

#### 1.4a — `_find_heading_context()` always returns `None`

- **File:** `chatbot/ingestion/chunker.py`
- **Issue:** The function body is just `return None`. Heading context is never stored in chunk metadata, so structural context (e.g., which heading a chunk falls under) is completely lost.

#### 1.4b — No Entity-Aware Chunking for Structured Pages

- **Applies to:** `/leadership`, `/careers`, `/contact`
- **Issue:** The leadership page lists all names as headings, then all titles as separate paragraphs below — not adjacent in the HTML. The character-boundary chunker splits them across chunk boundaries. A query like "who is Giri Kalluri" can't find a single chunk connecting name and title.
- **Leadership page structure observed:**
  - Names: Ravnish Bhalla, Giri Kalluri, Kumar Gaurav, Sham Ramakrishnan, Dainish Hingwe, Sambit Mohanty, Basudev Pal, Zia Rahman, Anna Almquist
  - Titles listed separately: "Managing Partner, Technossus USA", "CEO & President, Technossus India", etc.

#### 1.4c — No Page-Title Prefix on Chunks

- Short/dense chunks (e.g., a bare list of names) embed without any page context, making embedding distance less meaningful for page-level questions.

---

### 1.5 Embedding Layer ✅

| Field | Value |
|---|---|
| Model | `nomic-embed-text` via Ollama (768 dimensions) |
| Normalization | L2-normalized — correct for cosine distance |
| Status | **No issues.** The quality problem is in the text going in, not the model. |

---

### 1.6 Indexing Layer — pgvector ✅

| Field | Value |
|---|---|
| Schema | Flat columns for all metadata (url, title, page_type, etc.) — correct |
| Index | IVFFlat with `lists=100`, `vector_cosine_ops` — appropriate for the scale |
| Upsert | Correct `ON CONFLICT DO UPDATE` with `execute_batch` |
| Status | **No issues.** Data that reaches the indexer is stored correctly. |

---

### 1.7 Retrieval Layer 🟠 HIGH

#### 1.7a — `min_retrieval_score = 0.60` Too Aggressive

- **Config:** `chatbot/config.py` and `config/settings.yaml`
- **Issue:** Score = `1 - cosine_distance`. A threshold of 0.60 means only chunks within distance 0.40 pass. With nav-contaminated chunks, entity queries like "who is Giri Kalluri" may score 0.50–0.58 on the best matching chunk and be filtered out entirely.
- **Result:** Retrieval returns 0 results → LLM correctly replies "I may not have enough information."

---

### 1.8 Answer Generation 🟡 MINOR

- `max_tokens_answer = 400` is sufficient.
- The prompt correctly instructs: *"Answer ONLY from the context above. If insufficient, say so."*
- The fallback phrase "I may not have enough information on that specific topic right now" is triggered by **empty retrieval context** — a retrieval failure, not a generation failure. The LLM itself is working correctly.

---

### 1.9 Intent Routing 🟡 MINOR

- `leadership_query` is correctly routed to the RAG pipeline (not guardrail).
- **Concern:** "who is Giri Kalluri?" may be classified as `out_of_scope` or `general_help` with confidence < 0.75 since llama3 may not confidently map it to `leadership_query` without clear keywords. This sends it to the guardrail before RAG ever runs.
- "How does the leadership team drive execution excellence?" very likely hits the guardrail — phrasing is uncommon and may classify as `out_of_scope` with high confidence.

---

## Section 2 — Root Cause Summary

| Layer | Issue | Impact | Severity |
|---|---|---|---|
| Enrichment | `ContextMerger` writes only 1 root doc; 81 pages indexed as anonymous child fragments | Pages lack standalone retrieval identity | 🔴 Critical |
| Extraction | Nav menu `<ul>/<li>` not stripped — leaks into every chunk | Every chunk contaminated; "leadership" keyword noise on all 82 pages | 🔴 Critical |
| Chunking | `_find_heading_context()` always returns `None` | Chunks lose structural context | 🟠 High |
| Chunking | No entity-aware chunking for name+title structured pages | Name-title associations broken across chunk boundaries | 🟠 High |
| Chunking | No page-title prefix on chunk text | Short chunks embed without page context | 🟡 Medium |
| Retrieval | `min_retrieval_score=0.60` filters valid chunks | Answers discarded before LLM sees them | 🟠 High |
| Intent | Person-specific queries may misclassify as `out_of_scope` | Guardrail fires before RAG runs | 🟡 Medium |

---

## Section 3 — Implementation Plan

### Fix 1 — ContextMerger: Write Every Page as an Enriched Document 🔴

**File:** `crawler/graph/context_merger.py`

The core bug: only "root" pages (pages with no parent in the graph) are written to `pages_enriched.jsonl`. Replace the root-only filter with a loop over every page.

**Current (broken):**
```python
# Writes only pages that don't appear as children in graph
all_child_urls = {child for children in adjacency.values() for child, _ in children}
root_urls = [url for url in pages if url not in all_child_urls]

count = 0
with open(output_path, "w", encoding="utf-8") as f:
    for root_url in root_urls:
        enriched = _build_enriched(root_url, pages, adjacency)
        f.write(enriched.model_dump_json() + "\n")
        count += 1
```

**Fixed:**
```python
# Write every page as an independent enriched document
count = 0
with open(output_path, "w", encoding="utf-8") as f:
    for url in pages:
        try:
            enriched = _build_enriched_flat(url, pages, adjacency)
            f.write(enriched.model_dump_json() + "\n")
            count += 1
        except Exception as e:
            log.error(f"Failed to enrich {url}: {e}")
```

Add a new `_build_enriched_flat()` that attaches only **one level** of child context (direct children only, not recursive). This prevents duplicating content across multiple parents:

```python
def _build_enriched_flat(
    url: str,
    pages: Dict[str, CrawledDocument],
    adjacency: Dict[str, List[Tuple[str, str]]],
) -> EnrichedDocument:
    doc = pages[url]
    children_data = adjacency.get(url, [])

    child_contexts: List[ChildContext] = []
    for child_url, link_text in children_data:
        if child_url in pages:
            child_doc = pages[child_url]
            child_contexts.append(ChildContext(
                id=child_doc.id,
                url=child_doc.url,
                link_text=link_text,
                metadata=child_doc.metadata,
                content=child_doc.content,
                child_context=[],  # One level only — no deep nesting
            ))

    return EnrichedDocument(
        id=doc.id,
        url=doc.url,
        parent_url=doc.parent_url,
        crawled_at=doc.crawled_at,
        content_hash=doc.content_hash,
        metadata=doc.metadata,
        content=doc.content,
        links=doc.links,
        child_context=child_contexts,
        crawl_status=doc.crawl_status,
    )
```

**Expected result:** `pages_enriched.jsonl` grows from 1 line → 82 lines. Chunk count grows from ~168 → ~800–1,200. Every page is independently retrievable.

---

### Fix 2 — Strip Technossus Navigation Boilerplate 🔴

**File:** `crawler/extractors/content_extractor.py`

#### Approach A — Corpus-Frequency Deduplication (Recommended)

Run as a post-processing step after all pages are crawled. Any list text appearing in >40% of pages is global boilerplate and should be stripped:

```python
# New file: crawler/processors/corpus_cleaner.py

from collections import Counter
from pathlib import Path
import json

def strip_corpus_boilerplate(output_dir: str) -> int:
    pages_path = Path(output_dir) / "pages.jsonl"
    pages = []
    with open(pages_path) as f:
        for line in f:
            if line.strip():
                pages.append(json.loads(line))

    # Pass 1: count list occurrences across all pages
    list_counts = Counter()
    for page in pages:
        for lst in page.get("content", {}).get("lists", []):
            list_counts[lst[:300]] += 1

    # Pass 2: mark as boilerplate if in >40% of pages
    threshold = len(pages) * 0.4
    boilerplate = {text for text, count in list_counts.items() if count > threshold}

    # Pass 3: strip boilerplate and rebuild full_text
    cleaned = 0
    for page in pages:
        content = page.get("content", {})
        original_lists = content.get("lists", [])
        filtered_lists = [l for l in original_lists if l[:300] not in boilerplate]
        if len(filtered_lists) < len(original_lists):
            content["lists"] = filtered_lists
            # Rebuild full_text
            parts = (
                [h["text"] for h in content.get("headings", [])]
                + content.get("paragraphs", [])
                + filtered_lists
                + content.get("tables", [])
            )
            content["full_text"] = "\n\n".join(p for p in parts if p.strip())
            cleaned += 1

    # Rewrite pages.jsonl
    with open(pages_path, "w") as f:
        for page in pages:
            f.write(json.dumps(page) + "\n")

    return cleaned
```

Call `strip_corpus_boilerplate(output_dir)` in `crawler/main.py` before `ContextMerger.build_enriched_documents()`.

#### Approach B — Structural Heuristic (Fallback / Add to extractor)

Detect nav-like lists during extraction and remove them immediately:

```python
# Add to crawler/extractors/content_extractor.py

import re

_NAV_TERMS = re.compile(
    r'^(Our Mission|Leadership|Careers|Services|Industries|Blog|Contact|'
    r'Financial|Aerospace|Healthcare|Case Studies|About|Home|'
    r'AI Led Business Transformation|Cloud Consulting|Data & Analytics|'
    r'Digital Experience Design|Product Engineering|Software Testing)$', re.I
)

def _is_nav_list(tag) -> bool:
    """Return True if this list is a navigation menu."""
    items = [li.get_text(strip=True) for li in tag.find_all("li")]
    if len(items) < 3:
        return False
    nav_count = sum(1 for i in items if _NAV_TERMS.match(i))
    return nav_count / len(items) > 0.6  # >60% nav items = nav list

# In _remove_boilerplate(), add after the existing logic:
def _remove_boilerplate(soup: BeautifulSoup) -> None:
    # ... existing tag/class removal ...

    # Strip navigation lists that slipped through
    for ul in list(soup.find_all(["ul", "ol"])):
        if ul.parent is None:
            continue
        if _is_nav_list(ul):
            ul.decompose()
```

**Expected result:** Nav boilerplate removed from all 82 pages. Each page's `full_text` shrinks by ~400–600 chars of noise. Embedding quality improves significantly.

---

### Fix 3 — Entity-Aware Chunking for Person/List Pages 🟠

**File:** `chatbot/ingestion/chunker.py`

For pages with a [Name → Title] structure, create one chunk per person that ties name and title together:

```python
# Add to chatbot/ingestion/chunker.py

_PERSON_PAGE_URLS = {"/leadership", "/careers", "/team", "/about"}

def entity_chunk_page(doc: dict, config: ChunkingConfig) -> List[Chunk]:
    """Create entity-aware chunks for structured person/list pages."""
    url = doc.get("url", "")
    # Only apply to known structured pages
    if not any(pattern in url for pattern in _PERSON_PAGE_URLS):
        return []

    content = doc.get("content", {})
    headings = content.get("headings", [])
    paragraphs = content.get("paragraphs", [])
    title = doc.get("metadata", {}).get("title", "")
    doc_id = doc.get("id", str(uuid.uuid4()))

    # Detect person-heading pattern: H2/H3 with 1–5 words (likely a name)
    person_heads = [
        h for h in headings
        if h.get("level", 10) >= 2 and 1 <= len(h.get("text", "").split()) <= 5
    ]
    if len(person_heads) < 2:
        return []  # Not a structured person page

    chunks = []
    para_idx = 0
    for i, head in enumerate(person_heads):
        name = head["text"]
        # Collect the next 1–3 short paragraphs as title/bio
        bio_parts = []
        for para in paragraphs[para_idx: para_idx + 3]:
            if len(para.split()) < 20:  # Short = likely a title or role
                bio_parts.append(para)
                para_idx += 1
            else:
                break

        entity_text = f"[{title}]\n{name}\n" + "\n".join(bio_parts)
        chunks.append(Chunk(
            id=f"{doc_id}_entity_{i}",
            text=entity_text,
            metadata=ChunkMetadata(
                url=url,
                title=title,
                page_type="leadership",
                chunk_index=i,
                heading_context=name,
                content_hash=doc.get("content_hash", ""),
                parent_url=doc.get("parent_url"),
                relationship_type="entity",
                depth=doc.get("metadata", {}).get("depth", 0),
                child_count=0,
            ),
        ))
    return chunks
```

Then call it inside `chunk_enriched_document()`:

```python
def chunk_enriched_document(doc: dict, config: ChunkingConfig) -> List[Chunk]:
    all_chunks: List[Chunk] = []
    # ... existing parent/child chunking ...

    # Add entity chunks for structured person pages
    entity_chunks = entity_chunk_page(doc, config)
    all_chunks.extend(entity_chunks)

    return all_chunks
```

**Expected result:** Chunks like `"[Leadership | Technossus CA]\nGiri Kalluri\nManaging Partner, Technossus USA"` exist as dedicated vectors. Person-specific queries will find them at high similarity.

---

### Fix 4 — Add Page-Title Prefix to All Chunk Text 🟡

**File:** `chatbot/ingestion/chunker.py` — `_chunk_text()`

Prepend the page title to each chunk before embedding so the embedding captures page context:

```python
# In _chunk_text(), after building chunk_text:

page_prefix = f"[{base_meta.title}]\n" if base_meta.title else ""
display_text = chunk_text               # stored in DB, shown to user
embed_text = page_prefix + chunk_text   # used for embedding only

chunks.append(Chunk(
    id=f"{doc_id}_{prefix}_{chunk_index}",
    text=display_text,
    embed_text=embed_text,   # add this optional field to Chunk model
    metadata=meta,
))
```

Add `embed_text: Optional[str] = None` to `chatbot/models/ingestion.py` `Chunk` model. Update `embedder.py` to use `c.embed_text or c.text` when building the texts list.

---

### Fix 5 — Implement Heading Context Detection 🟡

**File:** `chatbot/ingestion/chunker.py` — `_find_heading_context()`

Replace the stub with a working implementation:

```python
def _find_heading_context(text: str, position: int, headings: list) -> Optional[str]:
    """Return the last heading that appears before `position` in the text."""
    best = None
    for h in headings:
        heading_text = h.get("text", "")
        if not heading_text:
            continue
        idx = text.find(heading_text)
        if 0 <= idx < position:
            best = heading_text  # last heading before the chunk's start
    return best
```

---

### Fix 6 — Lower `min_retrieval_score` and Increase `top_k` 🟠

**File:** `config/settings.yaml`

The cross-encoder reranker already filters quality after retrieval. The vector search score should be a wide net:

```yaml
# Before:
vector_store:
  top_k_retrieval: 20
  min_retrieval_score: 0.60

# After:
vector_store:
  top_k_retrieval: 30       # Retrieve more candidates
  top_k_rerank: 5           # Keep 5 after reranking (unchanged)
  min_retrieval_score: 0.40 # Wider net — reranker does the filtering
```

**This is a 5-minute change with immediate effect. Apply first.**

---

### Fix 7 — Intent Classifier Few-Shot Examples 🟡

**File:** `chatbot/rag/intent_classifier.py`

Add few-shot examples to the prompt so person-specific queries reliably route to `leadership_query`:

```python
FEW_SHOT_EXAMPLES = """
Examples:
- "who is Ravnish Bhalla" → leadership_query
- "what does Giri Kalluri do" → leadership_query
- "tell me about the Managing Partner" → leadership_query
- "who leads Technossus" → leadership_query
- "how does the leadership team drive execution excellence" → leadership_query
- "what services do you offer" → services_query
- "do you work in healthcare" → industries_query
- "show me case studies" → case_studies
"""

# Inject into the classify_intent() prompt before the user message:
prompt = f"""{FEW_SHOT_EXAMPLES}
{history_section}
Classify the following user message into exactly one of these intents:
{', '.join(INTENT_LABELS)}

Return ONLY a JSON object: {{"intent": "<label>", "confidence": <0.0-1.0>}}

User message: "{query}"
"""
```

---

### Fix 8 — Re-run Full Ingestion Pipeline 🔴

After Fixes 1–2 are applied, reprocess and re-ingest:

```bash
# Option A: Re-crawl (recommended — gets fresh nav-stripped content)
python -m crawler.main

# Option B: Reprocess existing pages.jsonl through the fixed extractor + context merger
# (no re-crawl needed if Approach A nav stripping was added to corpus_cleaner.py)
python -c "
from crawler.processors.corpus_cleaner import strip_corpus_boilerplate
n = strip_corpus_boilerplate('data/crawled')
print(f'Cleaned {n} pages')
"
python -c "
from crawler.graph.context_merger import ContextMerger
m = ContextMerger('data/crawled')
n = m.build_enriched_documents()
print(f'Wrote {n} enriched docs')
"

# Re-ingest (full wipe + rebuild)
python -m chatbot.ingestion.pipeline --mode full
```

---

## Section 4 — Priority & Effort

| # | Fix | File(s) | Effort | Expected Outcome |
|---|---|---|---|---|
| 6 | Lower `min_retrieval_score` to 0.40 | `settings.yaml` | 5 min | Immediate retrieval improvement — no re-ingest needed |
| 1 | Fix ContextMerger (write all 82 pages) | `context_merger.py` | 1–2 hrs | 82 independent docs in index |
| 2 | Strip nav boilerplate | `content_extractor.py` + `corpus_cleaner.py` | 2–3 hrs | Clean chunks, no nav noise |
| 8 | Re-crawl + re-ingest | `scripts/` | 15 min | Full pipeline refresh |
| 3 | Entity-aware chunking (person pages) | `chunker.py` | 2–3 hrs | Person queries answered correctly |
| 4 | Page-title prefix on chunks | `chunker.py`, `models/ingestion.py` | 30 min | Better context in embeddings |
| 5 | Implement heading context detection | `chunker.py` | 30 min | Richer chunk metadata |
| 7 | Intent prompt few-shot examples | `intent_classifier.py` | 30 min | Fewer misclassifications |

**Total estimated effort: ~7–10 hours**

---

## Section 5 — Verification Checklist

### 5.1 Enrichment
- [ ] `wc -l data/crawled/pages_enriched.jsonl` → returns **82**
- [ ] `/leadership`, `/our-mission`, `/ai-led-business-transformation` each appear as top-level entries

### 5.2 Content Cleanliness
- [ ] For 5 random pages: `full_text` does not contain `• About Our Mission Leadership Careers`
- [ ] Leadership page `full_text` contains `Managing Partner` adjacent to `Ravnish Bhalla`

### 5.3 Chunk Index
```sql
-- After ingestion:
SELECT COUNT(*) FROM chunks;
-- Expected: 800–1,500

SELECT document FROM chunks WHERE url = 'https://www.technossus.com/leadership' LIMIT 5;
-- Each chunk should contain leadership content only, no nav boilerplate

SELECT document FROM chunks WHERE relationship_type = 'entity' LIMIT 10;
-- Should show "Giri Kalluri\nManaging Partner, Technossus USA" style chunks
```

### 5.4 Retrieval Smoke Test
```python
from chatbot.rag.retriever import retrieve

results = await retrieve("who is Giri Kalluri", collection, embedder, config)
assert any("Giri Kalluri" in r["document"] for r in results), "Leadership not retrieved"

results = await retrieve("Ravnish Bhalla Managing Partner", collection, embedder, config)
assert any("Ravnish Bhalla" in r["document"] for r in results)
```

### 5.5 End-to-End Chatbot Queries
| Query | Expected |
|---|---|
| "who is Giri Kalluri?" | Name + title in response |
| "What are the key responsibilities of Ravnish Bhalla as Managing Partner?" | Role description from `/leadership` |
| "How does the leadership team drive execution excellence?" | Answer from `/leadership` page, not fallback |
| "What services does Technossus offer?" | Services list, no "not enough information" |
| "Tell me about your healthcare work" | Industry-specific answer from `/healthcare` |

---

## Appendix — File Reference

| File | Role | Status |
|---|---|---|
| `crawler/extractors/content_extractor.py` | HTML → text; strips boilerplate | 🔴 BUG: nav `<ul>/<li>` passes through |
| `crawler/graph/context_merger.py` | Builds `pages_enriched.jsonl` | 🔴 BUG: only writes root pages |
| `chatbot/ingestion/chunker.py` | Splits text into chunks | 🟠 BUG: entity chunking missing, heading context stubbed |
| `chatbot/ingestion/embedder.py` | Calls Ollama `nomic-embed-text` | ✅ Correct |
| `chatbot/ingestion/indexer.py` | Upserts to pgvector | ✅ Correct |
| `chatbot/db/pgvector_client.py` | pgvector wrapper | ✅ Correct |
| `chatbot/rag/retriever.py` | ANN search + context expansion | 🟠 Threshold too strict |
| `chatbot/rag/reranker.py` | Cross-encoder reranker | ✅ Correct |
| `chatbot/rag/intent_classifier.py` | Ollama intent classification | 🟡 Needs few-shot examples |
| `chatbot/rag/answer_generator.py` | Ollama answer generation | ✅ Correct |
| `config/settings.yaml` | All thresholds and model settings | 🟠 Change `min_retrieval_score` |
| `data/crawled/pages.jsonl` | 82 crawled pages | ✅ Complete |
| `data/crawled/pages_enriched.jsonl` | **1 entry** (homepage) — should be 82 | 🔴 See Fix 1 |
