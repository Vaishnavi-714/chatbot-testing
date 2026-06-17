"""Answer generator — supports Ollama, OpenAI, and Azure OpenAI via llm_client."""

from __future__ import annotations

import logging
import time

from chatbot.config import LLMConfig
from chatbot.conversation.persona import get_company_context, get_generation_rule, get_system_prompt
from chatbot.rag import llm_client

_COMPANY_CONTEXT_INTENTS = frozenset({"company_info", "contact_request"})

log = logging.getLogger(__name__)

# Intents where a formatted list is the natural answer shape
_LIST_INTENTS = frozenset({"blog_query", "case_studies"})


async def generate_guardrail_answer(
    query: str,
    intent: str,
    generation_rule: str,
    config: LLMConfig,
    history_block: str = "",
) -> str | None:
    """Generate a contextual guardrail response using the generation rule as the prompt.

    Returns None on failure so the caller falls back to the static YAML response.
    """
    history_section = f"\nConversation history:\n{history_block}\n" if history_block else ""

    system_prompt = get_system_prompt()
    prompt = f"""{system_prompt}

Rule for this type of message:
{generation_rule}
{history_section}
User message: "{query}"

Respond naturally and concisely (2–3 sentences max). Follow the rule above exactly.
Do NOT invent services or facts not present in the context. Do NOT use bullet points."""

    try:
        answer = await llm_client.chat(
            messages=[{"role": "user", "content": prompt}],
            config=config,
            temperature=0.7,
            max_tokens=150,
        )
        return answer.strip() if answer and answer.strip() else None
    except Exception as e:
        log.warning("Guardrail LLM generation failed for intent %s: %s", intent, e)
        return None


async def generate_answer(
    query: str,
    context: str,
    intent: str,
    config: LLMConfig,
    history_block: str = "",
) -> str:
    """Generate a grounded answer using retrieved context and conversation history."""
    system_prompt = get_system_prompt()

    generation_rule = get_generation_rule(intent)
    if generation_rule:
        system_prompt = f"{system_prompt}\n\nINTENT-SPECIFIC RULE:\n{generation_rule}"

    if intent in _LIST_INTENTS:
        system_prompt += "\nFor this query, a formatted list of titles is appropriate and preferred over prose."

    history_section = ""
    if history_block:
        history_section = f"\nCONVERSATION HISTORY (last turns):\n{history_block}\n"

    company_section = ""
    if intent in _COMPANY_CONTEXT_INTENTS:
        company_ctx = get_company_context()
        if company_ctx:
            company_section = f"\nVERIFIED COMPANY DATA (use for factual questions about address, phone, email, offices):\n{company_ctx}\n"

    prompt = f"""{system_prompt}
{history_section}{company_section}
RETRIEVED CONTEXT:
{context}

USER QUERY: {query}
DETECTED INTENT: {intent}

Provide a helpful, grounded answer that flows naturally from the conversation history.
Answer ONLY from the context above. If insufficient, say so and suggest contacting the team."""

    start = time.monotonic()
    try:
        answer = await llm_client.chat(
            messages=[{"role": "user", "content": prompt}],
            config=config,
            temperature=config.temperature_answer,
            max_tokens=config.max_tokens_answer,
            stop=config.stop_sequences,
        )
        log.debug("Answer generation took %dms", int((time.monotonic() - start) * 1000))
        return answer
    except Exception as e:
        log.error("Answer generation failed: %s", e)
        return ""
