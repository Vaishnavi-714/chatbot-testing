"""OpenAI / Azure OpenAI embedding wrapper with batching and L2 normalization."""

from __future__ import annotations

import logging
import math
from typing import List, Optional

from cachetools import LRUCache

from chatbot.config import EmbeddingConfig

log = logging.getLogger(__name__)

# Bounds the embedding cache so a long-running worker process doesn't grow
# RSS forever as users send distinct query strings. LRU (not TTL) since
# embeddings for a given text never go stale — only the count needs capping.
_DEFAULT_CACHE_MAXSIZE = 10000

# Without these, the OpenAI SDK's default (~10 minutes) applies, letting a
# slow/throttled Azure OpenAI endpoint hold a request open far longer than
# this app's own request budget.
_CLIENT_TIMEOUT_SECONDS = 30.0
_CLIENT_MAX_RETRIES = 2


class Embedder:
    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self._cache: "LRUCache[str, List[float]]" = LRUCache(maxsize=_DEFAULT_CACHE_MAXSIZE)
        self._client = None

    def _get_client(self):
        """Lazy-init the async OpenAI client (constructor is sync, reuse across calls)."""
        if self._client is None:
            if self.config.provider == "azure":
                from openai import AsyncAzureOpenAI
                self._client = AsyncAzureOpenAI(
                    api_key=self.config.azure_api_key,
                    azure_endpoint=self.config.azure_endpoint,
                    api_version=self.config.azure_api_version,
                    timeout=_CLIENT_TIMEOUT_SECONDS,
                    max_retries=_CLIENT_MAX_RETRIES,
                )
            else:
                from openai import AsyncOpenAI
                self._client = AsyncOpenAI(
                    api_key=self.config.openai_api_key,
                    timeout=_CLIENT_TIMEOUT_SECONDS,
                    max_retries=_CLIENT_MAX_RETRIES,
                )
        return self._client

    async def embed(self, text: str) -> Optional[List[float]]:
        if text in self._cache:
            return self._cache[text]
        results = await self.embed_batch([text])
        if results:
            self._cache[text] = results[0]
            return results[0]
        return None

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        all_embeddings: List[List[float]] = []
        for i in range(0, len(texts), self.config.batch_size):
            batch = texts[i: i + self.config.batch_size]
            if self.config.provider == "azure":
                embeddings = await self._call_azure(batch)
            else:
                embeddings = await self._call_openai(batch)
            all_embeddings.extend(embeddings)
        return all_embeddings

    async def _call_openai(self, texts: List[str]) -> List[List[float]]:
        try:
            client = self._get_client()
            response = await client.embeddings.create(model=self.config.model, input=texts)
            ordered = sorted(response.data, key=lambda x: x.index)
            return [_l2_normalize(item.embedding) for item in ordered]
        except Exception as e:
            log.error(f"OpenAI embedding failed: {e}")
            return [[] for _ in texts]

    async def _call_azure(self, texts: List[str]) -> List[List[float]]:
        try:
            client = self._get_client()
            response = await client.embeddings.create(
                model=self.config.azure_deployment_name,
                input=texts,
            )
            ordered = sorted(response.data, key=lambda x: x.index)
            return [_l2_normalize(item.embedding) for item in ordered]
        except Exception as e:
            log.error(f"Azure OpenAI embedding failed: {e}")
            return [[] for _ in texts]


def _l2_normalize(vector: List[float]) -> List[float]:
    if not vector:
        return vector
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        return vector
    return [x / norm for x in vector]
