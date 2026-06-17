"""Follow-up question generator with intent-aware answerability filtering."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, List, Optional
import re 
import asyncio

from chatbot.config import LLMConfig, SuggestionsConfig
from chatbot.rag import llm_client
from chatbot.utils.helpers import extract_json_from_text

log = logging.getLogger(__name__)

_CANDIDATE_COUNT = 5  # generate more than needed so filtering has headroom

_GENERIC_PATTERNS = [
    "what services do you offer",
    "how can i get in touch",
    "tell me more",
    "view case studies",
    "talk to someone",
    "what can you help me with",
    "can i see case studies",
    "how can i contact",
]

# Phrases the LLM uses when the retrieved context didn't contain enough
# information to answer the question.  When the main answer is a deflection,
# the follow-up questions generated from it are equally unanswerable, so we
# return [] and let the caller fall back to curated fallback_next_questions.
_DEFLECTION_PATTERNS = [
    "does not provide specific",
    "does not include specific",
    "does not contain specific",
    "context does not",
    "context doesn't",
    "provided context does not",
    "provided context doesn't",
    "not in the provided context",
    "i recommend contacting",
    "i'd recommend contacting",
    "contact the technossus team",
    "contact our team directly",
    "for more detailed information.*contact",
    "for detailed insights.*contact",
    "reach out to.*team",
]

_DEFLECTION_RE = re.compile(
    "|".join(_DEFLECTION_PATTERNS), re.IGNORECASE | re.DOTALL
)


def _is_deflection_answer(answer: str) -> bool:
    """Return True if the answer signals that the context lacked sufficient information."""
    return bool(_DEFLECTION_RE.search(answer))


async def _generate_intent_fallback_questions(
    query: str, intent: str, config: LLMConfig
) -> List[str]:
    """Generate 3 follow-up questions from intent alone when the main answer was a deflection."""
    try:
        from chatbot.conversation.persona import _get_company_name
        company_name = _get_company_name()
    except Exception:
        company_name = "the company"

    prompt = (
        f'Generate 3 specific follow-up questions a user might ask about '
        f'"{intent.replace("_", " ")}" at {company_name}. '
        f'Questions should be concrete and answerable from a company knowledge base. '
        f'Return ONLY a JSON array: ["q1", "q2", "q3"]'
    )
    try:
        raw = await llm_client.chat(
            messages=[{"role": "user", "content": prompt}],
            config=config,
            temperature=0.5,
            max_tokens=120,
        )
        questions = json.loads(extract_json_from_text(raw))
        return [str(q).strip() for q in questions if q][:3]
    except Exception as e:
        log.debug("Intent fallback question generation failed: %s", e)
        return []


def _is_generic(question: str) -> bool:
    q = question.lower().strip()
    return any(p in q for p in _GENERIC_PATTERNS)


async def generate_next_questions(
    query: str,
    answer: str,
    intent: str,
    config: LLMConfig,
    history_block: str = "",
    collection: Optional[Any] = None,
    embedder: Optional[Any] = None,
    suggestions_config: Optional[SuggestionsConfig] = None,
    retrieved_chunks: Optional[List[dict]] = None,
) -> List[str]:
    """Generate follow-up questions filtered by intent-aware answerability.

    Generates _CANDIDATE_COUNT candidates, filters by answerability, returns up to 3.
    Thresholds come from suggestions_config (not env vars) so settings.yaml changes
    take effect without a code deploy.
    """
    # If the main answer was a deflection ("context does not include…"), questions
    # generated from it will also be unanswerable.  Retry with an intent-only prompt
    # that doesn't depend on the answer content before giving up.
    if _is_deflection_answer(answer):
        log.debug(
            "Main answer was a deflection — retrying with intent-only prompt (intent=%s)", intent
        )
        return await _generate_intent_fallback_questions(query, intent, config)

    enabled   = suggestions_config.answerability_enabled   if suggestions_config else True
    min_score = suggestions_config.answerability_min_score if suggestions_config else 0.65

    # Per-intent threshold override (lower threshold for specific drill-down intents)
    if suggestions_config and hasattr(suggestions_config, "intent_score_overrides"):
        min_score = suggestions_config.intent_score_overrides.get(intent, min_score)

    history_section = ""
    if history_block:
        history_section = f"""
CONVERSATION HISTORY (do NOT suggest questions already asked):
{history_block}
"""

    # Get company name dynamically from registry so prompt works for any crawled site.
    try:
        from chatbot.conversation.persona import _get_company_name
        company_name = _get_company_name()
    except Exception:
        company_name = "the company"

    # Build context_snippet from top-3 retrieved chunks (capped ~600 chars total)
    context_snippet = ""
    if retrieved_chunks:
        pieces = []
        for chunk in retrieved_chunks[:3]:
            text = chunk.get("document", chunk.get("text", "")).strip()
            if text:
                pieces.append(text[:200])
        if pieces:
            context_snippet = "\n\nSOURCE CONTENT USED IN THE ANSWER:\n" + "\n---\n".join(pieces)

    prompt = f"""You are generating follow-up questions for a website chatbot.

The user asked about: "{query}"
Detected intent: "{intent}"
Bot answered: "{answer[:500]}"
{context_snippet}
{history_section}
Generate exactly {_CANDIDATE_COUNT} specific, relevant follow-up questions that:
1. Drill deeper into the SPECIFIC topics, industries, services, or entities mentioned in the answer above.
2. Are directly answerable from the source content shown.
3. Are NOT generic company-level questions unless they naturally follow from this specific response.
4. Are NOT already asked (see conversation history above).
5. Vary in angle — some about details, some about related areas, some about next steps.

BAD examples (too generic): "What services do you offer?", "How can I get in touch?"
GOOD examples for an industries answer mentioning Healthcare and FinTech:
  "What specific solutions does {company_name} offer for healthcare organizations?"
  "How has {company_name} helped FinTech companies improve their systems?"
  "Are there case studies for the healthcare industry?"

Return ONLY a JSON array of {_CANDIDATE_COUNT} question strings. No other text.
["question 1", "question 2", "question 3", "question 4", "question 5"]"""

    start = time.monotonic()
    try:
        raw = await llm_client.chat(
            messages=[{"role": "user", "content": prompt}],
            config=config,
            temperature=config.temperature_next_q,
            max_tokens=200,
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

    # Strip generic questions before answerability filter
    candidates = [q for q in candidates if not _is_generic(q)]

    if not (enabled and collection is not None and embedder is not None):
        return candidates[:3]

    from chatbot.domain.answerability import is_answerable

    concurrency = max(1, int(getattr(suggestions_config, "answerability_concurrency", 4)))
    semaphore = asyncio.Semaphore(concurrency)

    async def _check(question: str) -> tuple[str, bool]:
        async with semaphore:
            try:
                passed = await is_answerable(
                    question,
                    embedder,
                    collection,
                    min_score=min_score,
                    intent=intent,
                )
                if not passed:
                    log.debug("Filtered out unanswerable suggestion: %r", question)
                return question, passed
            except Exception as e:
                log.debug("Answerability skipped for %r: %s — question dropped", question, e)
                return question, False

    filter_start = time.monotonic()
    results = await asyncio.gather(*(_check(question) for question in candidates))
    filtered = [question for question, passed in results if passed][:3]

    log.info(
        "Suggestion answerability filter: %d candidates -> %d passed in %dms "
        "intent=%s threshold=%.2f concurrency=%d",
        len(candidates), len(filtered), int((time.monotonic() - filter_start) * 1000),
        intent, min_score, concurrency,
    )
    log.debug(
        "Suggestion filtering: %d candidates → %d passed (intent=%s, threshold=%.2f)",
        len(candidates), len(filtered), intent, min_score,
    )
    return filtered
