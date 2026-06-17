# Techno-AI Chatbot — Complete Implementation Plan (v2)

> **Organization:** Technossus IT Services  
> **Bot Name:** Techno-AI  
> **Stack:** Python · FastAPI · React · Ollama · ChromaDB  
> **Prepared for:** Senior Engineering Review  
> **v2 Changes:** Full site graph traversal across all internal links; parent-child content relationship model for linked pages  
> **v3 Changes:** Session memory management — last 5 Q&A turns stored per session, injected into intent classification and answer generation for conversational continuity  

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Goals and Objectives](#2-goals-and-objectives)
3. [System Architecture](#3-system-architecture)
4. [Folder Structure](#4-folder-structure)
5. [Module-wise Responsibilities](#5-module-wise-responsibilities)
6. [Website Crawler Design](#6-website-crawler-design)
7. [Content Extraction Workflow](#7-content-extraction-workflow)
8. [Data Cleaning and Normalization](#8-data-cleaning-and-normalization)
9. [Structured Data Storage Design](#9-structured-data-storage-design)
10. [RAG Ingestion Pipeline](#10-rag-ingestion-pipeline)
11. [Vector Database Design](#11-vector-database-design)
12. [Embedding Strategy](#12-embedding-strategy)
13. [Chunking Strategy](#13-chunking-strategy)
14. [Retrieval Strategy](#14-retrieval-strategy)
15. [Intent Classification Flow](#15-intent-classification-flow)
16. [Query Routing Algorithm](#16-query-routing-algorithm)
17. [Answer Generation Flow](#17-answer-generation-flow)
18. [Next-Question Generation Flow](#18-next-question-generation-flow)
19. [**Session Memory Management**](#19-session-memory-management)
20. [Conversation Design Integration](#20-conversation-design-integration)
21. [Frontend Architecture (React)](#21-frontend-architecture-react)
22. [Backend Architecture (FastAPI)](#22-backend-architecture-fastapi)
23. [API Endpoint Design](#23-api-endpoint-design)
24. [Data Models and Schemas](#24-data-models-and-schemas)
25. [Configuration Management](#25-configuration-management)
26. [Logging and Monitoring Strategy](#26-logging-and-monitoring-strategy)
27. [Error Handling Strategy](#27-error-handling-strategy)
28. [Guardrails and Fallback Handling](#28-guardrails-and-fallback-handling)
29. [Performance Optimization](#29-performance-optimization)
30. [Scalability Plan](#30-scalability-plan)
31. [Low-Latency Design Considerations](#31-low-latency-design-considerations)
32. [Security Considerations](#32-security-considerations)
33. [Production Readiness Checklist](#33-production-readiness-checklist)
34. [Testing Strategy](#34-testing-strategy)
35. [Evaluation Strategy](#35-evaluation-strategy)
36. [Deployment Plan](#36-deployment-plan)
37. [Phase-by-Phase Implementation Roadmap](#37-phase-by-phase-implementation-roadmap)
38. [Algorithms and Pseudocode](#38-algorithms-and-pseudocode)
39. [Acceptance Criteria per Phase](#39-acceptance-criteria-per-phase)
40. [Final Expected Deliverables](#40-final-expected-deliverables)

---

## 1. Project Overview

Techno-AI is an intelligent conversational assistant for Technossus, an IT services organization. It crawls the organization's public website — following **every internal link on every page** across the full site graph — to build a comprehensive knowledge base. Extracted content is stored in a structured local format where **each linked child page is attached as contextual content to its parent page**. This parent-child document graph is ingested into a vector database, and user queries are answered using a RAG (Retrieval-Augmented Generation) pipeline powered entirely by locally-hosted Ollama models.

The system is composed of two independent, loosely-coupled modules:

- **`crawler/`** — Graph-traversal website crawler that follows all internal links on every crawled page, extracts content, builds parent-child document relationships, and stores the enriched graph in a structured local format.
- **`chatbot/`** — RAG-based chatbot that ingests the crawled parent-child document graph, performs semantic search with relationship-aware context, classifies intent, routes queries, generates answers, and suggests 3 relevant follow-up questions.

Both modules are orchestrated via a **FastAPI backend**, which a **React frontend** communicates with. All AI inference uses **Ollama** running locally. The conversation personality is defined by the **Techno-AI Conversation Design** specification and embedded as system-level instructions and guardrails.

---

## 2. Goals and Objectives

| # | Goal | Objective |
|---|------|-----------|
| G1 | Knowledge Grounding | All answers must derive exclusively from crawled website content |
| G2 | Intent Awareness | Every query must be classified before routing to an answer pipeline |
| G3 | Guided Conversations | After each answer, 3 contextually relevant next questions are suggested |
| G4 | Conversation Design Compliance | All responses must follow the Techno-AI persona, tone, and response playbook |
| G5 | Production Readiness | System must be containerizable, configurable, observable, and horizontally scalable |
| G6 | Low Latency | P95 response time under 2.5 seconds for typical queries |
| G7 | Graceful Degradation | Out-of-scope, confused, and emotional queries must be handled per conversation design |
| G8 | Zero Hardcoded Values | All environment-specific values must live in configuration files |
| **G9** | **Full Site Graph Traversal** | **Every internal link discovered on every page must be followed and extracted** |
| **G10** | **Parent-Child Content Model** | **Child page content must be stored attached to its parent page for richer context retrieval** |
| **G11** | **Session Memory Management** | **The last 5 Q&A turns of each session must be stored and injected into intent classification and answer generation for conversational continuity** |

---

## 3. System Architecture

### 3.1 High-Level Architecture

```mermaid
graph TD
    subgraph USER_LAYER["User Layer"]
        UI[React Frontend<br/>Techno-AI Chat Widget]
    end

    subgraph API_LAYER["API Layer (FastAPI)"]
        GW[API Gateway<br/>/api/v1/]
        WS[WebSocket Handler<br/>Streaming Responses]
    end

    subgraph CHATBOT_MODULE["Chatbot / RAG Module"]
        IC[Intent Classifier<br/>Ollama llama3]
        QR[Query Router]
        RET[Retriever<br/>ChromaDB Semantic Search]
        RR[Reranker<br/>Cross-encoder]
        AG[Answer Generator<br/>Ollama llama3]
        NQ[Next-Question Generator]
        GD[Guardrails Engine]
        CD[Conversation Design<br/>Response Formatter]
        MEM[Session Memory Manager<br/>Last 5 Q&A turns]
    end

    subgraph CRAWLER_MODULE["Crawler Module (Offline / Scheduled)"]
        SC[Scrapy/Playwright Crawler]
        EX[Content Extractor<br/>BeautifulSoup]
        CL[Cleaner / Normalizer]
        ST[JSON Store<br/>data/crawled/]
    end

    subgraph VECTOR_STORE["Vector Store"]
        VDB[(ChromaDB<br/>Persistent)]
        EMB[Embedding Model<br/>nomic-embed-text via Ollama]
    end

    subgraph INFRA["Infrastructure"]
        OLL[Ollama Server<br/>localhost:11434]
        CFG[Config Service<br/>settings.yaml / .env]
        LOG[Logging<br/>structlog + Loki]
        MON[Monitoring<br/>Prometheus + Grafana]
    end

    UI -->|HTTP / WS| GW
    GW --> IC
    GW --> WS
    IC --> QR
    QR --> RET
    QR --> GD
    RET --> RR
    RR --> AG
    AG --> NQ
    AG --> CD
    NQ --> CD
    GD --> CD
    CD --> GW

    SC --> EX --> CL --> ST
    ST -->|Ingest pipeline| EMB
    EMB --> VDB
    RET -->|Query| VDB

    IC & AG & NQ -->|Inference| OLL
    EMB -->|Embedding| OLL
    GW & IC & AG -->|Reads| CFG
    GW -->|Writes| LOG
    LOG --> MON

    GW -->|Load/Save session| MEM
    MEM -->|history[]| IC
    MEM -->|history[]| AG
    MEM -->|history[]| NQ
```

### 3.2 Data Flow Diagram

```mermaid
sequenceDiagram
    participant U as User
    participant FE as React Frontend
    participant API as FastAPI Backend
    participant MEM as Session Memory
    participant IC as Intent Classifier
    participant GD as Guardrails
    participant RET as Retriever
    participant AG as Answer Generator
    participant NQ as Next-Q Generator
    participant CD as Conversation Design

    U->>FE: Types query
    FE->>API: POST /api/v1/chat (session_id + query)
    API->>MEM: load_history(session_id)
    MEM-->>API: last_5_turns[]

    API->>IC: classify_intent(query, history=last_5_turns)
    IC-->>API: intent + confidence

    alt Out-of-scope / Low confidence
        API->>GD: apply_guardrail(intent, query)
        GD-->>API: fallback_response
        API->>CD: format_response(fallback)
    else In-scope query
        API->>RET: retrieve(query, top_k=5)
        RET-->>API: ranked_chunks[]
        API->>AG: generate(query, chunks, intent, history=last_5_turns)
        AG-->>API: answer_text
        API->>NQ: generate_next_questions(query, answer, history=last_5_turns)
        NQ-->>API: questions[3]
        API->>CD: format_response(answer, questions, links)
    end

    CD-->>API: formatted_response
    API->>MEM: save_turn(session_id, query, answer)
    MEM-->>API: ok (window trimmed to last 5)
    API-->>FE: ChatResponse JSON
    FE-->>U: Renders answer + chips
```

### 3.3 Crawler Pipeline Diagram — Graph Traversal with Parent-Child Linking

```mermaid
graph TD
    A[Config: base_url] --> B[Seed: Parse sitemap.xml<br/>+ homepage links]
    B --> QUEUE[URL Frontier Queue<br/>entries: url, parent_url, depth]

    QUEUE --> C{Visited?}
    C -- Yes --> QUEUE
    C -- No --> D[Fetch Page<br/>Playwright / requests]

    D --> E{HTTP Status}
    E -- 4xx / 5xx --> F[Failed Pages Log<br/>failed_pages.jsonl]
    E -- 200 --> G[Content Extractor<br/>BeautifulSoup]

    G --> H[Cleaner & Normalizer]
    H --> I{Duplicate?<br/>SHA-256 hash}
    I -- Yes --> J[Skip — log as duplicate]
    I -- No --> K[Build CrawledDocument<br/>with parent_url reference]

    K --> L{Has parent?}
    L -- Yes --> M[Attach as child_context<br/>to parent document in graph store]
    L -- No / Root --> N[Store as root document<br/>in pages.jsonl]

    M & N --> O[Extract all internal links<br/>from this page]
    O --> P{depth < max_depth?}
    P -- Yes --> Q[Enqueue each link<br/>with current_url as parent_url]
    P -- No --> R[Log depth limit reached]
    Q --> QUEUE
```

---

## 4. Folder Structure

```
technossus-chatbot/
├── crawler/                          # Module 1: Website Crawler
│   ├── __init__.py
│   ├── main.py                       # Entry point for crawl job
│   ├── config.py                     # Crawler config loader
│   ├── crawler/
│   │   ├── __init__.py
│   │   ├── base_crawler.py           # Abstract base
│   │   ├── playwright_crawler.py     # JS-rendered page support
│   │   └── requests_crawler.py      # Fast static crawler
│   ├── extractors/
│   │   ├── __init__.py
│   │   ├── content_extractor.py      # HTML → structured text
│   │   ├── metadata_extractor.py     # Title, description, OG tags
│   │   └── link_extractor.py        # Internal link parser (feeds graph)
│   ├── processors/
│   │   ├── __init__.py
│   │   ├── cleaner.py                # Text cleaning & normalization
│   │   ├── deduplicator.py           # Hash-based dedup
│   │   └── validator.py             # Schema validation
│   ├── graph/                        # ★ NEW — Parent-child graph management
│   │   ├── __init__.py
│   │   ├── graph_builder.py          # Builds in-memory site graph during crawl
│   │   ├── relationship_store.py     # Persists parent→children edges to JSON
│   │   └── context_merger.py        # Merges child content into parent document
│   ├── storage/
│   │   ├── __init__.py
│   │   ├── json_store.py             # JSONL writer for root documents
│   │   ├── graph_store.py            # ★ NEW — Writes parent-child graph JSONL
│   │   └── failed_store.py          # Error log writer
│   └── tests/
│       ├── test_crawler.py
│       ├── test_extractor.py
│       ├── test_cleaner.py
│       └── test_graph_builder.py     # ★ NEW
│
├── chatbot/                          # Module 2: RAG Chatbot
│   ├── __init__.py
│   ├── main.py                       # FastAPI app entry point
│   ├── config.py                     # Chatbot config loader
│   ├── api/
│   │   ├── __init__.py
│   │   ├── router.py                 # FastAPI router
│   │   ├── endpoints/
│   │   │   ├── chat.py               # POST /chat
│   │   │   ├── health.py             # GET /health
│   │   │   └── admin.py             # Admin: re-ingest, clear DB
│   │   ├── middleware/
│   │   │   ├── logging_middleware.py
│   │   │   ├── rate_limiter.py
│   │   │   └── cors.py
│   │   └── dependencies.py          # Shared DI (get_db, get_llm)
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── pipeline.py               # Orchestrates ingest steps
│   │   ├── chunker.py                # Hierarchical + parent-child aware chunking
│   │   ├── embedder.py               # Ollama embedding wrapper
│   │   └── indexer.py               # ChromaDB indexing with relationship metadata
│   ├── rag/
│   │   ├── __init__.py
│   │   ├── retriever.py              # Semantic search + child context expansion
│   │   ├── reranker.py               # Cross-encoder reranking
│   │   ├── intent_classifier.py      # Ollama intent classification (memory-aware)
│   │   ├── query_router.py           # Route based on intent
│   │   ├── answer_generator.py       # Ollama answer generation (memory-aware)
│   │   └── next_question_gen.py      # Follow-up question generator (memory-aware)
│   ├── memory/                       # ★ NEW — Session memory management
│   │   ├── __init__.py
│   │   ├── session_store.py          # Storage backend (Redis or in-memory)
│   │   ├── memory_manager.py         # Load, save, trim to last 5 turns
│   │   └── history_formatter.py      # Formats history for LLM prompt injection
│   ├── conversation/
│   │   ├── __init__.py
│   │   ├── persona.py
│   │   ├── response_playbook.py
│   │   ├── formatter.py
│   │   └── guardrails.py
│   ├── models/
│   │   ├── __init__.py
│   │   ├── chat.py
│   │   ├── ingestion.py              # Updated: ParentDocument, ChildDocument, Chunk
│   │   ├── intent.py
│   │   └── memory.py                 # ★ NEW — ConversationTurn, SessionMemory
│   ├── db/
│   │   ├── __init__.py
│   │   └── chroma_client.py
│   ├── utils/
│   │   ├── __init__.py
│   │   ├── logger.py
│   │   ├── metrics.py
│   │   ├── cache.py
│   │   └── helpers.py
│   └── tests/
│       ├── test_intent.py
│       ├── test_retriever.py
│       ├── test_answer_gen.py
│       ├── test_guardrails.py
│       └── test_memory_manager.py    # ★ NEW
│
├── frontend/                         # React Chat Widget
│   ├── public/
│   ├── src/
│   │   ├── components/
│   │   │   ├── ChatWidget/
│   │   │   │   ├── ChatWidget.jsx
│   │   │   │   ├── MessageBubble.jsx
│   │   │   │   ├── QuickReplyChips.jsx
│   │   │   │   ├── TypingIndicator.jsx
│   │   │   │   ├── NextQuestionSuggestions.jsx
│   │   │   │   └── LoadingState.jsx
│   │   │   └── ErrorBoundary.jsx
│   │   ├── hooks/
│   │   │   ├── useChat.js
│   │   │   └── useTypingEffect.js
│   │   ├── services/
│   │   │   └── chatApi.js
│   │   ├── store/
│   │   │   └── chatStore.js
│   │   ├── constants/
│   │   │   └── copyStrings.js
│   │   ├── App.jsx
│   │   └── main.jsx
│   ├── package.json
│   └── vite.config.js
│
├── data/                             # Runtime data (gitignored)
│   ├── crawled/
│   │   ├── pages.jsonl               # Root + standalone page documents
│   │   ├── page_graph.jsonl          # ★ NEW — Parent-child edge records
│   │   ├── failed_pages.jsonl        # Failed crawl attempts
│   │   └── crawl_metadata.json       # Run stats
│   └── vectorstore/                  # ChromaDB persistent store
│
├── config/
│   ├── settings.yaml
│   ├── intent_labels.yaml
│   └── conversation_design.yaml
│
├── scripts/
│   ├── run_crawler.sh
│   ├── run_ingest.sh
│   └── run_server.sh
│
├── docker/
│   ├── Dockerfile.crawler
│   ├── Dockerfile.chatbot
│   └── Dockerfile.frontend
│
├── docker-compose.yml
├── docker-compose.prod.yml
├── .env.example
├── pyproject.toml
├── requirements.txt
└── README.md
```

---

## 5. Module-wise Responsibilities

| Module | Sub-component | Responsibility |
|--------|---------------|----------------|
| **Crawler** | `base_crawler` | Async HTTP request loop, politeness delay, retry logic |
| | `playwright_crawler` | Handles JS-rendered content (SPAs) |
| | `content_extractor` | Parses HTML into text, headings, tables, lists |
| | `metadata_extractor` | Title, meta description, OG tags, canonical URL |
| | `link_extractor` | Extracts **all** internal links from every crawled page to feed graph traversal |
| | `cleaner` | Strip boilerplate, normalize whitespace, remove nav/footer |
| | `deduplicator` | SHA-256 content hashing to skip near-duplicate pages |
| | **`graph_builder`** | **Tracks the directed site graph: records parent_url → child_url edges for every discovered link** |
| | **`relationship_store`** | **Persists parent-child edge records to `page_graph.jsonl`** |
| | **`context_merger`** | **Merges each child page's extracted content into its parent document's `child_context[]` array** |
| | `json_store` | Writes fully assembled parent documents (with attached child contexts) to `pages.jsonl` |
| **Chatbot** | `intent_classifier` | Classifies query into 14 intent categories using Ollama; **receives last 5 turns to resolve follow-up and pronoun-referencing queries** |
| | `query_router` | Routes to RAG, playbook template, or guardrail handler |
| | `retriever` | Semantic search against ChromaDB; **expands hits to include sibling child-context chunks from same parent** |
| | `reranker` | Re-scores top-k retrieved chunks with cross-encoder |
| | `answer_generator` | Calls Ollama with context + system prompt; **injects last 5 turns as conversational history** |
| | `next_question_gen` | Generates 3 follow-up questions; **uses session history to avoid repeating already-asked questions** |
| | `guardrails` | Detects out-of-scope, emotional, junk, and hallucination risks |
| | `formatter` | Assembles final JSON response with links, chips, metadata |
| | `response_playbook` | Maps intent triggers to predefined Techno-AI response templates |
| | **`session_store`** | **Persists session turn data in Redis (prod) or in-memory dict (dev). Keyed by session_id** |
| | **`memory_manager`** | **Loads history for a session, appends new turn, trims sliding window to last 5 turns, handles TTL expiry** |
| | **`history_formatter`** | **Converts stored turns into compact prompt-injectable format: `User: ... / Assistant: ...` blocks** |
| **API** | `chat.py` | Main chat endpoint; orchestrates the RAG pipeline |
| | `admin.py` | Trigger re-ingest, flush DB, reload config |
| | `middleware` | CORS, rate limiting, request logging |
| **Frontend** | `ChatWidget` | Floating chat bubble, message feed, input bar |
| | `QuickReplyChips` | Context-aware suggested actions |
| | `NextQuestionSuggestions` | Renders 3 follow-up questions as tappable chips |
| | `TypingIndicator` | Cycling typing messages per conversation design |

---

## 6. Website Crawler Design

### 6.1 Crawl Strategy: Full Site Graph Traversal

The crawler uses an **async breadth-first graph traversal** with full internal link following. Every link found on every crawled page is queued for fetching. The crawl terminates only when the frontier is empty (all discoverable internal pages have been visited) or configured limits are reached.

Crucially, every URL is enqueued **with its parent URL** so that the parent-child relationship is recorded and persisted throughout the entire crawl.

| Property | Value |
|----------|-------|
| Traversal strategy | Async breadth-first, full internal graph |
| Concurrency | Configurable (default: 5 async workers) |
| Depth limit | Configurable (default: 10 levels) — set higher than v1 since full graph traversal may go deep |
| Politeness delay | 1–2 seconds between requests to same domain |
| JS rendering | Playwright for dynamic pages, requests for static |
| Scope | **All internal links only** (same domain, strict) |
| Retry policy | 3 retries with exponential backoff |
| Timeout | 15 seconds per page |
| Parent tracking | Every queued URL carries `parent_url` in the frontier entry |

### 6.2 URL Frontier Entry Structure

```python
@dataclass
class FrontierEntry:
    url: str
    parent_url: Optional[str]   # None only for seed URLs (root)
    depth: int
    priority: int               # Lower = higher priority
```

Priority formula:
```
priority = depth + (0 if url_in_sitemap else 1)
```

### 6.3 Site Graph Tracking

During crawl, an in-memory directed graph tracks all discovered edges:

```
graph[parent_url] = [child_url_1, child_url_2, ...]
```

This graph is flushed to `data/crawled/page_graph.jsonl` at crawl completion and is used by the `context_merger` to build the parent-child document structure.

### 6.4 Pages to Target

| Page Path Pattern | Content Value | Crawl Behavior |
|-------------------|---------------|----------------|
| `/` | Company overview | Seed — root node |
| `/services` | Services listing | Root → spawns all `/services/*` children |
| `/services/*` | Individual service pages | Children of `/services` |
| `/services/artificial-intelligence` | AI capabilities | Child of `/services` |
| `/industries` | Industry listing | Root → spawns all `/industries/*` children |
| `/industries/*` | Individual industry pages | Children of `/industries` |
| `/case-studies` | Case study listing | Root → spawns all `/case-studies/*` children |
| `/case-studies/*` | Individual case study pages | Children of `/case-studies` |
| `/about-us` | Company info, leadership | Standalone page |
| `/careers` | Job listing overview | Root → spawns job pages |
| `/careers/*` | Individual job listings | Children of `/careers` |
| `/contact` | Contact details | Standalone page |
| `/blog` | Blog index | Root → spawns blog posts |
| `/blog/*` | Individual blog posts | Children of `/blog` |

### 6.5 Pages to Skip

- `/admin/*`, `/login/*`, `/wp-admin/*`
- Binary files: `.pdf`, `.png`, `.jpg`, `.zip`, `.mp4`
- External domains
- Pages returning non-200 after retries
- URLs already in `visited` set (cycle prevention)

---

## 7. Content Extraction Workflow

### 7.1 Per-Page Extraction

```mermaid
graph TD
    RAW[Raw HTML] --> PARSE[Parse DOM<br/>BeautifulSoup]
    PARSE --> META[Extract Metadata<br/>title, url, description, og:*]
    PARSE --> BODY[Extract Body]
    BODY --> STRIP[Strip: nav, header, footer,<br/>scripts, styles, ads, cookie banners]
    STRIP --> STRUCT[Extract Structure:<br/>H1-H6, paragraphs, lists, tables]
    STRUCT --> LINKS[Extract ALL Internal Links]
    STRUCT --> TEXT[Concatenate Clean Text]
    TEXT --> NORM[Normalize Whitespace<br/>Decode HTML entities]
    META & NORM --> DOC[CrawledDocument Object<br/>with parent_url field]
    LINKS --> GRAPH[Feed to Graph Builder<br/>parent_url → child_url edges]
```

### 7.2 Parent-Child Assembly (Post-Crawl)

After all pages are crawled individually, the `context_merger` assembles the final parent-child document structure:

```mermaid
graph TD
    PG[page_graph.jsonl<br/>parent→children edges] --> CM[context_merger]
    PAGES[pages.jsonl<br/>individual page documents] --> CM

    CM --> STEP1[For each parent URL:<br/>Load parent document]
    STEP1 --> STEP2[For each child URL in graph:<br/>Load child document]
    STEP2 --> STEP3[Append child doc as<br/>child_context entry in parent]
    STEP3 --> STEP4[Write enriched parent<br/>to pages_enriched.jsonl]
    STEP4 --> STEP5[Multi-level nesting:<br/>grandchildren attached to children]
```

### 7.3 Extraction Rules

| Element | Action |
|---------|--------|
| `<title>` | → `metadata.title` |
| `<meta name="description">` | → `metadata.description` |
| `<h1>` – `<h6>` | → `content.headings[]` with level |
| `<p>` | → `content.paragraphs[]` |
| `<ul>`, `<ol>` | → `content.lists[]` as flat text |
| `<table>` | → `content.tables[]` as markdown-like text |
| `<a href="...">` internal | → `links.internal[]` + fed to graph builder |
| `<nav>`, `<footer>`, `<header>` | → Removed entirely |
| `<script>`, `<style>` | → Removed entirely |

---

## 8. Data Cleaning and Normalization

### 8.1 Cleaning Steps (in order)

1. **HTML entity decoding** — `&amp;` → `&`, `&nbsp;` → space
2. **Boilerplate removal** — Remove repeated nav/footer text via fingerprint matching
3. **Whitespace normalization** — Collapse multiple spaces/newlines, strip leading/trailing
4. **Unicode normalization** — NFC normalization, replace smart quotes with ASCII
5. **URL normalization** — Canonicalize all links (strip fragments, lowercase scheme)
6. **Content length filter** — Skip pages with < 100 chars of meaningful text
7. **Language detection** — Accept only `en` pages (configurable)

### 8.2 Deduplication

Each cleaned document gets a `content_hash = SHA-256(clean_text[:2000])`. Before writing to storage, the hash is checked against a persistent set. Duplicates are logged and skipped.

---

## 9. Structured Data Storage Design

### 9.1 Storage Files Overview

| File | Content | Written by |
|------|---------|------------|
| `data/crawled/pages.jsonl` | Individual page docs (pre-merge) | `json_store` during crawl |
| `data/crawled/page_graph.jsonl` | Parent→child edge records | `relationship_store` during crawl |
| `data/crawled/pages_enriched.jsonl` | ★ Parent docs with child_context attached | `context_merger` post-crawl |
| `data/crawled/failed_pages.jsonl` | Failed crawl attempts | `failed_store` during crawl |
| `data/crawled/crawl_metadata.json` | Run statistics | Written at crawl end |

> **The ingestion pipeline reads `pages_enriched.jsonl`**, not `pages.jsonl`. The enriched file is the authoritative knowledge source.

### 9.2 Individual Page Document Schema (`pages.jsonl`)

```json
{
  "id": "uuid-v4",
  "url": "https://technossus.com/services/artificial-intelligence",
  "parent_url": "https://technossus.com/services",
  "crawled_at": "2025-01-01T10:00:00Z",
  "content_hash": "sha256-...",
  "metadata": {
    "title": "AI Services | Technossus",
    "description": "We deliver enterprise AI solutions...",
    "og_image": "https://...",
    "canonical_url": "https://technossus.com/services/artificial-intelligence",
    "page_type": "service",
    "depth": 2
  },
  "content": {
    "full_text": "...",
    "headings": [
      {"level": 1, "text": "Artificial Intelligence"},
      {"level": 2, "text": "What We Offer"}
    ],
    "paragraphs": ["...", "..."],
    "lists": ["...", "..."],
    "tables": ["..."]
  },
  "links": {
    "internal": ["https://technossus.com/contact", "..."]
  },
  "crawl_status": "success"
}
```

### 9.3 Page Graph Edge Record (`page_graph.jsonl`)

One record per discovered link edge:

```json
{
  "parent_url": "https://technossus.com/services",
  "child_url": "https://technossus.com/services/artificial-intelligence",
  "link_text": "Artificial Intelligence",
  "depth": 2,
  "discovered_at": "2025-01-01T10:00:05Z"
}
```

### 9.4 ★ Enriched Parent Document Schema (`pages_enriched.jsonl`)

This is the core new artifact. Every parent document now carries its child pages as nested `child_context` entries:

```json
{
  "id": "uuid-parent",
  "url": "https://technossus.com/services",
  "parent_url": "https://technossus.com/",
  "crawled_at": "2025-01-01T10:00:00Z",
  "content_hash": "sha256-parent...",
  "metadata": {
    "title": "Services | Technossus",
    "page_type": "services_index",
    "depth": 1
  },
  "content": {
    "full_text": "Technossus offers a wide range of IT services...",
    "headings": [...],
    "paragraphs": [...],
    "lists": [...],
    "tables": [...]
  },
  "links": {
    "internal": [
      "https://technossus.com/services/artificial-intelligence",
      "https://technossus.com/services/cloud",
      "..."
    ]
  },
  "child_context": [
    {
      "id": "uuid-child-1",
      "url": "https://technossus.com/services/artificial-intelligence",
      "link_text": "Artificial Intelligence",
      "metadata": {
        "title": "AI Services | Technossus",
        "page_type": "service",
        "depth": 2
      },
      "content": {
        "full_text": "Our AI capabilities span machine learning, NLP, computer vision...",
        "headings": [...],
        "paragraphs": [...]
      },
      "child_context": [
        {
          "id": "uuid-grandchild-1",
          "url": "https://technossus.com/services/artificial-intelligence/nlp",
          "link_text": "NLP Solutions",
          "metadata": { "page_type": "service_detail", "depth": 3 },
          "content": { "full_text": "..." },
          "child_context": []
        }
      ]
    },
    {
      "id": "uuid-child-2",
      "url": "https://technossus.com/services/cloud",
      "link_text": "Cloud Services",
      "metadata": { "page_type": "service", "depth": 2 },
      "content": { "full_text": "..." },
      "child_context": [...]
    }
  ],
  "crawl_status": "success"
}
```

### 9.5 `failed_pages.jsonl` Schema

```json
{
  "url": "https://technossus.com/some-page",
  "parent_url": "https://technossus.com/services",
  "attempted_at": "2025-01-01T10:05:00Z",
  "error_code": 404,
  "error_message": "Not Found",
  "retry_count": 3
}
```

### 9.6 `crawl_metadata.json`

```json
{
  "run_id": "uuid-v4",
  "started_at": "...",
  "finished_at": "...",
  "base_url": "https://technossus.com",
  "total_urls_found": 280,
  "total_pages_crawled": 271,
  "total_pages_failed": 5,
  "total_pages_skipped_duplicate": 4,
  "total_graph_edges": 390,
  "max_depth_reached": 6,
  "total_chars_extracted": 1200000,
  "enrichment_run": true
}
```

---

## 10. RAG Ingestion Pipeline

### 10.1 Pipeline Overview

```mermaid
graph TD
    A[pages_enriched.jsonl] --> B[Load Enriched Documents<br/>Stream JSONL]
    B --> C{Already indexed?<br/>Check content_hash}
    C -- Yes --> D[Skip]
    C -- No --> E[Flatten Parent-Child Tree<br/>into indexable units]

    E --> F1[Parent-level chunks<br/>own content only]
    E --> F2[Child-level chunks<br/>each child's own content<br/>+ parent title as prefix]
    E --> F3[Parent+Child summary chunks<br/>parent summary + child summaries merged]

    F1 & F2 & F3 --> G[Enrich Chunk Metadata<br/>url, title, page_type,<br/>parent_url, relationship_type,<br/>depth, chunk_index]

    G --> H[Embedder<br/>nomic-embed-text via Ollama]
    H --> I[ChromaDB Upsert<br/>collection: technossus_kb]
    I --> J[Update Index Manifest<br/>data/ingest_manifest.json]
```

### 10.2 Three Chunk Types from Parent-Child Documents

| Chunk Type | Content | `relationship_type` metadata | Purpose |
|------------|---------|-------------------------------|---------|
| **Parent-own** | Only the parent page's own text | `parent` | Answers broad topic questions (e.g., "what services does Technossus offer?") |
| **Child-own** | Each child page's own text, prefixed with parent title | `child` | Answers specific questions about individual pages (e.g., "what is Technossus's NLP offering?") |
| **Parent-summary** | Parent text + one-line summary of each child | `parent_with_children` | Answers overview questions that need awareness of all sub-pages under a topic |

### 10.3 Ingestion Modes

| Mode | Trigger | Behavior |
|------|---------|----------|
| **Full** | First run / manual | Clear collection, re-index everything from `pages_enriched.jsonl` |
| **Incremental** | After re-crawl + re-enrichment | Only index documents with new `content_hash` |
| **Admin API** | `POST /admin/ingest` | Trigger full ingest with optional flush |

---

## 11. Vector Database Design

### Technology: ChromaDB (persistent, local)

| Parameter | Value |
|-----------|-------|
| Collection name | `technossus_kb` |
| Distance metric | Cosine similarity |
| Embedding dimension | 768 (nomic-embed-text) |
| Persistence path | `data/vectorstore/` |
| Client mode | Persistent (file-based for dev, HTTP server for prod) |

### Document Schema in ChromaDB

| Field | Type | Description |
|-------|------|-------------|
| `id` | string | `{doc_id}_{chunk_type}_{chunk_index}` |
| `embedding` | float[] | 768-dim vector |
| `document` | string | Raw chunk text |
| `metadata.url` | string | Source page URL |
| `metadata.title` | string | Page title |
| `metadata.page_type` | string | service, career, about, etc. |
| `metadata.chunk_index` | int | Position within source doc |
| `metadata.heading_context` | string | Nearest H2/H3 above chunk |
| `metadata.content_hash` | string | Source doc hash |
| **`metadata.parent_url`** | **string** | **URL of parent page (null for root pages)** |
| **`metadata.relationship_type`** | **string** | **`parent` / `child` / `parent_with_children`** |
| **`metadata.depth`** | **int** | **Page depth in site graph (0 = root)** |
| **`metadata.child_count`** | **int** | **Number of direct child pages (for parent chunks)** |

### Collection Partitioning Strategy

To keep retrieval fast across a large site graph, chunks are tagged with `relationship_type` metadata. Queries can optionally pre-filter:

- Broad intent queries (e.g., "what does Technossus do?") → prefer `parent_with_children` chunks
- Specific page queries (e.g., "what is your NLP service?") → prefer `child` chunks
- The reranker resolves final relevance across all types

---

## 12. Embedding Strategy

| Property | Choice | Rationale |
|----------|--------|-----------|
| Model | `nomic-embed-text` via Ollama | Local, free, strong semantic quality |
| Dimension | 768 | Balance of quality and storage |
| Batch size | 32 chunks per call | Memory-efficient |
| Normalization | L2-normalized before insert | Required for cosine similarity |
| Query embedding | Same model, no cache | Ensures consistency |

**Query-Document Alignment:** Both query and document embeddings use identical model and preprocessing to prevent semantic drift.

---

## 13. Chunking Strategy

### Strategy: Hierarchical Semantic Chunking with Parent-Child Awareness

The chunker processes **enriched parent documents** and produces three distinct chunk streams per document tree node:

```
For each parent document P with children C1, C2, ... Cn:

  Stream 1 — Parent-own chunks:
    chunk(P.content) → standard hierarchical chunks
    metadata: relationship_type = "parent"

  Stream 2 — Child-own chunks (per child Ci):
    prefix = "{P.title} > {Ci.link_text}: "
    chunk(prefix + Ci.content) → standard hierarchical chunks
    metadata: relationship_type = "child", parent_url = P.url

  Stream 3 — Parent-summary chunk (one per parent):
    text = P.content.summary + "\n" + join([Ci.title + ": " + Ci.content.first_paragraph for Ci])
    metadata: relationship_type = "parent_with_children"

  Recurse into Ci as a new parent if Ci has its own children.
```

### Chunk Parameters

| Parameter | Value |
|-----------|-------|
| Max chunk tokens | 400 |
| Overlap tokens | 60 |
| Min chunk tokens | 80 (discard if shorter) |
| Heading prepend | Yes — `{H1} > {H2}: ` for own chunks |
| Parent prefix prepend | Yes — `{parent_title} > {link_text}: ` for child chunks |
| Metadata injection | url, title, parent_url, relationship_type, depth, heading_context per chunk |

### Why Parent-Child Chunking Matters

| Query Type | Without parent-child | With parent-child |
|------------|---------------------|-------------------|
| "What AI services does Technossus offer?" | Returns generic `/services` text | Returns `/services` parent chunk that also summarizes all child AI sub-pages |
| "Tell me about Technossus NLP capabilities" | May miss `/services/ai/nlp` deep page | Child chunk prefixed with parent context retrieves precisely |
| "What industries does Technossus work in?" | Returns industry listing text | Returns parent-with-children chunk containing all individual industry descriptions |

---

## 14. Retrieval Strategy

### Pipeline

```
Query → Embed → ANN Search (top-20, all relationship types) →
  Metadata Filter → Child Context Expansion → Rerank (top-5) → Context Assembly
```

### ANN Search

- ChromaDB cosine similarity search, `top_k = 20`
- No pre-filter by `relationship_type` at this stage — all three types compete equally
- Optional metadata pre-filter by `page_type` based on detected intent (e.g., `careers_query` → prefer `page_type = "career"`)

### ★ Child Context Expansion

After the initial top-20 retrieval, apply child context expansion:

```
For each retrieved chunk C:
  If C.relationship_type == "parent":
    → Also fetch the top-2 child chunks where child.parent_url == C.url
    → Add to candidate pool (may push pool beyond 20)

  If C.relationship_type == "child":
    → Also fetch the parent-own chunk for C.parent_url
    → Add parent chunk to candidate pool for grounding context
```

This ensures that when a parent chunk is relevant, the retriever also surfaces specific child details — and when a deep child chunk is relevant, the parent provides topic-level grounding for the LLM.

### Reranking (Cross-Encoder)

Use `cross-encoder/ms-marco-MiniLM-L-6-v2`. Re-score the expanded candidate pool (up to ~30 candidates) against the query. Return top 5 by rerank score.

| Stage | Model | Top-K |
|-------|-------|-------|
| Embedding retrieval | nomic-embed-text | 20 |
| Child context expansion | — | Up to 30 candidates |
| Reranking | ms-marco-MiniLM-L-6-v2 | 5 |
| Context passed to LLM | — | 5 chunks (≤ 2000 tokens) |

### Context Assembly

Chunks are assembled in rerank order. Each chunk is prefixed with its relationship label and source:

```
[Parent: Services | technossus.com/services]
Technossus provides a broad range of IT services...

[Child: AI Services | technossus.com/services/artificial-intelligence]
Our AI capabilities span machine learning, NLP, computer vision...
```

The LLM receives a richer, multi-level context that mirrors the actual site structure.

---

## 15. Intent Classification Flow

### 15.1 Intent Taxonomy

| Intent ID | Label | Examples |
|-----------|-------|---------|
| `greeting` | Greeting | Hi, Hello, Good morning |
| `general_help` | General Help | What can you do?, Help |
| `services_query` | Services & Solutions | What services do you offer? |
| `ai_capabilities` | AI Capabilities | Tell me about your AI work |
| `industries_query` | Industries | Which sectors do you work in? |
| `case_studies` | Case Studies | Show me examples, success stories |
| `leadership_query` | Leadership | Who leads the company? |
| `careers_query` | Careers | Are you hiring?, Open roles |
| `contact_request` | Contact & Escalation | How do I reach you?, Talk to a human |
| `consultation_request` | Business Consultation | I want a demo, project discussion |
| `out_of_scope` | Out of Scope | Sports, jokes, personal questions |
| `emotional_distress` | Emotional / Distress | I'm sick, I'm frustrated |
| `confused_input` | Confused / Garbled | Random chars, incomplete input |
| `farewell` | Goodbye | Bye, Thanks, See you |

### 15.2 Classification Prompt (Ollama)

```
System: You are an intent classifier for Techno-AI, a chatbot for Technossus IT company.
Classify the user message into exactly one of these intents:
[greeting, general_help, services_query, ai_capabilities, industries_query,
 case_studies, leadership_query, careers_query, contact_request,
 consultation_request, out_of_scope, emotional_distress, confused_input, farewell]

Return ONLY a JSON object: {"intent": "<label>", "confidence": <0.0-1.0>}

User message: "{query}"
```

### 15.3 Confidence Thresholds

| Confidence | Action |
|------------|--------|
| ≥ 0.75 | Use classified intent |
| 0.50 – 0.74 | Use intent but flag for review; add fallback chip |
| < 0.50 | Override to `confused_input`, trigger clarification response |

---

## 16. Query Routing Algorithm

```mermaid
graph TD
    Q[User Query] --> IC[Intent Classifier]
    IC --> C{Intent}

    C -->|greeting| PLAY1[Playbook: Greeting Template]
    C -->|general_help| PLAY2[Playbook: General Help Template]
    C -->|farewell| PLAY3[Playbook: Farewell Template]
    C -->|out_of_scope| GD1[Guardrail: Out-of-Scope Response]
    C -->|emotional_distress| GD2[Guardrail: Empathy Response]
    C -->|confused_input| GD3[Guardrail: Clarification Request]
    C -->|contact_request| PLAY4[Playbook: Contact Template]
    C -->|consultation_request| PLAY5[Playbook: Consultation Template]

    C -->|services_query<br/>ai_capabilities<br/>industries_query<br/>case_studies<br/>leadership_query<br/>careers_query| RAG[RAG Pipeline]

    RAG --> RET[Retriever]
    RET --> ANS[Answer Generator]
    ANS --> NQ[Next Question Generator]

    PLAY1 & PLAY2 & PLAY3 & PLAY4 & PLAY5 --> FMT[Response Formatter]
    GD1 & GD2 & GD3 --> FMT
    NQ --> FMT
    FMT --> RESP[Final ChatResponse]
```

**Key rule:** Intents with direct playbook templates bypass the RAG pipeline entirely for speed and reliability. Only substantive content queries go through retrieval.

---

## 17. Answer Generation Flow

### System Prompt Template

```
You are Techno-AI, the official AI assistant for Technossus, an IT services company.

PERSONA: Smart, calm, approachable, professional, trustworthy.
TONE: Warm but professional. Conversational and concise.

RULES:
1. Answer ONLY using the provided context. Do not use outside knowledge.
2. If the context does not contain enough information, say so clearly and suggest contacting the team.
3. Never fabricate facts, client names, statistics, or services.
4. Keep answers concise — 3 to 5 sentences unless a list is clearly better.
5. Where relevant, suggest 1-2 internal page links from the context metadata.
6. Do not sound defensive, sales-heavy, or emotionally artificial.
7. Use the conversation history below to maintain continuity — resolve pronouns,
   avoid repeating information already given, and acknowledge follow-up questions naturally.

CONVERSATION HISTORY (last {n} turns):
{history_block}

RETRIEVED CONTEXT:
{assembled_context}

USER QUERY: {query}
DETECTED INTENT: {intent}

Provide a helpful, grounded answer that flows naturally from the conversation history.
```

> `{history_block}` is injected by `history_formatter.py` as:
> ```
> User: What services does Technossus offer?
> Assistant: Technossus offers a range of IT services including AI, cloud, and digital engineering...
> User: Tell me more about the AI side.
> Assistant: Their AI capabilities span machine learning, NLP, and intelligent automation...
> ```
> Only the last 5 turns are included. If the session has fewer than 5 turns, all available turns are used.

### Answer Generation Parameters

| Parameter | Value |
|-----------|-------|
| Model | `llama3` (via Ollama) |
| Temperature | 0.3 (factual, low creativity) |
| Max tokens | 400 |
| Stop sequences | `["User:", "Human:"]` |
| Streaming | Yes (WebSocket/SSE) |

---

## 18. Next-Question Generation Flow

After answer generation, a second, lighter Ollama call generates 3 follow-up questions.

### Next-Question Prompt

```
Based on this exchange and conversation history, generate exactly 3 short, relevant
follow-up questions a user might ask next. Return ONLY a JSON array of 3 strings.
Questions must be specific to Technossus and grounded in the conversation.
Do NOT suggest questions that have already been asked in the history below.

CONVERSATION HISTORY (last {n} turns):
{history_block}

User just asked: "{query}"
Bot just answered: "{answer_summary}"
Detected intent: "{intent}"

Example output: ["What industries does Technossus serve?", "Can I see case studies?", "How do I get in touch?"]
```

### Parameters

| Parameter | Value |
|-----------|-------|
| Model | `llama3` (via Ollama) |
| Temperature | 0.5 (slightly more creative) |
| Max tokens | 150 |

### Fallback (if LLM fails)

If next-question generation fails, return pre-defined context-based fallbacks from `conversation_design.yaml` mapped by intent (e.g., after a services query → `["Tell me more", "View Case Studies", "Talk to Someone"]`).

---

## 19. Session Memory Management

Session memory gives Techno-AI conversational continuity within a single user session. It stores the last 5 question-answer turns and injects them as context into intent classification, answer generation, and next-question generation.

### 19.1 Why Last 5 Turns

| Consideration | Decision |
|---------------|----------|
| Context relevance | Turns beyond 5 are usually stale for website Q&A conversations |
| Token budget | 5 turns at ~150 tokens/turn = ~750 tokens — safe within Ollama context window |
| Privacy | Shorter window limits exposure of user conversation data |
| Performance | Fixed-size window means constant-time retrieval and injection |

### 19.2 Memory Architecture

```mermaid
graph TD
    REQ[Incoming ChatRequest<br/>session_id + query] --> MM[Memory Manager]
    MM --> SS{Session Store}

    SS -->|Redis TTL key| REDIS[(Redis<br/>prod)]
    SS -->|In-memory dict| IMEM[(Dict store<br/>dev/test)]

    MM --> LOAD[Load history[]<br/>for session_id]
    LOAD --> HF[History Formatter<br/>→ prompt-ready string]

    HF --> IC[Intent Classifier<br/>+ history context]
    HF --> AG[Answer Generator<br/>+ history context]
    HF --> NQ[Next-Q Generator<br/>+ history context]

    AG --> SAVE[Save new turn<br/>query + answer]
    SAVE --> TRIM[Trim to last 5 turns<br/>pop oldest if len > 5]
    TRIM --> SS
```

### 19.3 Session Store Design

Two backends, selected by configuration:

| Backend | When Used | TTL | Key Format |
|---------|-----------|-----|------------|
| **Redis** | Production | 30 minutes (configurable) | `session:{session_id}:history` |
| **In-memory dict** | Development / testing | Process lifetime | `{session_id}` |

Both implement the same `SessionStore` interface:

```python
class SessionStore(Protocol):
    async def get(self, session_id: str) -> List[ConversationTurn]: ...
    async def set(self, session_id: str, turns: List[ConversationTurn]) -> None: ...
    async def delete(self, session_id: str) -> None: ...
```

### 19.4 Memory Manager Logic

```
load_history(session_id):
    turns = store.get(session_id) or []
    return turns[-5:]          # Always cap at 5 even if store has more

save_turn(session_id, query, answer, intent):
    turns = store.get(session_id) or []
    turns.append(ConversationTurn(
        role_user=query,
        role_assistant=answer,
        intent=intent,
        timestamp=now()
    ))
    if len(turns) > 5:
        turns = turns[-5:]     # Sliding window — drop oldest
    store.set(session_id, turns)
```

### 19.5 History Formatter Output

The formatter converts the turn list into a clean, LLM-readable block:

```
User: What services does Technossus offer?
Assistant: Technossus provides AI, cloud, digital engineering, and enterprise technology solutions across multiple industries.

User: Which of those involve machine learning?
Assistant: Their AI practice includes machine learning, NLP, computer vision, and intelligent automation capabilities.

User: Do they have any case studies on that?
Assistant: Yes — you can explore relevant case studies at /case-studies, which covers AI and digital transformation projects.
```

Empty history (first turn of session) produces an empty string — no history block is injected into the prompt at all, which avoids confusing the LLM.

### 19.6 Memory-Aware Intent Classification

With history, the intent classifier can correctly resolve follow-up queries:

| Query (isolated) | Intent without history | Intent with history |
|------------------|----------------------|---------------------|
| "Tell me more about that" | `confused_input` | `ai_capabilities` (resolves "that" from prior turn) |
| "What about careers there?" | `careers_query` | `careers_query` (correct — no change needed) |
| "And the contact details?" | `confused_input` | `contact_request` (resolves "contact details" topic) |
| "Can I see examples?" | `confused_input` | `case_studies` (resolves from prior services topic) |

The intent classifier prompt includes a history block and an instruction:

```
If the user's message is a follow-up or uses pronouns like "that", "it", "there",
or "those", use the conversation history to determine what they are referring to,
then classify the intent of the complete, resolved query.
```

### 19.7 Session Lifecycle

| Event | Action |
|-------|--------|
| New session (no session_id sent) | API generates a new UUID session_id; returns it in response |
| Existing session_id sent | History loaded from store; used for current turn |
| Session idle > TTL (30 min) | Redis auto-expires the key; next request starts a new clean window |
| User resets / closes widget | Frontend can send `DELETE /api/v1/session/{session_id}` to clear early |
| Session not found in store | Treated as new session; no error |

### 19.8 What Is Stored Per Turn

```python
class ConversationTurn(BaseModel):
    turn_index: int               # 1-based position in session
    user_query: str               # Raw user input
    assistant_answer: str         # Generated answer text (truncated to 300 chars for storage)
    intent: str                   # Classified intent for that turn
    timestamp: datetime           # UTC timestamp
    pipeline: str                 # "rag" | "playbook" | "guardrail"
```

> `assistant_answer` is truncated to 300 characters when stored to keep Redis memory usage bounded. The full answer is always returned to the frontend; only the stored summary is trimmed.

### 19.9 Memory in the Context Window Budget

The answer generation LLM receives:

| Section | Approx. tokens |
|---------|---------------|
| System prompt + persona | ~200 |
| History block (5 turns × ~150 tokens) | ~750 |
| Retrieved context (5 chunks × ~400 tokens) | ~2000 |
| Current user query | ~50 |
| **Total** | **~3000** |

This fits comfortably within `llama3`'s 8K context window, leaving ~5000 tokens for the generated answer and headroom.

---

## 20. Conversation Design Integration

The `conversation/` module encodes the full Techno-AI conversation design specification as executable logic.

### 19.1 Persona Constants (`persona.py`)

```python
PERSONA = {
    "name": "Techno-AI",
    "archetype": "Intelligent Digital Consultant",
    "tone": "warm_professional",
    "avoids": ["defensive", "generic", "sales-heavy", "emotionally artificial"],
    "user_goal": "Guided, understood, supported, confident in Technossus"
}
```

### 19.2 Response Playbook (`response_playbook.py`)

Maps intent → template response. Loaded from `config/conversation_design.yaml`.

```yaml
playbook:
  greeting:
    response: "Hello! I can help you explore our services, industries, AI capabilities, and case studies."
    chips: ["Our Services", "AI Capabilities", "Get in Touch", "Careers"]

  general_help:
    response: "I can help with: services and solutions, AI capabilities, industries we serve, leadership information, case studies, and company details."
    chips: ["Services", "AI Capabilities", "Case Studies", "Contact Us"]

  contact_request:
    response: "You can reach us at contact@technossus.com or call +1 (949) 769-3500. You can also visit our contact page."
    links:
      - label: "Contact Us"
        url: "/contact"
    chips: []

  out_of_scope:
    response: "That's outside my area of focus — I'm designed to help with Technossus solutions, industries, and company information."
    chips: ["What can you help with?", "Contact the team"]

  emotional_distress:
    response: "I'm sorry you're having a difficult day. I may not be the right place for personal support, but I'm here whenever you need help with anything Technossus-related."
    chips: []

  confused_input:
    response: "I'm not sure I understood that. Could you rephrase your question and I'll do my best to help?"
    chips: []
```

### 19.3 Typing Indicators

Typing messages are cycled randomly per conversation design spec:
```
["Techno-AI is typing...", "Thinking...", "Just a sec...",
 "Let me check that for you...", "One moment...", "On it...",
 "Looking into that now..."]
```

Long-running responses (> 3s) trigger:
```
["Still with you — just a moment more...", "Almost there..."]
```

### 19.4 Navigation Guidelines

| Intent | Suggested Links |
|--------|----------------|
| `services_query` | `/services`, `/services/artificial-intelligence` |
| `ai_capabilities` | `/services/artificial-intelligence`, `/case-studies` |
| `industries_query` | `/industries`, `/case-studies` |
| `case_studies` | `/case-studies` |
| `careers_query` | `/careers`, `/about-us` |
| `contact_request` | `/contact` |
| `consultation_request` | `/contact`, `contact@technossus.com` |
| `leadership_query` | `/about-us` |

---

## 21. Frontend Architecture (React)

### 20.1 Technology Stack

| Tool | Purpose |
|------|---------|
| React 18 | UI framework |
| Vite | Build tool |
| Zustand | Lightweight state management |
| TailwindCSS | Utility-first styling |
| Axios | API calls |
| Framer Motion | Animations (typing indicator, message entrance) |

### 20.2 Component Tree

```
App
└── ChatWidget
    ├── ChatHeader (Techno-AI branding, minimize/close)
    ├── MessageFeed (scrollable)
    │   ├── MessageBubble (user / bot variants)
    │   │   ├── BotAvatar
    │   │   ├── ResponseText (markdown-safe)
    │   │   └── SourceLinks (inline suggested pages)
    │   └── TypingIndicator (animated dots + cycling text)
    ├── NextQuestionSuggestions (3 clickable chips after bot message)
    ├── QuickReplyChips (context chips from conversation design)
    └── InputBar
        ├── TextInput
        └── SendButton
```

### 21.3 State Shape (Zustand)

```javascript
{
  messages: [{ id, role, content, links, chips, timestamp }],
  isLoading: boolean,
  typingText: string,
  sessionId: string,               // Persisted in sessionStorage
  nextQuestions: [string, string, string],
  isOpen: boolean,
  turnCount: number                // ★ NEW — tracks how many turns this session has had
}
```

> `sessionId` is generated by the backend on the first request and stored in the browser's `sessionStorage`. It is sent with every subsequent request so the backend can load and update the correct memory window. Clearing `sessionStorage` (e.g. closing the tab) starts a fresh session.

### 20.4 First Message (Cold Start)

On widget open (before any user input):
```
"Hi there! I'm Techno-AI. Ask me about Technossus services, AI capabilities, 
industries we work in, or anything else you'd like to know."
```
Chips: `[Our Services] [AI Capabilities] [Get in Touch] [Careers]`

### 20.5 Error States

All error states surface human-readable copy per conversation design:
- General error → `"Something went wrong on my end. Please try again or reach out at contact@technossus.com."`
- Connection lost → `"It looks like I've lost connection. Please refresh the page."`
- Repeated failure → `"I'm having trouble with that one. It might be worth contacting our team directly."`

---

## 22. Backend Architecture (FastAPI)

### 22.1 Application Bootstrap

```
chatbot/main.py
├── Create FastAPI app
├── Load settings (config.py)
├── Initialize ChromaDB client (singleton)
├── Load Ollama clients (intent + generation)
├── Load embedding model
├── Load reranker
├── Initialize Session Store (Redis or in-memory per config)   ★ NEW
├── Initialize Memory Manager (wraps session store)            ★ NEW
├── Register API routers
├── Register middleware (CORS, logging, rate limiting)
└── Register lifespan events (startup/shutdown)
```

### 22.2 Dependency Injection

All heavy resources (ChromaDB, Ollama client, reranker model, **session store, memory manager**) are instantiated once at startup and injected via FastAPI's `Depends()` system. This prevents cold-start latency on individual requests.

### 22.3 Streaming Responses

The chat endpoint supports **Server-Sent Events (SSE)** streaming so the frontend can display the answer token-by-token. Memory is saved **after** the full answer is streamed, not mid-stream.

---

## 23. API Endpoint Design

### Base URL: `/api/v1/`

| Method | Path | Description | Auth |
|--------|------|-------------|------|
| `POST` | `/chat` | Main chat endpoint | None (rate limited) |
| `GET` | `/chat/stream` | SSE streaming chat | None (rate limited) |
| `GET` | `/health` | Liveness + readiness check | None |
| `GET` | `/health/detailed` | Component-level health | Internal |
| **`GET`** | **`/session/{session_id}/history`** | **Retrieve last 5 turns for a session** | **None (rate limited)** |
| **`DELETE`** | **`/session/{session_id}`** | **Clear session memory (user reset)** | **None** |
| `POST` | `/admin/ingest` | Trigger RAG ingestion | Admin token |
| `POST` | `/admin/ingest/flush` | Clear + re-ingest | Admin token |
| `GET` | `/admin/stats` | Ingestion stats, index size | Admin token |
| `DELETE` | `/admin/cache` | Flush response cache | Admin token |

### `POST /api/v1/chat` — Request

```json
{
  "session_id": "uuid-or-null",
  "query": "What AI services does Technossus offer?"
}
```

> `context_window` is removed from the request — the backend now owns all memory. The frontend only needs to send `session_id` and `query`. If `session_id` is null or omitted, the backend creates a new session and returns the ID.

### `POST /api/v1/chat` — Response

```json
{
  "session_id": "uuid",
  "response": {
    "text": "Technossus delivers enterprise AI solutions including...",
    "links": [
      {"label": "AI Services", "url": "/services/artificial-intelligence"},
      {"label": "Case Studies", "url": "/case-studies"}
    ],
    "quick_reply_chips": ["Tell me more", "View Case Studies", "Talk to Someone"]
  },
  "next_questions": [
    "What industries does Technossus serve with AI?",
    "Can you share an AI case study?",
    "How can I start an AI project with Technossus?"
  ],
  "metadata": {
    "intent": "ai_capabilities",
    "confidence": 0.92,
    "pipeline": "rag",
    "latency_ms": 1240,
    "turn_index": 3,
    "history_turns_used": 2
  }
}
```

### `GET /api/v1/session/{session_id}/history` — Response

```json
{
  "session_id": "uuid",
  "turns": [
    {
      "turn_index": 1,
      "user_query": "What services does Technossus offer?",
      "assistant_answer": "Technossus provides AI, cloud, digital engineering...",
      "intent": "services_query",
      "timestamp": "2025-01-01T10:01:00Z",
      "pipeline": "rag"
    }
  ],
  "total_turns": 1
}
```

---

## 24. Data Models and Schemas

### `ChatRequest` (Pydantic)

```python
class ChatRequest(BaseModel):
    session_id: Optional[str] = None   # ★ None = new session; backend assigns UUID
    query: str = Field(..., min_length=1, max_length=2000)
    # context_window removed — memory is now managed server-side
```

### `ChatResponse` (Pydantic)

```python
class ChatResponse(BaseModel):
    session_id: str
    response: BotResponse
    next_questions: List[str] = Field(max_items=3)
    metadata: ResponseMetadata

class BotResponse(BaseModel):
    text: str
    links: List[PageLink] = []
    quick_reply_chips: List[str] = []

class ResponseMetadata(BaseModel):
    intent: str
    confidence: float
    pipeline: Literal["rag", "playbook", "guardrail"]
    latency_ms: int
    turn_index: int                    # ★ NEW — which turn in the session this is
    history_turns_used: int            # ★ NEW — how many history turns were injected
```

### ★ `ConversationTurn` (Pydantic)

```python
class ConversationTurn(BaseModel):
    turn_index: int
    user_query: str
    assistant_answer: str = Field(max_length=300)  # Truncated for storage
    intent: str
    timestamp: datetime
    pipeline: Literal["rag", "playbook", "guardrail"]
```

### ★ `SessionMemory` (Pydantic)

```python
class SessionMemory(BaseModel):
    session_id: str
    turns: List[ConversationTurn] = []
    created_at: datetime
    last_updated: datetime

    @property
    def last_n_turns(self, n: int = 5) -> List[ConversationTurn]:
        return self.turns[-n:]
```

### ★ `CrawledDocument` — Individual Page (Pydantic)

```python
class CrawledDocument(BaseModel):
    id: str
    url: HttpUrl
    parent_url: Optional[HttpUrl]          # None for root/seed pages
    crawled_at: datetime
    content_hash: str
    metadata: PageMetadata
    content: PageContent
    links: PageLinks
    crawl_status: Literal["success", "failed", "skipped"]

class PageMetadata(BaseModel):
    title: str
    description: Optional[str]
    page_type: str
    depth: int
    canonical_url: Optional[HttpUrl]
```

### ★ `EnrichedDocument` — Parent with Children Attached (Pydantic)

```python
class ChildContext(BaseModel):
    id: str
    url: HttpUrl
    link_text: str
    metadata: PageMetadata
    content: PageContent
    child_context: List["ChildContext"] = []   # Recursive — grandchildren etc.

class EnrichedDocument(BaseModel):
    id: str
    url: HttpUrl
    parent_url: Optional[HttpUrl]
    crawled_at: datetime
    content_hash: str
    metadata: PageMetadata
    content: PageContent
    links: PageLinks
    child_context: List[ChildContext] = []     # All children attached here
    crawl_status: Literal["success", "failed", "skipped"]
```

### ★ `Chunk` — Ingestion Unit (Pydantic)

```python
class Chunk(BaseModel):
    id: str                                    # {doc_id}_{relationship_type}_{index}
    text: str
    metadata: ChunkMetadata

class ChunkMetadata(BaseModel):
    url: str
    title: str
    page_type: str
    chunk_index: int
    heading_context: Optional[str]
    content_hash: str
    parent_url: Optional[str]                  # ★ NEW
    relationship_type: Literal["parent", "child", "parent_with_children"]  # ★ NEW
    depth: int                                 # ★ NEW
    child_count: int = 0                       # ★ NEW — for parent chunks
```

### `IntentResult` (Pydantic)

```python
class IntentResult(BaseModel):
    intent: str
    confidence: float
    raw_response: str
```

### ★ `PageGraphEdge` (Pydantic)

```python
class PageGraphEdge(BaseModel):
    parent_url: HttpUrl
    child_url: HttpUrl
    link_text: str
    depth: int
    discovered_at: datetime
```

---

## 25. Configuration Management

All config is stored in `config/settings.yaml` and overridable via environment variables (`.env`). No hardcoded values in source code.

### `config/settings.yaml`

```yaml
app:
  name: "Techno-AI"
  version: "1.0.0"
  log_level: "INFO"
  environment: "development"  # Override: APP_ENVIRONMENT

crawler:
  base_url: "https://technossus.com"  # Override: CRAWLER_BASE_URL
  max_depth: 10
  max_pages: 1000
  concurrency: 5
  politeness_delay_ms: 1500
  user_agent: "TechnoAI-Crawler/1.0"
  skip_paths: ["/admin", "/login", "/wp-admin"]
  skip_extensions: [".pdf", ".png", ".jpg", ".zip", ".mp4"]
  output_dir: "data/crawled"

chatbot:
  vector_store:
    type: "chroma"
    persist_dir: "data/vectorstore"
    collection_name: "technossus_kb"
    top_k_retrieval: 20
    top_k_rerank: 5

  embedding:
    model: "nomic-embed-text"
    ollama_url: "http://localhost:11434"  # Override: OLLAMA_URL

  llm:
    intent_model: "llama3"
    answer_model: "llama3"
    temperature_answer: 0.3
    temperature_next_q: 0.5
    max_tokens_answer: 400
    max_tokens_next_q: 150

  chunking:
    max_chunk_tokens: 400
    overlap_tokens: 60
    min_chunk_tokens: 80

  guardrails:
    confidence_threshold: 0.75
    out_of_scope_intents: ["out_of_scope", "emotional_distress", "confused_input"]

  memory:                              # ★ NEW
    enabled: true
    max_turns: 5                       # Sliding window size
    backend: "redis"                   # "redis" or "in_memory"
    redis_url: "redis://localhost:6379" # Override: REDIS_URL
    session_ttl_seconds: 1800          # 30 minutes idle timeout
    answer_storage_max_chars: 300      # Max chars stored per answer turn

api:
  cors_origins: ["http://localhost:5173", "https://technossus.com"]
  rate_limit_rpm: 60
  admin_token_env: "ADMIN_API_TOKEN"
```

---

## 26. Logging and Monitoring Strategy

### Logging

| Library | Usage |
|---------|-------|
| `structlog` | JSON structured logging |
| Request ID | UUID injected per request via middleware |
| Log levels | DEBUG (dev), INFO (staging), WARNING+ (prod) |

**Log fields per chat request:**
```json
{
  "event": "chat_request",
  "session_id": "...",
  "intent": "ai_capabilities",
  "confidence": 0.92,
  "pipeline": "rag",
  "retrieval_top_k": 5,
  "latency_ms": 1240,
  "turn_index": 3,
  "history_turns_used": 2,
  "timestamp": "..."
}
```

### Metrics (Prometheus)

| Metric | Type | Labels |
|--------|------|--------|
| `chatbot_requests_total` | Counter | intent, pipeline, status |
| `chatbot_latency_seconds` | Histogram | pipeline |
| `chatbot_retrieval_score` | Histogram | — |
| `chatbot_intent_confidence` | Histogram | intent |
| `crawler_pages_crawled_total` | Counter | status |
| `ollama_inference_seconds` | Histogram | model, task |
| **`chatbot_session_turns_total`** | **Histogram** | **— (distribution of turns per session)** |
| **`chatbot_memory_hits_total`** | **Counter** | **— (requests where history was available)** |
| **`chatbot_memory_latency_ms`** | **Histogram** | **backend (redis, in_memory)** |

### Dashboards (Grafana)

- Intent distribution over time
- Response latency P50/P95/P99
- Out-of-scope rate
- Crawler success/failure rate
- Ollama model inference time

---

## 27. Error Handling Strategy

| Error Type | Handling | User-Facing Message |
|------------|----------|---------------------|
| Ollama not reachable | Log + fallback to playbook | "Something went wrong. Please try again." |
| ChromaDB unavailable | Log critical + HTTP 503 | "Service temporarily unavailable." |
| Intent classification fails | Default to `general_help` intent | Silent fallback |
| Retrieval returns 0 results | Skip to low-confidence guardrail | "I may not have enough info on that..." |
| LLM generates empty answer | Trigger playbook fallback | Contact escalation response |
| Next-question gen fails | Return static chips from playbook | Silent fallback, no error shown |
| Request timeout (> 5s) | Return partial response + timeout message | "Still with you — just a moment more..." |
| Rate limit exceeded | HTTP 429 | "Too many requests. Please wait a moment." |
| **Redis unavailable** | **Fall back silently to in-memory store for that request; log warning** | **No error shown — session continues without history** |
| **Session store write fails** | **Log error; continue — turn not saved but answer is returned** | **Transparent to user** |
| **History corrupted / invalid** | **Discard history for that request; treat as new session** | **Silent fallback** |

---

## 27. Guardrails and Fallback Handling

### 27.1 Scope Guardrail

```python
def is_in_scope(intent: str, confidence: float) -> bool:
    if intent in OUT_OF_SCOPE_INTENTS:
        return False
    if confidence < CONFIDENCE_THRESHOLD:
        return False
    return True
```

### 27.2 Hallucination Guardrail

Before returning an LLM-generated answer:
1. Verify at least one retrieved chunk has similarity score > 0.60
2. If no chunks meet threshold → override to low-confidence playbook response
3. Never present an answer without at least one supporting source chunk

### 27.3 Prompt Injection Guardrail

- Strip common prompt injection patterns from user input (e.g., "Ignore previous instructions")
- Max input length: 2000 chars
- Log and flag any injection attempts

### 27.4 Fallback Priority

```
1. Intent-specific playbook template (fastest)
2. Low-confidence RAG answer with disclaimer
3. Generic "I may not have enough information" + contact escalation
4. Hard error: system unavailable message
```

---

## 28. Performance Optimization

| Optimization | Technique |
|-------------|-----------|
| **Embedding cache** | Cache embeddings for recent queries (LRU, 500 entries) |
| **Playbook pre-routing** | Skip RAG entirely for greeting/farewell/contact intents |
| **Chunk preloading** | Warm ChromaDB query cache on startup |
| **Async everywhere** | All I/O (Ollama, ChromaDB, HTTP) uses `asyncio` |
| **Streaming** | SSE streaming so first tokens appear in < 500ms |
| **Reranker batching** | Score all 20 candidates in single forward pass |
| **Connection pooling** | Reuse HTTP connections to Ollama |
| **Response cache** | Cache identical queries for 5 minutes (Redis) |

---

## 29. Scalability Plan

| Dimension | Approach |
|-----------|----------|
| **Horizontal API scaling** | Stateless FastAPI → multiple instances behind nginx |
| **Vector DB scaling** | Migrate to ChromaDB HTTP server mode; later Qdrant or Weaviate |
| **Ollama scaling** | Multiple Ollama instances per GPU; load-balanced |
| **Caching layer** | Redis for response cache and session storage |
| **Crawler scaling** | Distributed crawl with Scrapy-Redis or Celery workers |
| **CDN for frontend** | Static React build on CDN (CloudFront / Vercel) |

---

## 30. Low-Latency Design Considerations

| Target | Technique |
|--------|-----------|
| **Intent classification < 200ms** | Lightweight `llama3` prompt with forced JSON output |
| **Retrieval < 100ms** | ChromaDB ANN with pre-computed embeddings |
| **Reranking < 150ms** | MiniLM-L6 is tiny — fast CPU inference |
| **Answer generation < 1500ms** | Temperature 0.3 reduces sampling time; streaming hides wait |
| **Total P95 < 2500ms** | Pre-routing playbook intents avoids RAG entirely |
| **Frontend perceived latency** | Typing indicator + SSE streaming starts immediately |

---

## 31. Security Considerations

| Risk | Mitigation |
|------|------------|
| Prompt injection | Input sanitization + injection pattern detection |
| Admin endpoint abuse | Bearer token auth on all `/admin/*` routes |
| Rate limiting | 60 RPM per IP on chat endpoints |
| CORS | Allowlist of trusted origins in config |
| Data exposure | Crawled data stored locally, never served raw |
| Dependency vulnerabilities | `pip audit` + `npm audit` in CI |
| Secret management | All tokens via env vars, never in source code |
| Logging PII | Strip user queries from logs in GDPR mode (configurable) |

---

## 32. Production Readiness Checklist

- [ ] All config values externalized to `settings.yaml` / env vars
- [ ] Docker images for all services (crawler, chatbot, frontend)
- [ ] `docker-compose.prod.yml` with resource limits
- [ ] Health check endpoints implemented and responding
- [ ] Prometheus metrics endpoint `/metrics` active
- [ ] Grafana dashboards provisioned
- [ ] Structured JSON logging to stdout
- [ ] Log aggregation (Loki / ELK) configured
- [ ] Rate limiting active on all public endpoints
- [ ] Admin endpoints protected by token auth
- [ ] Automated tests passing (unit + integration)
- [ ] RAG evaluation metrics above baseline thresholds
- [ ] ChromaDB persistence path backed up
- [ ] Ollama models pulled and warm (`llama3`, `nomic-embed-text`)
- [ ] Frontend build optimized (`vite build`)
- [ ] CDN / reverse proxy configured
- [ ] CORS allowlist matches production domains
- [ ] **Redis running with AOF persistence enabled**
- [ ] **Session TTL configured and tested**
- [ ] **Redis memory fallback tested under Redis failure conditions**
- [ ] **`session_id` persisted in frontend `sessionStorage` and sent on every request**
- [ ] README with setup, configuration, and runbook

---

## 33. Testing Strategy

### 33.1 Crawler Tests

| Test | Type | Description |
|------|------|-------------|
| `test_crawler_fetches_page` | Unit | Mocked HTTP response → CrawledDocument |
| `test_link_extractor_internal_only` | Unit | Only internal links extracted |
| `test_deduplicator_skips_same_hash` | Unit | Duplicate doc not written to store |
| `test_cleaner_removes_nav` | Unit | Nav/footer stripped from content |
| `test_full_crawl_small_site` | Integration | Crawl a test HTML server |

### 34.2 Chatbot Tests

| Test | Type | Description |
|------|------|-------------|
| `test_intent_classifier_greeting` | Unit | "Hi" → `greeting` intent |
| `test_intent_classifier_out_of_scope` | Unit | "Who won the World Cup?" → `out_of_scope` |
| `test_intent_follow_up_resolves_with_history` | Unit | "Tell me more about that" + history → correct intent |
| `test_retriever_returns_relevant_chunks` | Unit | Query returns chunks with score > 0.6 |
| `test_guardrail_blocks_emotional` | Unit | Emotional input → guardrail response |
| `test_next_questions_format` | Unit | Generator returns exactly 3 strings |
| `test_next_questions_no_repeats` | Unit | Suggested Qs not already in history |
| **`test_memory_load_empty_session`** | **Unit** | **New session_id → empty history returned** |
| **`test_memory_save_and_load`** | **Unit** | **Save 3 turns → load returns all 3** |
| **`test_memory_sliding_window`** | **Unit** | **Save 7 turns → load returns only last 5** |
| **`test_memory_redis_fallback`** | **Unit** | **Redis unavailable → in-memory fallback, no crash** |
| **`test_memory_ttl_expiry`** | **Integration** | **After TTL elapses, session returns empty history** |
| `test_full_chat_pipeline` | Integration | End-to-end POST /chat with mocked Ollama and memory |
| `test_streaming_response` | Integration | SSE stream produces tokens |

### 33.3 Frontend Tests

| Test | Type | Tool |
|------|------|------|
| Component renders | Unit | Vitest + React Testing Library |
| Cold start message shown | Unit | — |
| Chips display after bot response | Unit | — |
| Input disabled during loading | Unit | — |
| API error renders fallback message | Integration | — |

---

## 34. Evaluation Strategy

### 34.1 Crawler Evaluation

| Metric | Method | Target |
|--------|--------|--------|
| Coverage | `crawled_pages / total_site_pages` | > 95% |
| Content quality | Manual sample of 20 pages, rate 1-5 | Avg ≥ 4 |
| Dedup accuracy | Count duplicate pages in output | 0 duplicates |
| Failed pages | `failed / total_attempted` | < 2% |

### 34.2 Retrieval Evaluation

Prepare a golden QA dataset of 50 question → expected source page pairs.

| Metric | Formula | Target |
|--------|---------|--------|
| Recall@5 | Expected page in top 5 results | > 90% |
| MRR (Mean Reciprocal Rank) | `1/rank` averaged | > 0.80 |
| Retrieval latency P95 | Timer on retrieval step | < 100ms |

### 34.3 Answer Evaluation

| Metric | Method | Target |
|--------|--------|--------|
| Faithfulness | LLM-as-judge: "Is answer grounded in context?" | > 90% faithful |
| Relevance | LLM-as-judge: "Does answer address the query?" | > 85% relevant |
| Hallucination rate | Facts in answer not in any source chunk | < 5% |
| Intent accuracy | Compare classifier output vs human labels on 100 queries | > 92% |

### 34.4 Evaluation Tooling

Use **RAGAS** (open source RAG evaluation framework) for automated faithfulness and relevance scoring. Store eval results in `data/eval_results/`.

---

## 35. Deployment Plan

### 35.1 Environments

| Env | Purpose | Config |
|-----|---------|--------|
| Local | Development | `docker-compose.yml`, `.env.local` |
| Staging | QA + integration testing | `.env.staging`, same compose |
| Production | Live traffic | `docker-compose.prod.yml`, secrets manager |

### 36.2 Docker Services (`docker-compose.yml`)

```yaml
services:
  chatbot:        # FastAPI backend
  frontend:       # React (nginx-served)
  ollama:         # Ollama LLM server
  chromadb:       # Vector store HTTP server
  redis:          # Session memory store + response cache
  prometheus:     # Metrics
  grafana:        # Dashboards
```

### 35.3 Crawler Deployment

The crawler is **not** a long-running service. It runs as a **scheduled job** (cron or CI pipeline):

```bash
# Weekly re-crawl
0 2 * * 0 docker run --rm technossus-crawler python main.py
# Followed immediately by:
docker exec chatbot python -m chatbot.ingestion.pipeline --mode incremental
```

---

## 36. Phase-by-Phase Implementation Roadmap

```mermaid
gantt
    title Techno-AI Implementation Roadmap
    dateFormat  YYYY-MM-DD
    section Phase 1: Foundation
    Project setup & config structure    :p1a, 2025-01-01, 3d
    Crawler core (requests + BS4)       :p1b, after p1a, 5d
    Content extractor & cleaner        :p1c, after p1b, 4d
    JSON storage module                :p1d, after p1c, 2d

    section Phase 2: RAG Core
    ChromaDB setup & schemas           :p2a, after p1d, 2d
    Chunker + embedder pipeline        :p2b, after p2a, 4d
    Ingestion pipeline (full mode)     :p2c, after p2b, 3d
    Basic retriever                    :p2d, after p2c, 3d

    section Phase 3: Intelligence
    Intent classifier (Ollama)         :p3a, after p2d, 3d
    Query router                       :p3b, after p3a, 2d
    Answer generator                   :p3c, after p3b, 4d
    Next-question generator            :p3d, after p3c, 2d
    Reranker integration               :p3e, after p3d, 2d

    section Phase 4: Conversation Design
    Persona & playbook module          :p4a, after p3e, 3d
    Guardrails engine                  :p4b, after p4a, 3d
    Response formatter                 :p4c, after p4b, 2d

    section Phase 5: API & Frontend
    FastAPI endpoints                  :p5a, after p4c, 4d
    Streaming (SSE)                    :p5b, after p5a, 2d
    React chat widget                  :p5c, after p5b, 6d
    Quick reply chips + next questions :p5d, after p5c, 3d

    section Phase 6: Production
    Logging + monitoring               :p6a, after p5d, 3d
    Testing (unit + integration)       :p6b, after p6a, 4d
    RAG evaluation                     :p6c, after p6b, 3d
    Docker + deployment                :p6d, after p6c, 3d
    Playwright crawler (JS pages)      :p6e, after p6d, 3d
```

---

## 37. Algorithms and Pseudocode

### 37.1 Crawler Main Loop — Graph Traversal with Parent Tracking

```python
async def crawl(config: CrawlerConfig):
    visited: set[str] = set()
    content_hashes: set[str] = set()
    site_graph: dict[str, list[str]] = defaultdict(list)  # parent → [children]
    graph_edges: list[PageGraphEdge] = []

    queue: PriorityQueue[FrontierEntry] = PriorityQueue()

    # Seed from sitemap — root pages have no parent
    sitemap_urls = await parse_sitemap(config.base_url)
    for url in sitemap_urls:
        queue.push(FrontierEntry(url=url, parent_url=None, depth=0, priority=0))

    # Also seed homepage directly
    queue.push(FrontierEntry(url=config.base_url, parent_url=None, depth=0, priority=0))

    while not queue.empty() and len(visited) < config.max_pages:
        entry = queue.pop()
        url, parent_url, depth = entry.url, entry.parent_url, entry.depth

        if url in visited or not is_same_domain(url, config.base_url):
            continue
        if matches_skip_pattern(url, config.skip_paths, config.skip_extensions):
            continue

        visited.add(url)

        # Record the edge in the site graph
        if parent_url:
            site_graph[parent_url].append(url)
            graph_edges.append(PageGraphEdge(
                parent_url=parent_url,
                child_url=url,
                link_text=entry.link_text,
                depth=depth,
                discovered_at=datetime.utcnow()
            ))

        try:
            html = await fetch_with_retry(url, retries=3)
        except Exception as e:
            failed_store.append(FailedPage(url=url, parent_url=parent_url, error=e))
            continue

        document = extract_content(html, url)
        document.parent_url = parent_url
        document.metadata.depth = depth
        document = clean_and_normalize(document)

        if not meets_quality_threshold(document):
            continue

        if document.content_hash in content_hashes:
            continue  # Duplicate content, skip

        content_hashes.add(document.content_hash)
        json_store.append(document)          # Write individual doc

        # Enqueue all internal links found on this page
        if depth < config.max_depth:
            for link_url, link_text in document.links.internal_with_text:
                if link_url not in visited:
                    queue.push(FrontierEntry(
                        url=link_url,
                        parent_url=url,            # ← THIS page is the parent
                        depth=depth + 1,
                        priority=depth + 1,
                        link_text=link_text
                    ))

        await asyncio.sleep(config.politeness_delay_ms / 1000)

    # Persist the site graph
    relationship_store.write(graph_edges)

    # Run context merger to build enriched documents
    context_merger.build_enriched_documents(
        pages_jsonl="data/crawled/pages.jsonl",
        graph_jsonl="data/crawled/page_graph.jsonl",
        output_jsonl="data/crawled/pages_enriched.jsonl"
    )

    write_crawl_metadata(visited, graph_edges, config)
```

### 37.1b Context Merger Algorithm

```python
def build_enriched_documents(pages_jsonl, graph_jsonl, output_jsonl):
    # Load all pages into a URL-keyed map
    pages: dict[str, CrawledDocument] = load_pages_by_url(pages_jsonl)

    # Load graph edges and build adjacency list
    adjacency: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for edge in load_edges(graph_jsonl):
        adjacency[edge.parent_url].append((edge.child_url, edge.link_text))

    # Find root nodes (pages with no parent or whose parent is not in our crawl)
    all_child_urls = {child for children in adjacency.values() for child, _ in children}
    root_urls = [url for url in pages if url not in all_child_urls]

    def build_enriched(url: str, link_text: str = "") -> EnrichedDocument:
        doc = pages[url]
        children = adjacency.get(url, [])

        child_contexts = []
        for child_url, child_link_text in children:
            if child_url in pages:
                child_contexts.append(build_enriched(child_url, child_link_text))

        return EnrichedDocument(
            **doc.dict(),
            child_context=child_contexts
        )

    with open(output_jsonl, "w") as f:
        for root_url in root_urls:
            enriched = build_enriched(root_url)
            f.write(enriched.json() + "\n")
```

### 38.2 RAG Query Pipeline with Memory Management

```python
async def handle_chat(request: ChatRequest, memory_manager: MemoryManager) -> ChatResponse:
    start_time = time.monotonic()

    # Step 0: Session setup
    session_id = request.session_id or str(uuid4())

    # Step 1: Load conversation history (last 5 turns)
    history: List[ConversationTurn] = await memory_manager.load_history(session_id)
    history_block: str = history_formatter.format(history)
    history_turns_used = len(history)

    # Step 2: Intent Classification — passes history for follow-up resolution
    intent_result = await classify_intent(
        query=request.query,
        history_block=history_block
    )

    # Step 3: Route query
    if intent_result.intent in PLAYBOOK_INTENTS:
        response = get_playbook_response(intent_result.intent)
        pipeline = "playbook"

    elif intent_result.confidence < CONFIDENCE_THRESHOLD:
        response = get_guardrail_response("low_confidence")
        pipeline = "guardrail"

    elif intent_result.intent in OUT_OF_SCOPE_INTENTS:
        response = get_guardrail_response(intent_result.intent)
        pipeline = "guardrail"

    else:
        # Step 4: RAG pipeline
        chunks = await retrieve(request.query, top_k=20)

        if not chunks or max(c.score for c in chunks) < MIN_RETRIEVAL_SCORE:
            response = get_guardrail_response("low_retrieval")
            pipeline = "guardrail"
        else:
            chunks = rerank(request.query, chunks, top_k=5)
            context = assemble_context(chunks)

            # Answer generation: receives retrieved context + conversation history
            answer = await generate_answer(
                query=request.query,
                context=context,
                intent=intent_result,
                history_block=history_block
            )

            # Next-question generation: history prevents suggesting already-asked Qs
            next_qs = await generate_next_questions(
                query=request.query,
                answer=answer,
                intent=intent_result,
                history_block=history_block
            )

            links = extract_links_from_chunks(chunks, intent_result)
            chips = get_contextual_chips(intent_result.intent, "after_rag")
            response = BotResponse(text=answer, links=links, quick_reply_chips=chips)
            pipeline = "rag"

    if pipeline != "rag":
        try:
            next_qs = await generate_next_questions(
                query=request.query,
                answer=response.text,
                intent=intent_result,
                history_block=history_block
            )
        except Exception:
            next_qs = get_fallback_chips(intent_result.intent)

    # Step 5: Save this turn to session memory (after answer is ready)
    turn_index = await memory_manager.save_turn(
        session_id=session_id,
        user_query=request.query,
        assistant_answer=response.text,
        intent=intent_result.intent,
        pipeline=pipeline
    )

    latency_ms = int((time.monotonic() - start_time) * 1000)

    return ChatResponse(
        session_id=session_id,
        response=response,
        next_questions=next_qs,
        metadata=ResponseMetadata(
            intent=intent_result.intent,
            confidence=intent_result.confidence,
            pipeline=pipeline,
            latency_ms=latency_ms,
            turn_index=turn_index,
            history_turns_used=history_turns_used
        )
    )
```

### 38.2b Memory Manager Pseudocode

```python
class MemoryManager:
    def __init__(self, store: SessionStore, config: MemoryConfig):
        self.store = store
        self.max_turns = config.max_turns        # 5

    async def load_history(self, session_id: str) -> List[ConversationTurn]:
        try:
            turns = await self.store.get(session_id)
            return turns[-self.max_turns:] if turns else []
        except Exception as e:
            log.warning("memory_load_failed", session_id=session_id, error=str(e))
            return []    # Degrade gracefully — no history, not a failure

    async def save_turn(self, session_id, user_query, assistant_answer,
                        intent, pipeline) -> int:
        try:
            turns = await self.store.get(session_id) or []
            turn_index = len(turns) + 1
            turns.append(ConversationTurn(
                turn_index=turn_index,
                user_query=user_query,
                assistant_answer=assistant_answer[:300],  # Trim for storage
                intent=intent,
                timestamp=datetime.utcnow(),
                pipeline=pipeline
            ))
            if len(turns) > self.max_turns:
                turns = turns[-self.max_turns:]           # Sliding window
            await self.store.set(session_id, turns)
            return turn_index
        except Exception as e:
            log.error("memory_save_failed", session_id=session_id, error=str(e))
            return -1   # Turn index unknown; non-fatal
```

### 37.3 Parent-Child Aware Chunking Algorithm

```python
def chunk_enriched_document(doc: EnrichedDocument, config: ChunkConfig) -> List[Chunk]:
    all_chunks = []

    # Stream 1: Parent-own chunks
    parent_chunks = chunk_text(
        text=doc.content.full_text,
        headings=doc.content.headings,
        base_metadata={
            "url": str(doc.url),
            "title": doc.metadata.title,
            "page_type": doc.metadata.page_type,
            "parent_url": str(doc.parent_url) if doc.parent_url else None,
            "relationship_type": "parent",
            "depth": doc.metadata.depth,
            "child_count": len(doc.child_context)
        },
        config=config
    )
    all_chunks.extend(parent_chunks)

    # Stream 3: Parent-summary chunk (parent overview + one-liner per child)
    if doc.child_context:
        summary_lines = [doc.content.paragraphs[0] if doc.content.paragraphs else ""]
        for child in doc.child_context:
            first_para = child.content.paragraphs[0] if child.content.paragraphs else ""
            summary_lines.append(f"{child.link_text}: {first_para[:200]}")
        summary_text = f"{doc.metadata.title}\n" + "\n".join(summary_lines)

        all_chunks.append(Chunk(
            id=f"{doc.id}_parent_with_children_0",
            text=summary_text,
            metadata=ChunkMetadata(
                url=str(doc.url),
                title=doc.metadata.title,
                page_type=doc.metadata.page_type,
                chunk_index=0,
                heading_context=None,
                content_hash=doc.content_hash,
                parent_url=str(doc.parent_url) if doc.parent_url else None,
                relationship_type="parent_with_children",
                depth=doc.metadata.depth,
                child_count=len(doc.child_context)
            )
        ))

    # Stream 2: Recurse into each child
    for child in doc.child_context:
        child_prefix = f"{doc.metadata.title} > {child.link_text}: "
        child_chunks = chunk_text(
            text=child_prefix + child.content.full_text,
            headings=child.content.headings,
            base_metadata={
                "url": str(child.url),
                "title": child.metadata.title,
                "page_type": child.metadata.page_type,
                "parent_url": str(doc.url),
                "relationship_type": "child",
                "depth": child.metadata.depth,
                "child_count": len(child.child_context)
            },
            config=config
        )
        all_chunks.extend(child_chunks)

        # Recurse: grandchildren become children of the current child
        if child.child_context:
            grandchild_doc = EnrichedDocument(**child.dict())
            all_chunks.extend(chunk_enriched_document(grandchild_doc, config))

    return all_chunks
```

---

## 38. Acceptance Criteria per Phase

### Phase 1: Foundation

- [ ] Crawler fetches all pages at `technossus.com` via full internal link graph traversal
- [ ] Every queued URL carries a `parent_url` field (None only for root/seed pages)
- [ ] `page_graph.jsonl` contains one edge record per discovered internal link
- [ ] `pages.jsonl` contains individual page documents with correct `parent_url` values
- [ ] `pages_enriched.jsonl` is generated by `context_merger` with `child_context` arrays populated
- [ ] Multi-level nesting is correct (grandchildren nested inside children inside parents)
- [ ] `failed_pages.jsonl` logs all 4xx/5xx responses with `parent_url`
- [ ] Zero duplicate content hashes in output
- [ ] Crawler respects `skip_paths` and `skip_extensions` config

### Phase 2: RAG Core

- [ ] Ingestion pipeline reads from `pages_enriched.jsonl` (not `pages.jsonl`)
- [ ] All three chunk types (`parent`, `child`, `parent_with_children`) are present in ChromaDB
- [ ] Each chunk's metadata includes `parent_url`, `relationship_type`, `depth`, `child_count`
- [ ] Child chunks are prefixed with `{parent_title} > {link_text}: `
- [ ] Retrieval with child context expansion returns both parent and child chunks for broad queries
- [ ] Recall@5 > 90% on golden QA dataset across parent and child page queries

### Phase 3: Intelligence

- [ ] Intent classifier achieves > 92% accuracy on 100 labeled test queries
- [ ] Query router correctly routes to playbook vs RAG for all 14 intent types
- [ ] Answer generator produces non-hallucinated answers (RAGAS faithfulness > 90%)
- [ ] Next-question generator returns exactly 3 valid, relevant strings

### Phase 4: Conversation Design

- [ ] All 14 intent playbook responses match conversation design spec
- [ ] Emotional distress queries return empathy response (never a RAG answer)
- [ ] Out-of-scope queries return scoped refusal with redirect chips
- [ ] Typing indicators cycle through correct copy strings

### Phase 5: API & Frontend

- [ ] `POST /api/v1/chat` responds correctly for all 14 intent types
- [ ] `session_id` is generated by backend on first request; returned in every response
- [ ] Subsequent requests with same `session_id` load and inject conversation history
- [ ] History is correctly trimmed to last 5 turns (older turns are dropped)
- [ ] `turn_index` and `history_turns_used` are accurate in response metadata
- [ ] Follow-up queries ("tell me more about that") are resolved correctly using history
- [ ] `DELETE /api/v1/session/{session_id}` clears the stored history
- [ ] Redis session TTL of 30 minutes causes history to expire correctly
- [ ] Redis failure causes graceful degradation — no crash, history treated as empty
- [ ] SSE streaming delivers first token within 500ms
- [ ] React widget persists `session_id` in `sessionStorage`; sends it on every request
- [ ] Quick reply chips are context-accurate per conversation design
- [ ] Next-question chips are displayed and clickable

### Phase 6: Production

- [ ] All unit and integration tests pass
- [ ] Docker compose brings up all services clean
- [ ] Prometheus metrics available at `/metrics`
- [ ] P95 response latency < 2500ms under simulated load
- [ ] Admin endpoints return 401 without valid token

---

## 40. Final Expected Deliverables

| # | Deliverable | Description |
|---|-------------|-------------|
| D1 | `crawler/` module | Complete, tested website crawler with full graph traversal and parent-child assembly |
| D2 | `chatbot/` module | Complete RAG + intent + memory + conversation design module |
| **D2a** | **`chatbot/memory/`** | **Session memory manager with Redis and in-memory backends, sliding 5-turn window** |
| D3 | `frontend/` | React chat widget with `sessionId` persistence and full Techno-AI UX |
| D4 | FastAPI backend | All endpoints including `/session` routes, middleware, streaming, admin |
| D5 | `data/crawled/pages.jsonl` | Individual page documents with `parent_url` fields |
| D5a | `data/crawled/page_graph.jsonl` | Site graph edge records |
| D5b | `data/crawled/pages_enriched.jsonl` | Parent documents with full child_context trees attached |
| D6 | ChromaDB vectorstore | Indexed knowledge base with parent/child/parent_with_children chunks |
| D7 | `config/settings.yaml` | Fully parameterized configuration including memory settings |
| D8 | `config/conversation_design.yaml` | Executable persona + playbook config |
| D9 | `docker-compose.yml` | One-command local setup including Redis |
| D10 | `docker-compose.prod.yml` | Production-ready compose with resource limits |
| D11 | Test suite | Unit + integration tests for all modules including memory manager |
| D12 | Evaluation report | RAGAS scores, Recall@5, intent accuracy, follow-up resolution accuracy |
| D13 | Grafana dashboards | Pre-provisioned monitoring dashboards including memory/session metrics |
| D14 | `README.md` | Setup, config, run, and operations guide |

---

*End of Implementation Plan v3 — Techno-AI Chatbot for Technossus*  
*v1: Base RAG chatbot with crawler, ChromaDB, Ollama, React frontend.*  
*v2: Full site graph traversal; parent-child content model with child_context attachment.*  
*v3: Session memory management — sliding 5-turn window per session, injected into intent classification and answer generation for conversational continuity.*
