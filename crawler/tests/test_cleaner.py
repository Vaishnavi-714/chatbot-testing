"""Tests for text cleaning and normalization."""

from crawler.processors.cleaner import clean_text


def test_clean_text_html_entities():
    assert clean_text("AT&amp;T is a &ldquo;company&rdquo;") == 'AT&T is a "company"'


def test_clean_text_collapses_whitespace():
    result = clean_text("hello   world\n\n\n\nextra")
    assert "   " not in result
    assert result.count("\n") <= 2


def test_clean_text_normalizes_quotes():
    result = clean_text("‘smart’ “quotes”")
    assert "'" in result
    assert '"' in result


def test_clean_text_empty_string():
    assert clean_text("") == ""


def test_clean_text_strips():
    assert clean_text("  hello  ") == "hello"
