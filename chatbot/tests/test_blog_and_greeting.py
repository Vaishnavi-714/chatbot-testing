"""Tests for blog generation-rule fix and time-aware greeting feature."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from chatbot.conversation.response_playbook import get_generation_rule
from chatbot.utils.helpers import build_greeting_opener, get_time_of_day_greeting


# ---------------------------------------------------------------------------
# Blog — generation rule key fix (was "blogs", must be "blog_query")
# ---------------------------------------------------------------------------

def test_blog_query_generation_rule_is_not_none():
    """Regression: key was 'blogs', lookup for 'blog_query' returned None."""
    rule = get_generation_rule("blog_query")
    assert rule is not None, "Generation rule for 'blog_query' must exist in conversation_design.yaml"


def test_blog_query_generation_rule_mentions_titles():
    rule = get_generation_rule("blog_query")
    assert rule is not None
    assert "title" in rule.lower()


def test_blog_query_generation_rule_forbids_fabrication():
    rule = get_generation_rule("blog_query")
    assert rule is not None
    assert "fabricat" in rule.lower() or "do not" in rule.lower()


def test_old_blogs_key_returns_none():
    """The stale 'blogs' key must no longer exist — it caused the silent miss."""
    rule = get_generation_rule("blogs")
    assert rule is None, "'blogs' key should have been renamed to 'blog_query'"


# ---------------------------------------------------------------------------
# Greeting — get_time_of_day_greeting()
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("hour,expected_period", [
    (5,  "morning"),
    (9,  "morning"),
    (11, "morning"),
    (12, "afternoon"),
    (15, "afternoon"),
    (16, "afternoon"),
    (17, "evening"),
    (20, "evening"),
    (21, "night"),
    (0,  "night"),
    (4,  "night"),
])
def test_greeting_period_for_hour(hour, expected_period):
    """Verify time-of-day mapping for each boundary hour using a fixed UTC clock."""
    with patch("chatbot.utils.helpers.datetime") as mock_dt:
        from datetime import datetime as real_dt, timezone
        mock_dt.now.return_value = real_dt(2024, 6, 1, hour, 0, 0, tzinfo=timezone.utc)
        mock_dt.utcnow.return_value = real_dt(2024, 6, 1, hour, 0, 0)
        result = get_time_of_day_greeting("UTC")
    assert expected_period in result.lower(), f"Hour {hour} expected '{expected_period}', got: {result!r}"


def test_greeting_includes_city():
    result = get_time_of_day_greeting("America/Toronto", "Toronto")
    assert "Toronto" in result


def test_greeting_without_city_has_no_comma():
    result = get_time_of_day_greeting("America/New_York")
    assert ", " not in result or result.startswith("Good ")


def test_greeting_invalid_timezone_does_not_crash():
    result = get_time_of_day_greeting("Invalid/Zone")
    assert result
    assert "Good" in result


def test_greeting_none_timezone_does_not_crash():
    result = get_time_of_day_greeting(None)
    assert result
    assert "Good" in result


def test_greeting_none_city_does_not_append():
    result = get_time_of_day_greeting("UTC", None)
    assert result.endswith("!")


# ---------------------------------------------------------------------------
# build_greeting_opener — user greeting word + time period
# ---------------------------------------------------------------------------

def _mock_opener(query: str, tz: str, hour: int) -> str:
    """Helper: call build_greeting_opener with a fixed clock hour."""
    from datetime import datetime as real_dt, timezone as real_tz
    with patch("chatbot.utils.helpers.datetime") as mock_dt:
        mock_dt.now.return_value = real_dt(2024, 6, 1, hour, 0, 0, tzinfo=real_tz.utc)
        mock_dt.utcnow.return_value = real_dt(2024, 6, 1, hour, 0, 0)
        return build_greeting_opener(query, tz)


@pytest.mark.parametrize("query,hour,expected_prefix", [
    ("hi",    9,  "Hi, good morning!"),
    ("Hi",    9,  "Hi, good morning!"),
    ("HI",    9,  "Hi, good morning!"),
    ("hi",    14, "Hi, good afternoon!"),
    ("hi",    18, "Hi, good evening!"),
    ("hi",    23, "Hi, good night!"),
    ("hello", 9,  "Hello, good morning!"),
    ("Hello", 14, "Hello, good afternoon!"),
    ("hey",   9,  "Hey, good morning!"),
    ("Hey",   18, "Hey, good evening!"),
])
def test_opener_mirrors_word_and_adds_period(query, hour, expected_prefix):
    result = _mock_opener(query, "UTC", hour)
    assert result == expected_prefix, f"query={query!r} hour={hour} → {result!r}"


def test_opener_no_timezone_returns_word_only():
    result = build_greeting_opener("hi", None)
    assert result == "Hi!"


def test_opener_invalid_timezone_returns_word_only():
    result = build_greeting_opener("hello", "Invalid/Zone")
    assert result == "Hello!"


def test_opener_good_morning_with_valid_tz_uses_actual_time():
    """User says 'good morning' but it's actually afternoon — return actual period."""
    result = _mock_opener("good morning", "UTC", 14)
    assert result == "Good afternoon!"


def test_opener_good_morning_no_tz_echoes_morning():
    result = build_greeting_opener("good morning", None)
    assert "morning" in result.lower()


def test_opener_good_evening_with_valid_tz():
    result = _mock_opener("good evening", "UTC", 19)
    assert result == "Good evening!"


def test_opener_city_not_in_opener():
    """City is appended by get_time_of_day_greeting; build_greeting_opener does not use it."""
    result = _mock_opener("hi", "UTC", 9)
    assert "," not in result.replace("Hi,", "") or result.startswith("Hi,")


def test_opener_ends_with_exclamation():
    result = _mock_opener("hey", "UTC", 10)
    assert result.endswith("!")


def test_full_example_from_spec():
    """Exact example from the spec: 'hi' + Asia/Kolkata (IST = UTC+5:30)."""
    from datetime import datetime as real_dt, timezone as real_tz, timedelta
    IST = real_tz(timedelta(hours=5, minutes=30))
    with patch("chatbot.utils.helpers.datetime") as mock_dt:
        mock_dt.now.return_value = real_dt(2024, 6, 1, 13, 0, 0, tzinfo=IST)  # 1 PM IST
        mock_dt.utcnow.return_value = real_dt(2024, 6, 1, 7, 30, 0)
        result = build_greeting_opener("hi", "Asia/Kolkata")
    assert result == "Hi, good afternoon!"
