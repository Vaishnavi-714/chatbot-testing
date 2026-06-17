"""Response playbook — maps intents to templates loaded from conversation_design.yaml."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional

import yaml

from chatbot.models.chat import BotResponse, PageLink

log = logging.getLogger(__name__)

_playbook_cache: Optional[dict] = None


def _load_design(config_path: Optional[str] = None) -> dict:
    global _playbook_cache
    if _playbook_cache is not None:
        return _playbook_cache
    root = Path(__file__).parent.parent.parent
    path = Path(config_path) if config_path else root / "config" / "conversation_design.yaml"
    if path.exists():
        with open(path) as f:
            _playbook_cache = yaml.safe_load(f) or {}
    else:
        _playbook_cache = {}
    return _playbook_cache


def _resolve_link(lnk: dict) -> Optional[str]:
    """Resolve a link dict to a URL string.

    Supports two formats:
      {"label": "...", "url": "https://..."}         — explicit URL (direct use)
      {"label": "...", "route_key": "contact"}       — page_type key resolved at runtime
                                                        via SiteMetadataRegistry.route_map

    Returns None if the URL cannot be resolved (e.g. registry empty, unknown key).
    """
    if "url" in lnk:
        return lnk["url"]
    route_key = lnk.get("route_key")
    if not route_key:
        return None
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry:
            url = registry.get_route_map().get(route_key, "")
            return url or None
    except Exception:
        pass
    return None


def _build_links(raw_links: list) -> List[PageLink]:
    links = []
    for lnk in raw_links:
        label = lnk.get("label")
        if not label:
            continue
        url = _resolve_link(lnk)
        if url:
            links.append(PageLink(label=label, url=url))
    return links


def get_playbook_response(intent: str) -> BotResponse:
    design = _load_design()
    playbook = design.get("playbook", {})
    entry = playbook.get(intent, {})

    text = entry.get("response", "I'm here to help.")
    raw_links = entry.get("links", [])
    chips = entry.get("chips", [])

    return BotResponse(text=text, links=_build_links(raw_links), quick_reply_chips=chips)


def get_guardrail_response(guardrail_key: str) -> BotResponse:
    design = _load_design()
    guardrails = design.get("guardrails", {})
    entry = guardrails.get(guardrail_key, guardrails.get("low_confidence", {}))

    text = entry.get("response", "I'm not sure I can help with that. Please try rephrasing.")
    raw_links = entry.get("links", [])
    chips = entry.get("chips", [])

    return BotResponse(text=text, links=_build_links(raw_links), quick_reply_chips=chips)


def get_fallback_questions(intent: str) -> List[str]:
    design = _load_design()
    fallbacks = design.get("fallback_next_questions", {})
    return fallbacks.get(intent, fallbacks.get("default", ["Tell me more", "View Case Studies", "Talk to Someone"]))


def get_navigation_links(intent: str) -> List[PageLink]:
    design = _load_design()
    nav = design.get("navigation", {})
    entry = nav.get(intent, {})
    raw_links = entry.get("links", [])
    return _build_links(raw_links)


def get_generation_rule(intent: str) -> str | None:
    """Return the generation rule for an intent from conversation_design.yaml, or None if absent."""
    design = _load_design()
    rules = design.get("generation_rules", {})
    return rules.get(intent) or None


def get_contextual_chips(intent: str, context: str = "default") -> List[str]:
    design = _load_design()
    playbook = design.get("playbook", {})
    entry = playbook.get(intent, {})
    return entry.get("chips", [])  # empty list — never bleed into next_questions pool
