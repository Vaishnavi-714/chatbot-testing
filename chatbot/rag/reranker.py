"""Cross-encoder reranker using sentence-transformers."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional

log = logging.getLogger(__name__)

_reranker_cache: Optional[object] = None

# Dedicated thread pool for CPU-bound PyTorch inference.
# Keeps reranker threads separate from the general I/O thread pool so a slow
# model load or inference burst does not starve other executor tasks.
_RERANKER_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="reranker")


def load_reranker(model_name: str):
    global _reranker_cache
    if _reranker_cache is not None:
        return _reranker_cache
    try:
        from sentence_transformers import CrossEncoder
        _reranker_cache = CrossEncoder(model_name)
        log.info(f"Loaded reranker: {model_name}")
        return _reranker_cache
    except Exception as e:
        log.warning(f"Failed to load reranker: {e}. Reranking disabled.")
        return None


async def rerank(query: str, chunks: List[dict], reranker, top_k: int = 5) -> List[dict]:
    """Re-score chunks with cross-encoder and return top_k by score.

    CrossEncoder.predict() runs synchronous PyTorch CPU inference which would
    block the event loop for 200–800 ms.  This coroutine offloads the call to a
    dedicated ThreadPoolExecutor so the event loop remains responsive to other
    concurrent requests throughout reranking.

    Drop-in replacement for the old synchronous ``rerank()`` — callers must
    now ``await`` the result.
    """
    if not reranker or not chunks:
        return chunks[:top_k]

    try:
        pairs = [(query, chunk["document"]) for chunk in chunks]
        loop = asyncio.get_running_loop()
        # run_in_executor schedules predict() on _RERANKER_EXECUTOR, yielding
        # control back to the event loop until the CPU-bound call completes.
        scores = await loop.run_in_executor(_RERANKER_EXECUTOR, reranker.predict, pairs)
        for i, chunk in enumerate(chunks):
            chunk["rerank_score"] = float(scores[i])
        ranked = sorted(chunks, key=lambda c: c.get("rerank_score", 0), reverse=True)
        return ranked[:top_k]
    except Exception as e:
        log.warning(f"Reranking failed: {e}. Returning top-{top_k} by retrieval score.")
        return sorted(chunks, key=lambda c: c.get("score", 0), reverse=True)[:top_k]
