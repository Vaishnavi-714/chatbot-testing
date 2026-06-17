"""Main chat endpoint — orchestrates the full RAG pipeline with session memory."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid

from fastapi import APIRouter, Depends, Request

from chatbot.api.dependencies import get_collection, get_config, get_embedder, get_memory_manager, get_reranker
from chatbot.config import ChatbotConfig
from chatbot.conversation import formatter, guardrails
from chatbot.conversation.persona import get_consultation_cta
from chatbot.conversation.guardrails import DYNAMIC_GUARDRAIL_INTENTS
from chatbot.conversation.response_playbook import (
    get_contextual_chips,
    get_fallback_questions,
    get_generation_rule,
    get_playbook_response,
)
from chatbot.memory.history_formatter import format_history
from chatbot.memory.memory_manager import MemoryManager
from chatbot.models.chat import BotResponse, ChatRequest, ChatResponse, SessionHistoryResponse
from chatbot.rag import answer_generator, intent_classifier, next_question_gen, retriever, reranker as reranker_module
from chatbot.rag.query_router import get_route
from chatbot.utils.helpers import assemble_context, build_greeting_opener, sanitize_query
from chatbot.utils.metrics import (
    chatbot_intent_confidence,
    chatbot_latency_seconds,
    chatbot_memory_hits_total,
    chatbot_requests_total,
)

router = APIRouter()
log = logging.getLogger(__name__)


def _dedup_against_chips(questions: list, chips: list) -> list:
    """Remove questions that are identical (case-insensitive) to any chip label."""
    chip_set = {c.lower().strip() for c in chips}
    return [q for q in questions if q.lower().strip() not in chip_set]


async def _filter_answerable(
    questions: list,
    embedder,
    collection,
    intent: str,
    suggestions_config,
) -> list:
    """Run answerability check on each question; return only those that pass."""
    if not (getattr(suggestions_config, "answerability_enabled", True)
            and collection is not None and embedder is not None):
        return questions

    from chatbot.domain.answerability import is_answerable
    min_score = getattr(suggestions_config, "answerability_min_score", 0.65)
    overrides = getattr(suggestions_config, "intent_score_overrides", {})
    min_score = overrides.get(intent, min_score)
    concurrency = max(1, int(getattr(suggestions_config, "answerability_concurrency", 4)))
    semaphore = asyncio.Semaphore(concurrency)

    async def _check(q: str) -> tuple[str, bool]:
        async with semaphore:
            try:
                passed = await is_answerable(q, embedder, collection, min_score=min_score, intent=intent)
                return q, passed
            except Exception:
                return q, False  # conservative — drop on error

    start = time.monotonic()
    results = await asyncio.gather(*(_check(q) for q in questions))
    filtered = [q for q, passed in results if passed]
    log.info(
        "Answerability filter: %d candidates -> %d passed in %dms intent=%s concurrency=%d",
        len(questions), len(filtered), int((time.monotonic() - start) * 1000),
        intent, concurrency,
    )
    return filtered


async def _get_answerable_fallbacks(
    intent: str,
    embedder,
    collection,
    suggestions_config,
    cache: dict[tuple[str, tuple[str, ...]], list],
) -> list:
    raw_fallbacks = get_fallback_questions(intent)
    cache_key = (intent, tuple(raw_fallbacks))
    if cache_key in cache:
        log.info("Answerability fallback cache hit: intent=%s count=%d", intent, len(cache[cache_key]))
        return list(cache[cache_key])

    checked = await _filter_answerable(
        raw_fallbacks, embedder, collection,
        intent, suggestions_config,
    )
    cache[cache_key] = checked
    return list(checked)


async def _run_retrieval_probe(
    query: str,
    collection,
    embedder,
    config: ChatbotConfig,
    intent: str,
) -> tuple[list, float]:
    timeout_seconds = max(0.05, config.guardrails.retrieval_probe_timeout_ms / 1000)
    try:
        # Retrieval probes are rescue attempts for ambiguous guardrails, so they
        # must not be allowed to dominate the endpoint latency budget.
        chunks = await asyncio.wait_for(
            retriever.retrieve(
                query, collection, embedder, config.vector_store,
                intent=intent,
            ),
            timeout=timeout_seconds,
        )
        best_score = max((c.get("score", 0) for c in chunks), default=0)
        return chunks, best_score
    except asyncio.TimeoutError:
        log.info(
            "Retrieval probe timed out after %dms intent=%s query=%r",
            config.guardrails.retrieval_probe_timeout_ms, intent, query[:80],
        )
    except Exception as exc:
        log.warning("Retrieval probe failed: %s — guardrail kept", exc)
    return [], 0.0

# Intents whose guardrail routing may be overridden by a successful retrieval probe.
# Hard-safety intents (medical, distress) are intentionally excluded.
_RETRIEVAL_BEFORE_GUARDRAIL_INTENTS = frozenset({"out_of_scope", "confused_input"})


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request_body: ChatRequest,
    request: Request,
    config: ChatbotConfig = Depends(get_config),
    memory_manager: MemoryManager = Depends(get_memory_manager),
    collection=Depends(get_collection),
    embedder=Depends(get_embedder),
    reranker=Depends(get_reranker),
):
    try:
        start_time = time.monotonic()
        session_id = request_body.session_id or str(uuid.uuid4())

        query = sanitize_query(
            request_body.query,
            config.guardrails.prompt_injection_patterns,
            config.guardrails.max_input_length,
        )

        history = await memory_manager.load_history(session_id)
        history_block = format_history(history)
        history_turns_used = len(history)
        if history_turns_used > 0:
            chatbot_memory_hits_total.inc()

        intent_result = await intent_classifier.classify_intent(
            query,
            config.llm,
            history_block,
            embedder=embedder,
            similarity_threshold=config.cache.intent_similarity_threshold,
            cache_ttl_seconds=(
                config.cache.intent_cache_ttl_seconds
                if getattr(config.cache, "enabled", True)
                else 0
            ),
        )
        chatbot_intent_confidence.labels(intent=intent_result.intent).observe(intent_result.confidence)

        route = get_route(intent_result.intent, intent_result.confidence, config.guardrails.confidence_threshold)

        log.info(
            "INTENT_CLASSIFIED: query=%r intent=%s confidence=%.2f route=%s",
            query[:80], intent_result.intent, intent_result.confidence, route,
        )

        # pipeline tracks the final decision for metrics/logging; starts as route
        pipeline = route

        # ── Retrieval-first safety net ────────────────────────────────────────────
        # For hard out_of_scope / confused_input guardrails AND all soft
        # (low-confidence) guardrails: probe pgvector before returning a static
        # "I don't know" response. If relevant content exists, re-route to RAG.
        _preloaded_chunks: list | None = None
        _guardrail_probe_confidence = config.guardrails.retrieval_probe_confidence_threshold
        _should_probe = route == "guardrail_low_confidence" or (
            route == "guardrail"
            and intent_result.intent in _RETRIEVAL_BEFORE_GUARDRAIL_INTENTS
            and intent_result.confidence < _guardrail_probe_confidence
        )

        if _should_probe:
            probe_chunks, probe_best = await _run_retrieval_probe(
                query, collection, embedder, config, intent_result.intent
            )
            if probe_best >= config.vector_store.min_retrieval_score:
                log.info(
                    "RETRIEVAL_OVERRIDE: intent=%s best_score=%.3f >= threshold=%.3f "
                    "— re-routing to RAG (query=%r)",
                    intent_result.intent, probe_best,
                    config.vector_store.min_retrieval_score, query[:80],
                )
                route = "rag"
                pipeline = "retrieval_override"
                _preloaded_chunks = probe_chunks
            else:
                log.info(
                    "RETRIEVAL_FALLBACK: intent=%s best_score=%.3f < threshold=%.3f "
                    "— guardrail kept (query=%r)",
                    intent_result.intent, probe_best,
                    config.vector_store.min_retrieval_score, query[:80],
                )
                route = "guardrail"
                pipeline = "guardrail"
        elif route == "guardrail" and intent_result.intent in _RETRIEVAL_BEFORE_GUARDRAIL_INTENTS:
            log.info(
                "Retrieval probe skipped: high-confidence guardrail intent=%s confidence=%.3f "
                "threshold=%.3f query=%r",
                intent_result.intent, intent_result.confidence,
                _guardrail_probe_confidence, query[:80],
            )
        # ─────────────────────────────────────────────────────────────────────────

        # ── Suggestion intent + suppression — computed here so RAG paths can use
        # them inside asyncio.gather() without re-deriving after the routing block.
        # _suggestion_intent only depends on pipeline=="retrieval_override" which is
        # set exclusively in the probe section above and never changes afterward.
        _suggestion_intent = (
            "general_help"
            if pipeline == "retrieval_override"
            else intent_result.intent
        )
        suppressed = set(config.suggestions.suppressed_intents)
        _is_suppressed = _suggestion_intent in suppressed

        response = None
        _ranked_chunks: list = []
        # Prefetched questions from parallel execution (set by RAG / consultation paths).
        # None means the non-parallel path was taken; the common block will generate them.
        _prefetched_qs: list | None = None
        _answerable_fallback_cache: dict[tuple[str, tuple[str, ...]], list] = {}

        if route == "playbook":
            if intent_result.intent == "greeting":
                opener = build_greeting_opener(query, request_body.timezone, request_body.city)
                static = get_playbook_response("greeting")
                clean_text = static.text.replace("Hello! ", "").replace("Hi! ", "").replace("Hey! ", "")
                response = BotResponse(
                    text=f"{opener} I'm Techno-AI. {clean_text}",
                    links=static.links,
                    quick_reply_chips=static.quick_reply_chips,
                )
            else:
                response = get_playbook_response(intent_result.intent)

        elif route == "guardrail":
            dynamic_text = None

            if intent_result.intent in DYNAMIC_GUARDRAIL_INTENTS:
                generation_rule = get_generation_rule(intent_result.intent)
                if generation_rule:
                    dynamic_text = await answer_generator.generate_guardrail_answer(
                        query=query,
                        intent=intent_result.intent,
                        generation_rule=generation_rule,
                        config=config.llm,
                        history_block=history_block,
                    )

            if dynamic_text:
                static = guardrails.get_response(intent_result.intent)
                response = BotResponse(
                    text=dynamic_text,
                    links=static.links,
                    quick_reply_chips=static.quick_reply_chips,
                )
            else:
                response = guardrails.get_response(intent_result.intent)

        elif route == "empathy_flow":
            response = guardrails.get_response("frustration_or_negative_feedback")
            pipeline = "guardrail"

        elif route == "consultation_flow":
            chunks = await retriever.retrieve(
                query, collection, embedder, config.vector_store,
                intent=intent_result.intent,
            )
            best_score = max((c.get("score", 0) for c in chunks), default=0)

            if chunks and best_score >= config.vector_store.min_retrieval_score * 0.6:
                # rerank() is now async — offloads CPU-bound PyTorch to thread pool
                ranked = await reranker_module.rerank(query, chunks, reranker, config.vector_store.top_k_rerank)
                _ranked_chunks = ranked
                context = assemble_context(ranked)

                # ── C01: parallel answer + question generation ────────────────
                if not _is_suppressed:
                    answer, _prefetched_qs = await asyncio.gather(
                        answer_generator.generate_answer(
                            query, context, intent_result.intent, config.llm, history_block,
                        ),
                        next_question_gen.generate_next_questions(
                            query, "", _suggestion_intent, config.llm, history_block,
                            collection=collection, embedder=embedder,
                            suggestions_config=config.suggestions,
                            retrieved_chunks=ranked,
                        ),
                    )
                else:
                    answer = await answer_generator.generate_answer(
                        query, context, intent_result.intent, config.llm, history_block,
                    )
                # ─────────────────────────────────────────────────────────────

                if answer:
                    cta = get_consultation_cta()
                    if cta not in answer:
                        answer = f"{answer}\n\n{cta}"
                    chunk_links = formatter.extract_links_from_chunks(ranked, intent_result.intent)
                    chips = ["Tell me about your services", "View Case Studies", "Contact Us"]
                    clean_answer, links = formatter.postprocess_response(answer, chunk_links)
                    response = BotResponse(text=clean_answer, links=links, quick_reply_chips=chips)
                    pipeline = "consultation_rag"
                else:
                    response = get_playbook_response("high_intent_business_consultation")
                    pipeline = "playbook"
                    _prefetched_qs = None  # discard — playbook path, no RAG answer
            else:
                response = get_playbook_response("high_intent_business_consultation")
                pipeline = "playbook"

        else:  # RAG
            if _preloaded_chunks is not None:
                chunks = _preloaded_chunks   # reuse probe results — no second embed call
            else:
                chunks = await retriever.retrieve(
                    query, collection, embedder, config.vector_store,
                    intent=intent_result.intent,
                )

            high_threshold = config.vector_store.min_retrieval_score
            low_threshold  = config.vector_store.min_retrieval_score * 0.6
            best_score = max((c.get("score", 0) for c in chunks), default=0)

            log.info(
                "RETRIEVAL_RESULT: query=%r intent=%s chunks=%d best_score=%.3f pipeline=%s",
                query[:80], intent_result.intent, len(chunks), best_score, pipeline,
            )

            # For intents that return a complete enumerable set (e.g. all leadership members),
            # pass every retrieved chunk through reranking rather than capping at top_k_rerank.
            # This prevents the reranker from silently discarding valid members of a list.
            _ENUMERATE_ALL_INTENTS = {"leadership_query"}
            rerank_top_k = (
                len(chunks)
                if intent_result.intent in _ENUMERATE_ALL_INTENTS
                else config.vector_store.top_k_rerank
            )

            # When the route was overridden from a guardrail intent (e.g. out_of_scope),
            # use "general_help" for answer generation so no guardrail generation rule
            # (which would instruct the LLM to redirect the user) is applied to the prompt.
            _answer_intent = (
                "general_help"
                if pipeline == "retrieval_override"
                else intent_result.intent
            )

            if not chunks or best_score < low_threshold:
                response = guardrails.get_response("low_retrieval")
                pipeline = "guardrail"

            elif best_score < high_threshold:
                # rerank() is now async — offloads CPU-bound PyTorch to thread pool
                ranked = await reranker_module.rerank(query, chunks, reranker, rerank_top_k)
                _ranked_chunks = ranked
                context = assemble_context(ranked)

                # ── C01: parallel answer + question generation ────────────────
                if not _is_suppressed:
                    answer, _prefetched_qs = await asyncio.gather(
                        answer_generator.generate_answer(
                            query, context, _answer_intent, config.llm, history_block,
                        ),
                        next_question_gen.generate_next_questions(
                            query, "", _suggestion_intent, config.llm, history_block,
                            collection=collection, embedder=embedder,
                            suggestions_config=config.suggestions,
                            retrieved_chunks=ranked,
                        ),
                    )
                else:
                    answer = await answer_generator.generate_answer(
                        query, context, _answer_intent, config.llm, history_block,
                    )
                # ─────────────────────────────────────────────────────────────

                if not answer:
                    response = guardrails.get_response("low_retrieval")
                    pipeline = "guardrail"
                    _prefetched_qs = None  # discard — guardrail response, different context
                else:
                    answer += "\n\nIf you need more details, feel free to reach out to our team directly."
                    chunk_links = formatter.extract_links_from_chunks(ranked, _answer_intent)
                    chips = get_contextual_chips(_answer_intent)
                    clean_answer, links = formatter.postprocess_response(answer, chunk_links)
                    response = BotResponse(text=clean_answer, links=links, quick_reply_chips=chips)
                    pipeline = "rag_low_confidence"

            else:
                # rerank() is now async — offloads CPU-bound PyTorch to thread pool
                ranked = await reranker_module.rerank(query, chunks, reranker, rerank_top_k)
                _ranked_chunks = ranked
                context = assemble_context(ranked)

                # ── C01: parallel answer + question generation ────────────────
                if not _is_suppressed:
                    answer, _prefetched_qs = await asyncio.gather(
                        answer_generator.generate_answer(
                            query, context, _answer_intent, config.llm, history_block,
                        ),
                        next_question_gen.generate_next_questions(
                            query, "", _suggestion_intent, config.llm, history_block,
                            collection=collection, embedder=embedder,
                            suggestions_config=config.suggestions,
                            retrieved_chunks=ranked,
                        ),
                    )
                else:
                    answer = await answer_generator.generate_answer(
                        query, context, _answer_intent, config.llm, history_block,
                    )
                # ─────────────────────────────────────────────────────────────

                if not answer:
                    response = guardrails.get_response("hallucination_risk")
                    pipeline = "guardrail"
                    _prefetched_qs = None  # discard — guardrail response, different context
                else:
                    chunk_links = formatter.extract_links_from_chunks(ranked, _answer_intent)
                    chips = get_contextual_chips(_answer_intent)
                    clean_answer, links = formatter.postprocess_response(answer, chunk_links)
                    response = BotResponse(text=clean_answer, links=links, quick_reply_chips=chips)

        log.info(
            "ANSWER_SOURCE: query=%r pipeline=%s answer_chars=%d",
            query[:80], pipeline, len(response.text) if response else 0,
        )

        # ── Next-question suggestions ─────────────────────────────────────────────
        # RAG and consultation paths pre-generate questions in parallel with the
        # answer.  All other paths (playbook, guardrail, empathy) generate them
        # here sequentially.  Both branches apply the same dedup + fallback logic.
        if _is_suppressed:
            next_qs = []
        elif _prefetched_qs is not None:
            # Questions already generated concurrently with the answer — no extra LLM call
            next_qs = _prefetched_qs
            if not next_qs:
                next_qs = await _get_answerable_fallbacks(
                    _suggestion_intent, embedder, collection,
                    config.suggestions, _answerable_fallback_cache,
                )
            elif len(next_qs) < 3:
                checked = await _get_answerable_fallbacks(
                    _suggestion_intent, embedder, collection,
                    config.suggestions, _answerable_fallback_cache,
                )
                for fb in checked:
                    if len(next_qs) >= 3:
                        break
                    if fb not in next_qs:
                        next_qs.append(fb)
        else:
            # Sequential path for non-RAG routes (playbook, guardrail, etc.)
            try:
                next_qs = await next_question_gen.generate_next_questions(
                    query, response.text, _suggestion_intent, config.llm, history_block,
                    collection=collection, embedder=embedder,
                    suggestions_config=config.suggestions,
                    retrieved_chunks=_ranked_chunks or None,
                )
            except Exception:
                next_qs = []

            if not next_qs:
                next_qs = await _get_answerable_fallbacks(
                    _suggestion_intent, embedder, collection,
                    config.suggestions, _answerable_fallback_cache,
                )
            elif len(next_qs) < 3:
                checked = await _get_answerable_fallbacks(
                    _suggestion_intent, embedder, collection,
                    config.suggestions, _answerable_fallback_cache,
                )
                for fb in checked:
                    if len(next_qs) >= 3:
                        break
                    if fb not in next_qs:
                        next_qs.append(fb)

        next_qs = _dedup_against_chips(next_qs, response.quick_reply_chips)

        turn_index = await memory_manager.save_turn(
            session_id=session_id,
            user_query=query,
            assistant_answer=response.text,
            intent=intent_result.intent,
            pipeline=pipeline,
        )

        latency_ms = int((time.monotonic() - start_time) * 1000)
        chatbot_latency_seconds.labels(pipeline=pipeline).observe(latency_ms / 1000)
        chatbot_requests_total.labels(intent=intent_result.intent, pipeline=pipeline, status="success").inc()

        return formatter.build_chat_response(
            session_id=session_id,
            response=response,
            next_questions=next_qs,
            intent=intent_result.intent,
            confidence=intent_result.confidence,
            pipeline=pipeline,
            latency_ms=latency_ms,
            turn_index=turn_index,
            history_turns_used=history_turns_used,
        )
    except Exception as exc:
        latency_ms = int((time.monotonic() - start_time) * 1000)
        log.exception("Unhandled error in /chat endpoint: %s", exc)
        chatbot_requests_total.labels(intent="error", pipeline="error_fallback", status="error").inc()
        return formatter.build_chat_response(
            session_id=session_id,
            response=guardrails.get_response("low_retrieval"),
            next_questions=[],
            intent="error",
            confidence=0.0,
            pipeline="error_fallback",
            latency_ms=latency_ms,
            turn_index=0,
            history_turns_used=0,
        )


@router.get("/session/{session_id}/history", response_model=SessionHistoryResponse)
async def get_session_history(
    session_id: str,
    memory_manager: MemoryManager = Depends(get_memory_manager),
):
    history = await memory_manager.load_history(session_id)
    return SessionHistoryResponse(
        session_id=session_id,
        turns=[t.model_dump(mode="json") for t in history],
        total_turns=len(history),
    )


@router.delete("/session/{session_id}")
async def delete_session(
    session_id: str,
    memory_manager: MemoryManager = Depends(get_memory_manager),
):
    await memory_manager.clear_session(session_id)
    return {"status": "ok", "session_id": session_id}
