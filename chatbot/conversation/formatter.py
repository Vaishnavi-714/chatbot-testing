"""Response formatter — assembles final ChatResponse from pipeline outputs."""

from __future__ import annotations

import os
import re
from typing import List

from chatbot.models.chat import BotResponse, ChatResponse, PageLink, ResponseMetadata
from chatbot.conversation.response_playbook import get_navigation_links

_DEFAULT_MIN_LINK_SCORE = float(os.getenv("LINK_MIN_SCORE", "0.50"))

_MD_LINK_RE = re.compile(r'\[([^\]]+)\]\((https?://[^\)]+)\)')
_BARE_URL_RE = re.compile(r'(?<!\()(https?://[^\s\)\]>,]+)')


def extract_links_from_chunks(
    chunks: list,
    intent: str,
    min_link_score: float = _DEFAULT_MIN_LINK_SCORE,
) -> List[PageLink]:
    """Extract source page links from retrieved chunks + intent-based nav links."""
    seen_urls: set[str] = set()
    links: List[PageLink] = []

    for link in get_navigation_links(intent):
        if link.url not in seen_urls:
            seen_urls.add(link.url)
            links.append(link)

    for chunk in chunks[:3]:
        score = chunk.get("score", 0)
        if score < min_link_score:
            continue
        meta = chunk.get("metadata", {})
        url = meta.get("url", "")
        title = meta.get("title", "")
        if url and url not in seen_urls:
            seen_urls.add(url)
            links.append(PageLink(label=title or url, url=url))

    return links[:4]


def extract_links_from_text(text: str) -> tuple[str, List[PageLink]]:
    """Strip embedded URLs from LLM-generated text and return them as PageLinks.

    Handles:
      [label](url)  →  replaces with label text, adds PageLink(label, url)
      bare https:// →  removes URL from text, adds PageLink(url, url)

    Returns (clean_text, links).
    """
    links: List[PageLink] = []
    seen_urls: set[str] = set()

    def _replace_md(m: re.Match) -> str:
        label, url = m.group(1), m.group(2)
        if url not in seen_urls:
            seen_urls.add(url)
            links.append(PageLink(label=label, url=url))
        return label

    clean = _MD_LINK_RE.sub(_replace_md, text)

    def _replace_bare(m: re.Match) -> str:
        raw = m.group(1)
        url = raw.rstrip('.,;:!?')
        if url not in seen_urls:
            seen_urls.add(url)
            links.append(PageLink(label=url, url=url))
        return raw[len(url):]  # preserve any trailing punctuation in text

    clean = _BARE_URL_RE.sub(_replace_bare, clean)
    clean = re.sub(r'  +', ' ', clean).strip()

    return clean, links


def postprocess_response(
    text: str,
    chunk_links: List[PageLink],
) -> tuple[str, List[PageLink]]:
    """Post-process the LLM answer.

    1. Extract any URLs embedded in the text and clean them out.
    2. Merge with pre-computed chunk/nav links (chunk links take priority).
    3. Deduplicate by URL and cap at 4 total links.

    Returns (clean_text, merged_links).
    """
    clean_text, text_links = extract_links_from_text(text)

    seen_urls: set[str] = set()
    merged: List[PageLink] = []

    for link in chunk_links:
        if link.url not in seen_urls:
            seen_urls.add(link.url)
            merged.append(link)

    for link in text_links:
        if link.url not in seen_urls:
            seen_urls.add(link.url)
            merged.append(link)

    return clean_text, merged[:4]


def build_chat_response(
    session_id: str,
    response: BotResponse,
    next_questions: List[str],
    intent: str,
    confidence: float,
    pipeline: str,
    latency_ms: int,
    turn_index: int,
    history_turns_used: int,
) -> ChatResponse:
    return ChatResponse(
        session_id=session_id,
        response=response,
        next_questions=next_questions[:3],
        metadata=ResponseMetadata(
            intent=intent,
            confidence=confidence,
            pipeline=pipeline,
            latency_ms=latency_ms,
            turn_index=turn_index,
            history_turns_used=history_turns_used,
        ),
    )
