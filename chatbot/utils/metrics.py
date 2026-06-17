"""Prometheus metrics definitions for the chatbot."""

from prometheus_client import Counter, Histogram

chatbot_requests_total = Counter(
    "chatbot_requests_total",
    "Total chat requests",
    ["intent", "pipeline", "status"],
)

chatbot_latency_seconds = Histogram(
    "chatbot_latency_seconds",
    "Chat request latency in seconds",
    ["pipeline"],
    buckets=[0.1, 0.25, 0.5, 1.0, 1.5, 2.5, 5.0, 10.0],
)

chatbot_retrieval_score = Histogram(
    "chatbot_retrieval_score",
    "Top retrieval score distribution",
    buckets=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0],
)

chatbot_intent_confidence = Histogram(
    "chatbot_intent_confidence",
    "Intent classification confidence",
    ["intent"],
    buckets=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0],
)

chatbot_session_turns_total = Histogram(
    "chatbot_session_turns_total",
    "Distribution of turns per session",
    buckets=[1, 2, 3, 5, 8, 13, 20],
)

chatbot_memory_hits_total = Counter(
    "chatbot_memory_hits_total",
    "Requests where conversation history was available",
)

chatbot_memory_latency_ms = Histogram(
    "chatbot_memory_latency_ms",
    "Memory load/save latency in milliseconds",
    ["backend"],
    buckets=[1, 5, 10, 25, 50, 100, 250],
)

llm_inference_seconds = Histogram(
    "llm_inference_seconds",
    "LLM inference time",
    ["model", "task"],
    buckets=[0.1, 0.25, 0.5, 1.0, 2.0, 5.0],
)

# ── Retrieval pipeline performance ─────────────────────────────────────────

pgvector_ann_latency_ms = Histogram(
    "pgvector_ann_latency_ms",
    "pgvector ANN (vector search) query latency in milliseconds",
    buckets=[5, 10, 25, 50, 100, 200, 400, 800],
)

retrieval_expansion_latency_ms = Histogram(
    "retrieval_expansion_latency_ms",
    "Context expansion phase latency in milliseconds (after N+1 → O(1) optimisation)",
    buckets=[1, 2, 5, 10, 25, 50, 100, 250],
)

retrieval_expansion_chunks_added = Histogram(
    "retrieval_expansion_chunks_added",
    "Number of extra chunks added by context expansion per request",
    buckets=[0, 1, 2, 5, 10, 20, 40],
)

retrieval_total_latency_ms = Histogram(
    "retrieval_total_latency_ms",
    "Total retrieval phase latency (embed + ANN + expand) in milliseconds",
    buckets=[10, 25, 50, 100, 200, 400, 800, 1500],
)
