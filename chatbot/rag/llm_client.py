"""Unified LLM client — dispatches to OpenAI or Azure OpenAI.

Controlled by LLM_PROVIDER env var (or config.llm.provider):
  openai  — OpenAI API (OPENAI_API_KEY + OPENAI_MODEL)
  azure   — Azure OpenAI (AZURE_OPENAI_API_KEY + AZURE_OPENAI_ENDPOINT + AZURE_OPENAI_DEPLOYMENT_NAME)
"""

from __future__ import annotations

import logging
from typing import List, Optional

from chatbot.config import LLMConfig

log = logging.getLogger(__name__)

_client_cache: dict = {}

# Without these, the OpenAI SDK's default (~10 minutes) applies, letting a
# slow/throttled Azure OpenAI endpoint hold a /chat request open far longer
# than this app's own latency budget — and pile up concurrent stuck requests
# during any provider-side slowdown.
_CLIENT_TIMEOUT_SECONDS = 30.0
_CLIENT_MAX_RETRIES = 2


async def chat(
    messages: List[dict],
    config: LLMConfig,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    stop: Optional[List[str]] = None,
) -> str:
    """Send messages to the configured LLM provider. Returns the assistant reply."""
    if config.provider.lower() == "openai":
        return await _call_openai(messages, config, temperature, max_tokens, stop)
    return await _call_azure(messages, config, temperature, max_tokens, stop)


async def _call_openai(
    messages: List[dict],
    config: LLMConfig,
    temperature: Optional[float],
    max_tokens: Optional[int],
    stop: Optional[List[str]],
) -> str:
    cache_key = f"openai:{config.openai_api_key}"
    if cache_key not in _client_cache:
        from openai import AsyncOpenAI
        _client_cache[cache_key] = AsyncOpenAI(
            api_key=config.openai_api_key,
            timeout=_CLIENT_TIMEOUT_SECONDS,
            max_retries=_CLIENT_MAX_RETRIES,
        )
    client = _client_cache[cache_key]
    kwargs: dict = {
        "model": config.openai_model,
        "messages": messages,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    if stop:
        kwargs["stop"] = stop
    response = await client.chat.completions.create(**kwargs)
    return response.choices[0].message.content.strip()


async def _call_azure(
    messages: List[dict],
    config: LLMConfig,
    temperature: Optional[float],
    max_tokens: Optional[int],
    stop: Optional[List[str]],
) -> str:
    cache_key = f"azure:{config.azure_openai_endpoint}:{config.azure_openai_api_key}"
    if cache_key not in _client_cache:
        from openai import AsyncAzureOpenAI
        _client_cache[cache_key] = AsyncAzureOpenAI(
            api_key=config.azure_openai_api_key,
            azure_endpoint=config.azure_openai_endpoint,
            api_version=config.azure_openai_api_version,
            timeout=_CLIENT_TIMEOUT_SECONDS,
            max_retries=_CLIENT_MAX_RETRIES,
        )
    client = _client_cache[cache_key]
    kwargs: dict = {
        "model": config.azure_openai_deployment_name,
        "messages": messages,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    if stop:
        kwargs["stop"] = stop
    response = await client.chat.completions.create(**kwargs)
    return response.choices[0].message.content.strip()
