"""Unit tests for crawler/processors/deduplicator.py"""

from crawler.processors.deduplicator import Deduplicator, compute_hash


def test_compute_hash_uses_full_text():
    prefix = "A" * 2001
    assert compute_hash(prefix + "X") != compute_hash(prefix + "Y"), (
        "compute_hash must not truncate at 2000 chars — different suffixes must produce different hashes"
    )


def test_compute_hash_deterministic():
    text = "hello world"
    assert compute_hash(text) == compute_hash(text)


def test_check_and_add_no_false_positive():
    d = Deduplicator()
    assert not d.check_and_add("abc")   # first time — new
    assert d.check_and_add("abc")       # second time — duplicate
    assert not d.check_and_add("def")   # different hash — new


def test_check_and_add_count():
    d = Deduplicator()
    d.check_and_add("h1")
    d.check_and_add("h2")
    d.check_and_add("h1")  # duplicate
    assert d.count == 2
