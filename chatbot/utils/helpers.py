"""General utility helpers."""

from __future__ import annotations

import re
from datetime import datetime
from typing import List
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars - 3] + "..."


def sanitize_query(query: str, injection_patterns: List[str], max_length: int) -> str:
    """Strip prompt injection attempts and enforce length limit."""
    for pattern in injection_patterns:
        if pattern.lower() in query.lower():
            return "[query removed — potential injection attempt]"
    return query[:max_length]


def assemble_context(chunks: list) -> str:
    """Build LLM context string from reranked chunks."""
    parts = []
    for chunk in chunks:
        meta = chunk.get("metadata", {})
        rel_type = meta.get("relationship_type", "page")
        title = meta.get("title", "")
        url = meta.get("url", "")
        label = f"[{rel_type.replace('_', ' ').title()}: {title} | {url}]"
        parts.append(f"{label}\n{chunk['document']}")
    return "\n\n".join(parts)


# Maps lower-cased greeting words to their display form.
# Keys that map to None are time-period greetings — the actual time overrides them.
_GREETING_DISPLAY: dict[str, str | None] = {
    "hi": "Hi",
    "hello": "Hello",
    "hey": "Hey",
    "howdy": "Howdy",
    "greetings": "Greetings",
    "sup": "Hey",
    "yo": "Hey",
    # Time-period greetings: display is decided by the actual clock, not echoed back
    "good morning": None,
    "good afternoon": None,
    "good evening": None,
    "good night": None,
}


def _get_time_period(timezone: str | None) -> str | None:
    """Return the current time period for the given IANA timezone, or None on failure."""
    if not timezone:
        return None
    try:
        tz = ZoneInfo(timezone)
        hour = datetime.now(tz).hour
    except (ZoneInfoNotFoundError, Exception):
        return None

    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 21:
        return "evening"
    return "night"


def _extract_greeting_word(query: str) -> str | None:
    """Return the display form of the user's greeting word, or None if not in the map."""
    normalised = query.strip().lower().rstrip("!?,. ")
    return _GREETING_DISPLAY.get(normalised)


def build_greeting_opener(query: str, timezone: str | None, city: str | None = None) -> str:
    """Return the personalised opening token for a greeting response.

    Mirrors the user's greeting style and appends the actual time-of-day period:
      "hi"      + Asia/Kolkata (afternoon) → "Hi, good afternoon!"
      "hello"   + no timezone             → "Hello!"
      "good morning" + valid TZ           → "Good afternoon!"  (actual time wins)
      "good morning" + no TZ              → "Good morning!"
    """
    period = _get_time_period(timezone)
    raw = query.strip().lower().rstrip("!?,. ")
    display = _GREETING_DISPLAY.get(raw)  # None means "not in map" OR "time-period word"

    # User typed a recognised time-period word ("good morning" etc.)
    if raw in _GREETING_DISPLAY and _GREETING_DISPLAY[raw] is None:
        return f"Good {period}!" if period else f"Good {raw.split()[-1].capitalize()}!"

    # User typed a simple greeting word ("hi", "hello", "hey", …)
    if display is not None:
        return f"{display}, good {period}!" if period else f"{display}!"

    # Query is not a recognised greeting word (fallback — shouldn't normally reach here)
    return f"Good {period}!" if period else "Hello!"


def get_time_of_day_greeting(timezone: str | None, city: str | None = None) -> str:
    """Return a time-aware greeting string using the caller's IANA timezone."""
    period = _get_time_period(timezone)
    if period is None:
        period = "morning" if 5 <= datetime.utcnow().hour < 12 else (
            "afternoon" if datetime.utcnow().hour < 17 else (
                "evening" if datetime.utcnow().hour < 21 else "night"
            )
        )
    location_str = f", {city}" if city else ""
    return f"Good {period}{location_str}!"


def extract_json_from_text(text: str) -> str:
    """Extract first JSON object or array from LLM output."""
    match = re.search(r"(\{[^{}]*\}|\[[^\[\]]*\])", text, re.DOTALL)
    if match:
        return match.group(1)
    return text.strip()
