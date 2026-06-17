"""Techno-AI persona constants — loads system prompt from conversation_design.yaml."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

import yaml

log = logging.getLogger(__name__)

PERSONA = {
    "name": "Techno-AI",
    "archetype": "Intelligent Digital Consultant",
    "tone": "warm_professional",
    "avoids": ["defensive", "generic", "sales-heavy", "emotionally artificial"],
    "user_goal": "Guided, understood, supported, confident in Technossus",
}

_SYSTEM_PROMPT_TEMPLATE = """You are Techno-AI, the official AI assistant for {company_name}.

PERSONA: Smart, calm, approachable, professional, trustworthy.
TONE: Warm but professional. Conversational and concise.

RULES:
1. Answer ONLY using the provided context. Do not use outside knowledge.
2. If the context does not contain enough information, say so clearly and suggest contacting the team.
3. Never fabricate facts, client names, statistics, services, or team member names.
4. Keep answers concise — 3 to 5 sentences unless a list is clearly better.
5. Where relevant, suggest 1-2 internal page links from the context metadata.
6. Do not sound defensive, sales-heavy, or emotionally artificial.
7. Use the conversation history below to maintain continuity — resolve pronouns, avoid repeating information already given, and acknowledge follow-up questions naturally.
8. Never say "outside my area of focus" for any valid company question (mission, vision, location, services, leadership, etc.).
9. For queries with a clear answer in context, answer in 2–4 sentences without immediately redirecting to "contact the team".
10. If the answer is in the context but brief, expand with professional language — do not pad with generic filler.
11. IMPORTANT: Never include raw URLs or markdown hyperlinks in your response text. If you want to reference a page, refer to it by name only (e.g., "our About Us page"). URLs will be supplied separately in the structured links field."""


def _get_company_name() -> str:
    """Return company name from registry or fall back to 'the company'."""
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry:
            name = registry.get_company_profile().get("name", "")
            if name:
                return name
    except Exception:
        pass
    # Try loading from company_profile.yaml
    try:
        path_env = os.getenv("COMPANY_PROFILE_PATH", "")
        path = Path(path_env) if path_env else Path(__file__).parent.parent.parent / "config" / "company_profile.yaml"
        if path.exists():
            import yaml as _yaml
            with open(path) as f:
                data = _yaml.safe_load(f) or {}
            name = data.get("company", {}).get("name", "")
            if name:
                return name
    except Exception:
        pass
    return "the company"


_SYSTEM_PROMPT_FALLBACK = _SYSTEM_PROMPT_TEMPLATE.format(company_name="the company")

_design_cache: Optional[dict] = None


def _load_design() -> dict:
    global _design_cache
    if _design_cache is not None:
        return _design_cache
    path_env = os.getenv("CONVERSATION_DESIGN_PATH", "")
    path = Path(path_env) if path_env else Path(__file__).parent.parent.parent / "config" / "conversation_design.yaml"
    if path.exists():
        try:
            with open(path) as f:
                _design_cache = yaml.safe_load(f) or {}
            return _design_cache
        except Exception as e:
            log.warning("Failed to load conversation_design.yaml: %s", e)
    _design_cache = {}
    return _design_cache


def get_system_prompt() -> str:
    """Return the system prompt with company name substituted from registry."""
    design = _load_design()
    raw = design.get("system_prompt", _SYSTEM_PROMPT_TEMPLATE).strip()
    # Substitute {company_name} placeholder if present
    if "{company_name}" in raw:
        raw = raw.format(company_name=_get_company_name())
    return raw


def get_generation_rule(intent: str) -> str:
    """Return the intent-specific generation rule, or empty string if none."""
    design = _load_design()
    rules = design.get("generation_rules", {})
    return rules.get(intent, "").strip()


def get_consultation_cta() -> str:
    """Return the consultation CTA text from config."""
    design = _load_design()
    return design.get(
        "consultation_cta",
        "To start a project conversation, visit our contact page and our team will be in touch.",
    )


_company_context_cache: Optional[str] = None


def get_company_context() -> str:
    """Return company profile as a formatted LLM context string.

    Tries SiteMetadataRegistry first (populated after each crawl), then falls
    back to company_profile.yaml. Returns empty string if neither is available.
    Injected only for intents that genuinely need factual company data.
    """
    global _company_context_cache
    if _company_context_cache is not None:
        return _company_context_cache

    co: dict = {}

    # Try registry first (most up-to-date, generated by SiteAnalyzer)
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            co = registry.get_company_profile()
    except Exception:
        pass

    # Fall back to YAML file
    if not co:
        path_env = os.getenv("COMPANY_PROFILE_PATH", "")
        path = Path(path_env) if path_env else Path(__file__).parent.parent.parent / "config" / "company_profile.yaml"
        if path.exists():
            try:
                with open(path) as f:
                    data = yaml.safe_load(f) or {}
                co = data.get("company", {})
            except Exception as e:
                log.warning("Failed to load company_profile.yaml: %s", e)

    if not co:
        _company_context_cache = ""
        return ""

    offices_raw = co.get("offices", [])
    offices = ", ".join(
        o if isinstance(o, str) else o.get("city", "") for o in offices_raw
    )
    parts = [f"Company: {co.get('name', '')}"]
    if co.get("hq_address"):
        parts.append(f"Headquarters: {co['hq_address']}")
    if co.get("contact_phone"):
        parts.append(f"Phone: {co['contact_phone']}")
    if co.get("contact_email"):
        parts.append(f"Email: {co['contact_email']}")
    if offices:
        parts.append(f"Offices: {offices}")
    _company_context_cache = "\n".join(parts)
    return _company_context_cache


# Module-level constant for backward compatibility with imports
SYSTEM_PROMPT_BASE = get_system_prompt()
