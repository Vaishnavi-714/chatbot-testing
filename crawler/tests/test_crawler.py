"""Tests for deduplicator and skip patterns."""

from crawler.processors.deduplicator import Deduplicator, compute_hash
from crawler.extractors.link_extractor import is_same_domain


def test_deduplicator_skips_same_hash():
    dedup = Deduplicator()
    h = compute_hash("same content here")
    assert not dedup.check_and_add(h)   # First time: not duplicate
    assert dedup.check_and_add(h)       # Second time: duplicate


def test_deduplicator_different_hashes():
    dedup = Deduplicator()
    h1 = compute_hash("content A")
    h2 = compute_hash("content B")
    assert not dedup.check_and_add(h1)
    assert not dedup.check_and_add(h2)


def test_is_same_domain():
    assert is_same_domain("https://technossus.com/services", "https://technossus.com")
    assert not is_same_domain("https://external.com/page", "https://technossus.com")


def test_compute_hash_consistent():
    h1 = compute_hash("hello world")
    h2 = compute_hash("hello world")
    assert h1 == h2


def test_compute_hash_different_content():
    assert compute_hash("content A") != compute_hash("content B")
