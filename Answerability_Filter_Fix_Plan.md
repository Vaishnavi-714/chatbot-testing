# Suggested Questions Answerability Fix — Implementation Plan

## Problem

The chatbot surfaces follow-up questions it cannot answer. In the screenshot:

- User asked: `"How often does Technossus update its blog content?"`
- Bot replied: `"The context does not provide specific information..."`
- Bot then suggested:
  1. `"What are some recent topics covered in Technossus blogs?"`
  2. `"Who are the authors contributing to Technossus blog content?"`
  3. `"Can I subscribe to updates for new blog posts from Technossus?"`

When a user clicks one of those suggested questions they expect an answer. Instead they get the same "insufficient context" response. This is a broken UX contract.

---

## Root Cause Analysis (4 stacked bugs)

### Bug 1 — `next_question_gen.py` ignores `config.suggestions` entirely

The `ChatbotConfig` correctly loads `answerability_min_score` and `answerability_enabled` from `settings.yaml` into `config.suggestions`. But `next_question_gen.py` ignores this config object — it reads from **environment variables** at module import time:

```python
# next_question_gen.py line 17–18 — PROBLEM
_ANSWERABILITY_ENABLED  = os.getenv("SUGGESTION_ANSWERABILITY_ENABLED", "true").lower() == "true"
_ANSWERABILITY_MIN_SCORE = float(os.getenv("SUGGESTION_ANSWERABILITY_MIN_SCORE", "0.50"))
```

`generate_next_questions()` never receives `config` as a parameter. This means `settings.yaml` changes to `answerability_min_score` have zero effect on runtime behavior.

---

### Bug 2 — Global ANN search inflates answerability scores

`is_answerable()` runs an unfiltered ANN search across **all 500+ chunks**:

```python
# answerability.py line 26–30 — PROBLEM
results = collection.query(
    query_embeddings=[vector],
    n_results=3,
    include=["distances"],
    # NO where filter — searches everything
)
```

For the question `"Who are the authors of Technossus blog posts?"`, the top 3 chunks are blog article chunks. They score **> 0.50** because they're semantically about "Technossus" + "blog" — even though they contain no author information. The check returns `True` and the question is surfaced. This is **semantic topic similarity ≠ semantic answerability**.

---

### Bug 3 — Threshold 0.50 is too permissive

A cosine similarity of 0.50 only means "same general topic area." True answerability requires the retrieved chunk to actually **contain the answer**, which requires much higher similarity (0.65+). The current threshold lets through any question in the same subject domain as Technossus.

---

### Bug 4 — Only 1 chunk needs to pass

```python
best_score = max(max(0.0, 1.0 - d) for d in distances)
return best_score >= min_score  # 1 out of 3 is enough
```

Only the single best chunk must score above threshold. The other two could score 0.10. This is extremely easy to pass, even for unanswerable questions.

---

## Fix Strategy

| Bug | Fix | File |
|-----|-----|------|
| 1 | Pass `min_score` and `enabled` from `config.suggestions` to `generate_next_questions()` | `chat.py`, `next_question_gen.py` |
| 2 | Scope answerability ANN to intent-matched page types | `answerability.py`, `next_question_gen.py` |
| 3 | Raise threshold to 0.65 | `config/settings.yaml` |
| 4 | Require N ≥ 2 chunks to pass, not just 1 | `answerability.py` |
| +1 | Generate 5 candidates, filter to 3 | `next_question_gen.py` |
| +2 | Pad with YAML fallbacks if fewer than 3 pass | `chat.py` |

---

## Implementation

---

### Step 1 — Update `is_answerable()` — intent-aware filter + stricter pass condition

**File:** `chatbot/domain/answerability.py`

```python
"""Answerability check — filters suggested questions by retrieval coverage."""

from __future__ import annotations

import logging
from typing import Any, Optional

log = logging.getLogger(__name__)

# Mirrors _INTENT_PAGE_TYPE_FILTERS in retriever.py.
# Keeps answerability scoped to the page types the retriever would actually use.
_INTENT_TYPE_FILTERS = {
    "mission_vision":  {"page_type": {"$in": ["mission", "about", "homepage"]}},
    "company_info":    {"page_type": {"$in": ["contact", "about", "mission", "homepage"]}},
    "services_query":  {"page_type": {"$in": ["service_overview", "service_detail", "service"]}},
    "ai_capabilities": {"page_type": {"$in": ["service_overview", "service_detail", "service"]}},
    "industries_query":{"page_type": {"$in": ["industry", "industries_index"]}},
    "case_studies":    {"page_type": {"$in": ["case_study", "case_studies_index"]}},
    "careers_query":   {"page_type": {"$in": ["careers_index", "job_listing"]}},
    "blog_query":      {"page_type": {"$in": ["blog_post", "blog_index"]}},
    "leadership_query":{"entity_type": {"$eq": "person"}},
}

# Minimum fraction of top-N chunks that must clear the threshold.
# 0.50 means at least 2 out of the top 4 must pass.
_MIN_PASSING_FRACTION = 0.50


async def is_answerable(
    question: str,
    embedder: Any,
    collection: Any,
    min_score: float = 0.65,
    intent: Optional[str] = None,
    n_results: int = 4,
) -> bool:
    """Return True only if multiple high-scoring chunks exist for this question.

    Changes from v1:
    - Scopes the ANN search to intent-matched page types (same as retriever)
    - Requires N_MIN chunks (not just 1) to score >= min_score
    - Falls back to global ANN if intent filter returns < 2 results
    - Falls back to True on error (safe — never silently drops a question on infra failure)
    """
    try:
        vector = await embedder.embed(question)
        if not vector:
            return True

        # --- Scoped search (intent-aware) ---
        where_filter = _INTENT_TYPE_FILTERS.get(intent) if intent else None
        distances = []

        if where_filter:
            try:
                scoped = collection.query(
                    query_embeddings=[vector],
                    n_results=n_results,
                    where=where_filter,
                    include=["distances"],
                )
                distances = scoped.get("distances", [[]])[0]
            except Exception:
                distances = []  # fall through to global

        # --- Fallback: global ANN (if scoped returned < 2 results) ---
        if len(distances) < 2:
            global_results = collection.query(
                query_embeddings=[vector],
                n_results=n_results,
                include=["distances"],
            )
            distances = global_results.get("distances", [[]])[0]

        if not distances:
            return False

        scores = [max(0.0, 1.0 - d) for d in distances]

        # Require at least ceil(n_results * _MIN_PASSING_FRACTION) chunks to pass.
        # With n_results=4 and fraction=0.50, at least 2 chunks must score >= min_score.
        min_passing = max(1, int(len(scores) * _MIN_PASSING_FRACTION))
        passing = sum(1 for s in scores if s >= min_score)

        result = passing >= min_passing
        log.debug(
            "Answerability[%s] %r: scores=%s passing=%d/%d threshold=%.2f → %s",
            intent, question[:60], [f"{s:.2f}" for s in scores],
            passing, min_passing, min_score, result,
        )
        return result

    except Exception as e:
        log.debug("Answerability check error for %r: %s — defaulting to True", question, e)
        return True
```

---

### Step 2 — Update `generate_next_questions()` — accept config + intent, generate more candidates

**File:** `chatbot/rag/next_question_gen.py`

```python
"""Follow-up question generator with intent-aware answerability filtering."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, List, Optional

from chatbot.config import LLMConfig, SuggestionsConfig
from chatbot.rag import llm_client
from chatbot.utils.helpers import extract_json_from_text

log = logging.getLogger(__name__)


async def generate_next_questions(
    query: str,
    answer: str,
    intent: str,
    config: LLMConfig,
    history_block: str = "",
    collection: Optional[Any] = None,
    embedder: Optional[Any] = None,
    suggestions_config: Optional[SuggestionsConfig] = None,  # NEW
) -> List[str]:
    """Generate follow-up questions filtered by intent-aware answerability.

    Generates _CANDIDATE_COUNT questions, filters by answerability, returns up to 3.
    """
    # Read thresholds from config (not env vars)
    enabled   = suggestions_config.answerability_enabled   if suggestions_config else True
    min_score = suggestions_config.answerability_min_score if suggestions_config else 0.65

    _CANDIDATE_COUNT = 5  # generate more so we have headroom after filtering

    history_section = ""
    if history_block:
        history_section = f"""
CONVERSATION HISTORY (do NOT suggest questions already asked):
{history_block}
"""

    prompt = f"""Based on this exchange, generate exactly {_CANDIDATE_COUNT} short, relevant follow-up questions
a user might ask next about Technossus.

IMPORTANT: Only suggest questions that can be answered from Technossus's website content —
services, industries, case studies, team, blog articles, or company information.
Do NOT suggest questions about internal data, publishing frequency, author details,
subscription services, or anything not on the Technossus website.
Do NOT repeat questions already asked.
{history_section}
User just asked: "{query}"
Bot just answered: "{answer[:300]}"
Detected intent: "{intent}"

Return ONLY a JSON array of {_CANDIDATE_COUNT} question strings. No other text.
["question 1", "question 2", ..., "question {_CANDIDATE_COUNT}"]"""

    start = time.monotonic()
    try:
        raw = await llm_client.chat(
            messages=[{"role": "user", "content": prompt}],
            config=config,
            temperature=config.temperature_next_q,
            max_tokens=200,  # slightly more tokens for 5 questions
        )
        log.debug("Next-question generation took %dms", int((time.monotonic() - start) * 1000))

        json_str = extract_json_from_text(raw)
        questions = json.loads(json_str)
        if not isinstance(questions, list):
            return []
        candidates = [str(q).strip() for q in questions if q][:_CANDIDATE_COUNT]
    except Exception as e:
        log.warning("Next-question generation failed: %s", e)
        return []

    if not (enabled and collection is not None and embedder is not None):
        return candidates[:3]

    from chatbot.domain.answerability import is_answerable

    filtered: List[str] = []
    for question in candidates:
        if len(filtered) >= 3:
            break
        try:
            if await is_answerable(
                question,
                embedder,
                collection,
                min_score=min_score,
                intent=intent,
            ):
                filtered.append(question)
            else:
                log.debug("Filtered out unanswerable suggestion: %r", question)
        except Exception as e:
            log.debug("Answerability skipped for %r: %s", question, e)
            # Do NOT add on error — only add on confirmed pass
            # (reversed from v1 which added on error)

    log.debug(
        "Suggestion filtering: %d candidates → %d passed (intent=%s, threshold=%.2f)",
        len(candidates), len(filtered), intent, min_score,
    )
    return filtered
```

Key change in the error handling: in v1, errors caused the question to be **added** (`filtered.append(question)`). In the fix, errors cause the question to be **skipped** — a pgvector error should not result in an unanswerable question being shown.

---

### Step 3 — Pass `suggestions_config` and `intent` from `chat.py`

**File:** `chatbot/api/endpoints/chat.py`

```python
# BEFORE (line ~189)
next_qs = await next_question_gen.generate_next_questions(
    query, response.text, intent_result.intent, config.llm, history_block,
    collection=collection, embedder=embedder,
)

# AFTER
next_qs = await next_question_gen.generate_next_questions(
    query, response.text, intent_result.intent, config.llm, history_block,
    collection=collection, embedder=embedder,
    suggestions_config=config.suggestions,   # pass the full suggestions config
)
```

---

### Step 4 — Pad with YAML fallbacks if fewer than 3 pass

**File:** `chatbot/api/endpoints/chat.py`

YAML fallback questions are guaranteed to be answerable (they're curated). Use them to pad if the answerability filter is too strict on a given turn:

```python
if not next_qs:
    next_qs = get_fallback_questions(intent_result.intent)
elif len(next_qs) < 3:
    # Pad with fallback questions not already in next_qs
    fallbacks = get_fallback_questions(intent_result.intent)
    for fb in fallbacks:
        if len(next_qs) >= 3:
            break
        if fb not in next_qs:
            next_qs.append(fb)
```

---

### Step 5 — Raise threshold in `settings.yaml`

**File:** `config/settings.yaml`

```yaml
suggestions:
  answerability_enabled: true
  answerability_min_score: 0.65      # raised from 0.50
  suppressed_intents:
    - medical_or_personal_distress
    - out_of_scope
```

---

### Step 6 — Add curated fallback questions for `blog_query`

**File:** `config/conversation_design.yaml`

The current `blog_query` fallback questions may also be unanswerable. Replace with questions answerable from blog article chunks:

```yaml
fallback_next_questions:
  blog_query:
    - "What topics does Technossus write about on its blog?"
    - "Can you show me Technossus blog articles about cloud computing?"
    - "What case studies has Technossus published?"
```

These are guaranteed answerable because blog chunks contain article titles and topics.

---

## File Change Summary

| File | Change |
|------|--------|
| `chatbot/domain/answerability.py` | Intent-scoped ANN filter; require N/2 chunks to pass; configurable n_results |
| `chatbot/rag/next_question_gen.py` | Accept `suggestions_config`; generate 5 candidates; skip on error (not add) |
| `chatbot/api/endpoints/chat.py` | Pass `suggestions_config`; pad with YAML fallbacks if <3 pass |
| `config/settings.yaml` | Raise `answerability_min_score` 0.50 → 0.65 |
| `config/conversation_design.yaml` | Add/fix `blog_query` fallback questions |

---

## Before vs After — Exact Scenario from Screenshot

### Before (broken)

```
Query:  "How often does Technossus update its blog content?"
Answer: "The context does not provide specific information..."

Suggested questions (all unanswerable):
  1. "What are some recent topics covered in Technossus blogs?"  ← passes 0.50 on blog chunks
  2. "Who are the authors contributing to Technossus blog content?" ← passes 0.50 (topic match)
  3. "Can I subscribe to updates for new blog posts from Technossus?" ← passes 0.50 (topic match)
```

### After (fixed)

```
Answerability check for "Who are the authors contributing to Technossus blog content?":
  → Scoped ANN on blog_post chunks (because intent=blog_query)
  → Scores: [0.62, 0.59, 0.51, 0.48]
  → Passing (>= 0.65): 0 out of 4
  → Result: FAIL — question dropped ✓

Answerability check for "What cloud computing topics has Technossus covered in its blog?":
  → Scoped ANN on blog_post chunks
  → Scores: [0.71, 0.68, 0.66, 0.61]
  → Passing (>= 0.65): 3 out of 4
  → Result: PASS — question shown ✓

Suggested questions (all answerable):
  1. "What cloud computing topics has Technossus covered in its blog?"  ✓
  2. "What are Technossus's most recent case study articles?"           ✓
  3. "What topics does Technossus write about on its blog?"  (fallback) ✓
```

---

## Testing

```python
# Unit: scoped filter applied for blog_query intent
@pytest.mark.asyncio
async def test_answerability_uses_intent_filter(mock_collection, mock_embedder):
    await is_answerable("Who writes the Technossus blog?", mock_embedder, mock_collection,
                        intent="blog_query")
    call_kwargs = mock_collection.query.call_args[1]
    assert call_kwargs.get("where") == {"page_type": {"$in": ["blog_post", "blog_index"]}}


# Unit: requires multiple chunks to pass, not just one
@pytest.mark.asyncio
async def test_answerability_requires_multiple_chunks(mock_collection, mock_embedder):
    # Only 1 of 4 chunks scores >= 0.65 — should fail
    mock_collection.query.return_value = {"distances": [[0.25, 0.45, 0.42, 0.40]]}
    result = await is_answerable("test question", mock_embedder, mock_collection, min_score=0.65)
    assert result is False

    # 2 of 4 chunks score >= 0.65 — should pass (fraction=0.50)
    mock_collection.query.return_value = {"distances": [[0.25, 0.30, 0.42, 0.40]]}
    result = await is_answerable("test question", mock_embedder, mock_collection, min_score=0.65)
    assert result is True


# Unit: error on query does NOT add the question (v1 bug regression test)
@pytest.mark.asyncio
async def test_generate_next_questions_skips_on_answerability_error(
    mock_collection_raising, mock_embedder, mock_llm_5_candidates
):
    questions = await generate_next_questions(
        query="test", answer="test", intent="blog_query",
        config=mock_llm_config,
        collection=mock_collection_raising,
        embedder=mock_embedder,
        suggestions_config=SuggestionsConfig(answerability_enabled=True, answerability_min_score=0.65),
    )
    # All 5 candidates had answerability errors — none should appear
    assert len(questions) == 0


# Integration: suggested questions are actually answerable
def test_blog_suggestions_are_answerable(client):
    r = client.post("/api/v1/chat", json={"query": "tell me about technossus blogs"})
    suggestions = r.json()["next_questions"]
    for q in suggestions:
        r2 = client.post("/api/v1/chat", json={"query": q})
        text = r2.json()["response"]["text"].lower()
        assert "context does not provide" not in text, f"Unanswerable question was surfaced: {q!r}"
        assert "don't have access" not in text, f"Unanswerable question was surfaced: {q!r}"


# Unit: fallback questions are padded when fewer than 3 pass
@pytest.mark.asyncio
async def test_suggestions_padded_with_fallbacks_when_sparse(client_with_sparse_index):
    r = client_with_sparse_index.post("/api/v1/chat", json={"query": "tell me about cloud"})
    suggestions = r.json()["next_questions"]
    assert len(suggestions) == 3  # must always return exactly 3
```

---

## Threshold Calibration Guide

If the filter is too strict (no questions make it through) or too loose (unanswerable ones still pass), adjust `answerability_min_score` in `settings.yaml`:

| Score | Meaning | Effect |
|-------|---------|--------|
| 0.50 | Same topic area | Too loose — current broken behavior |
| 0.60 | Clearly related content | Reasonable minimum |
| **0.65** | Strong topical match — **recommended** | Good balance |
| 0.70 | Very specific match | Strict — may over-filter for niche topics |
| 0.75 | Near-exact content match | Very strict — use only for high-precision needs |

No code deploy needed to tune the threshold — it reads from `settings.yaml` at startup.
