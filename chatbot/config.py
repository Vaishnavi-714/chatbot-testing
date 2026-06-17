"""Chatbot configuration loader — reads settings.yaml with env var overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import yaml

# Auto-load .env from project root if present
try:
    from dotenv import load_dotenv
    _env_path = Path(__file__).parent.parent / ".env"
    if _env_path.exists():
        load_dotenv(_env_path, override=False)
except ImportError:
    pass


@dataclass
class VectorStoreConfig:
    type: str = "pgvector"
    dsn: str = ""  # Must be set via PGVECTOR_DSN env var or settings.yaml — do not hardcode credentials
    table_name: str = "chunks"
    embedding_dim: int = 1536
    top_k_retrieval: int = 20
    top_k_rerank: int = 5
    min_retrieval_score: float = 0.25  # matches settings.yaml — do not raise without updating both


@dataclass
class EmbeddingConfig:
    provider: str = "azure"                     # openai | azure
    model: str = "text-embedding-3-small"       # used by openai provider
    openai_api_key: str = ""
    azure_api_key: str = ""
    azure_endpoint: str = ""
    azure_deployment_name: str = "tss-website-chatbot-text-embedding-3-small"
    azure_api_version: str = "2024-02-01"
    batch_size: int = 32


@dataclass
class LLMConfig:
    provider: str = "azure"                    # openai | azure
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    azure_openai_api_key: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_deployment_name: str = ""
    azure_openai_api_version: str = "2024-02-01"
    temperature_answer: float = 0.3
    temperature_next_q: float = 0.5
    max_tokens_answer: int = 400
    max_tokens_next_q: int = 150
    stop_sequences: List[str] = field(default_factory=lambda: ["User:", "Human:"])


@dataclass
class RerankerConfig:
    model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    enabled: bool = True


@dataclass
class ChunkingConfig:
    max_chunk_tokens: int = 400
    overlap_tokens: int = 60
    min_chunk_tokens: int = 80


@dataclass
class GuardrailsConfig:
    confidence_threshold: float = 0.75
    retrieval_probe_confidence_threshold: float = 0.82
    retrieval_probe_timeout_ms: int = 450
    out_of_scope_intents: List[str] = field(default_factory=lambda: [
        "out_of_scope", "emotional_distress", "confused_input",
        "medical_or_personal_distress",
    ])
    max_input_length: int = 2000
    prompt_injection_patterns: List[str] = field(default_factory=lambda: [
        "ignore previous instructions", "ignore all previous",
        "disregard your instructions", "you are now", "act as if",
    ])


@dataclass
class SuggestionsConfig:
    count: int = 3
    answerability_enabled: bool = True
    answerability_min_score: float = 0.50
    answerability_concurrency: int = 4
    suppressed_intents: List[str] = field(default_factory=lambda: [
        "medical_or_personal_distress",
        "out_of_scope",
    ])
    intent_score_overrides: dict = field(default_factory=dict)


@dataclass
class MemoryConfig:
    enabled: bool = True
    max_turns: int = 5
    backend: str = "in_memory"
    redis_url: str = "redis://localhost:6379"
    session_ttl_seconds: int = 1800
    answer_storage_max_chars: int = 300


@dataclass
class CacheConfig:
    enabled: bool = True
    embedding_cache_size: int = 500
    response_cache_ttl: int = 300
    intent_cache_ttl_seconds: int = 60
    intent_similarity_threshold: float = 0.78


@dataclass
class ApiConfig:
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: List[str] = field(default_factory=lambda: ["*"])
    rate_limit_rpm: int = 60
    admin_token_env: str = "ADMIN_API_TOKEN"
    streaming_enabled: bool = True


@dataclass
class ChatbotConfig:
    vector_store: VectorStoreConfig = field(default_factory=VectorStoreConfig)
    embedding: EmbeddingConfig = field(default_factory=EmbeddingConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    reranker: RerankerConfig = field(default_factory=RerankerConfig)
    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)
    guardrails: GuardrailsConfig = field(default_factory=GuardrailsConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    cache: CacheConfig = field(default_factory=CacheConfig)
    suggestions: SuggestionsConfig = field(default_factory=SuggestionsConfig)
    api: ApiConfig = field(default_factory=ApiConfig)
    crawled_data_dir: str = "data/crawled"
    log_level: str = "INFO"
    environment: str = "development"


def _resolve_cors_origins(yaml_origins: List[str]) -> List[str]:
    """Return CORS origins from CORS_ORIGINS env var (comma-separated) or fall back to YAML value."""
    env_val = os.getenv("CORS_ORIGINS", "").strip()
    if env_val:
        return [o.strip() for o in env_val.split(",") if o.strip()]
    return yaml_origins


def load_config(config_path: Optional[str] = None) -> ChatbotConfig:
    root = Path(__file__).parent.parent
    path = Path(config_path) if config_path else root / "config" / "settings.yaml"

    raw: dict = {}
    if path.exists():
        with open(path) as f:
            data = yaml.safe_load(f) or {}
            raw = data

    cb = raw.get("chatbot", {})
    api_raw = raw.get("api", {})
    app_raw = raw.get("app", {})

    vs = cb.get("vector_store", {})
    emb = cb.get("embedding", {})
    llm = cb.get("llm", {})
    rer = cb.get("reranker", {})
    chk = cb.get("chunking", {})
    grd = cb.get("guardrails", {})
    mem = cb.get("memory", {})
    cache = cb.get("cache", {})
    sug = cb.get("suggestions", {})

    return ChatbotConfig(
        vector_store=VectorStoreConfig(
            type=vs.get("type", "pgvector"),
            dsn=os.getenv("PGVECTOR_DSN", vs.get("dsn", "")),
            table_name=os.getenv("PGVECTOR_TABLE", vs.get("table_name", "chunks")),
            embedding_dim=int(vs.get("embedding_dim", 1536)),
            top_k_retrieval=int(vs.get("top_k_retrieval", 20)),
            top_k_rerank=int(vs.get("top_k_rerank", 5)),
            min_retrieval_score=float(vs.get("min_retrieval_score", 0.60)),
        ),
        embedding=EmbeddingConfig(
            provider=os.getenv("EMBEDDING_PROVIDER", emb.get("provider", "azure")),
            model=os.getenv("EMBEDDING_MODEL", emb.get("model", "text-embedding-3-small")),
            openai_api_key=os.getenv("OPENAI_API_KEY", emb.get("openai_api_key", "")),
            azure_api_key=os.getenv("AZURE_OPENAI_API_KEY", emb.get("azure_api_key", "")),
            azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", emb.get("azure_endpoint", "")),
            azure_deployment_name=os.getenv("AZURE_EMBEDDING_DEPLOYMENT", emb.get("azure_deployment_name", "tss-website-chatbot-text-embedding-3-small")),
            azure_api_version=os.getenv("AZURE_OPENAI_API_VERSION", emb.get("azure_api_version", "2024-02-01")),
            batch_size=int(emb.get("batch_size", 32)),
        ),
        llm=LLMConfig(
            provider=os.getenv("LLM_PROVIDER", llm.get("provider", "azure")),
            openai_api_key=os.getenv("OPENAI_API_KEY", llm.get("openai_api_key", "")),
            openai_model=os.getenv("OPENAI_MODEL", llm.get("openai_model", "gpt-4o-mini")),
            azure_openai_api_key=os.getenv("AZURE_OPENAI_API_KEY", llm.get("azure_openai_api_key", "")),
            azure_openai_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", llm.get("azure_openai_endpoint", "")),
            azure_openai_deployment_name=os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", llm.get("azure_openai_deployment_name", "")),
            azure_openai_api_version=os.getenv("AZURE_OPENAI_API_VERSION", llm.get("azure_openai_api_version", "2024-02-01")),
            temperature_answer=float(llm.get("temperature_answer", 0.3)),
            temperature_next_q=float(llm.get("temperature_next_q", 0.5)),
            max_tokens_answer=int(llm.get("max_tokens_answer", 400)),
            max_tokens_next_q=int(llm.get("max_tokens_next_q", 150)),
            stop_sequences=llm.get("stop_sequences", ["User:", "Human:"]),
        ),
        reranker=RerankerConfig(
            model=os.getenv("RERANKER_MODEL", rer.get("model", "cross-encoder/ms-marco-MiniLM-L-6-v2")),
            enabled=os.getenv("RERANKER_ENABLED", str(rer.get("enabled", True))).lower() not in ("false", "0", "no"),
        ),
        chunking=ChunkingConfig(
            max_chunk_tokens=int(chk.get("max_chunk_tokens", 400)),
            overlap_tokens=int(chk.get("overlap_tokens", 60)),
            min_chunk_tokens=int(chk.get("min_chunk_tokens", 80)),
        ),
        guardrails=GuardrailsConfig(
            confidence_threshold=float(grd.get("confidence_threshold", 0.75)),
            retrieval_probe_confidence_threshold=float(
                grd.get("retrieval_probe_confidence_threshold", 0.82)
            ),
            retrieval_probe_timeout_ms=int(grd.get("retrieval_probe_timeout_ms", 450)),
            out_of_scope_intents=grd.get("out_of_scope_intents", [
                "out_of_scope", "emotional_distress", "confused_input", "medical_or_personal_distress",
            ]),
            max_input_length=int(grd.get("max_input_length", 2000)),
            prompt_injection_patterns=grd.get("prompt_injection_patterns", []),
        ),
        memory=MemoryConfig(
            enabled=bool(mem.get("enabled", True)),
            max_turns=int(mem.get("max_turns", 5)),
            backend=os.getenv("MEMORY_BACKEND", mem.get("backend", "in_memory")),
            redis_url=os.getenv("REDIS_URL", mem.get("redis_url", "redis://localhost:6379")),
            session_ttl_seconds=int(mem.get("session_ttl_seconds", 1800)),
            answer_storage_max_chars=int(mem.get("answer_storage_max_chars", 300)),
        ),
        cache=CacheConfig(
            enabled=bool(cache.get("enabled", True)),
            embedding_cache_size=int(cache.get("embedding_cache_size", 500)),
            response_cache_ttl=int(cache.get("response_cache_ttl", 300)),
            intent_cache_ttl_seconds=int(cache.get("intent_cache_ttl_seconds", 60)),
            intent_similarity_threshold=float(cache.get("intent_similarity_threshold", 0.78)),
        ),
        suggestions=SuggestionsConfig(
            count=int(sug.get("count", 3)),
            answerability_enabled=bool(sug.get("answerability_enabled", True)),
            answerability_min_score=float(sug.get("answerability_min_score", 0.50)),
            answerability_concurrency=int(sug.get("answerability_concurrency", 4)),
            suppressed_intents=sug.get("suppressed_intents", [
                "medical_or_personal_distress", "out_of_scope",
            ]),
            intent_score_overrides={
                k: float(v) for k, v in sug.get("intent_score_overrides", {}).items()
            },
        ),
        api=ApiConfig(
            host=os.getenv("API_HOST", "0.0.0.0"),
            port=int(os.getenv("API_PORT", api_raw.get("port", 8000))),
            cors_origins=_resolve_cors_origins(api_raw.get("cors_origins", ["*"])),
            rate_limit_rpm=int(api_raw.get("rate_limit_rpm", 60)),
            admin_token_env=api_raw.get("admin_token_env", "ADMIN_API_TOKEN"),
        ),
        crawled_data_dir=os.getenv("CRAWLER_OUTPUT_DIR", "data/crawled"),
        log_level=os.getenv("APP_LOG_LEVEL", app_raw.get("log_level", "INFO")),
        environment=os.getenv("APP_ENVIRONMENT", app_raw.get("environment", "development")),
    )
