"""Tests for content and link extractors."""

from crawler.extractors.content_extractor import extract_content
from crawler.extractors.link_extractor import extract_internal_links, matches_skip_pattern
from bs4 import BeautifulSoup

BASE_URL = "https://technossus.com"

SAMPLE_HTML = """
<html>
<head><title>Services | Technossus</title></head>
<body>
  <nav><a href="/login">Login</a><a href="/services">Services</a></nav>
  <header><h1>Our Services</h1></header>
  <main>
    <h2>AI Solutions</h2>
    <p>We provide enterprise AI solutions.</p>
    <ul>
      <li>Machine Learning</li>
      <li>NLP</li>
    </ul>
    <a href="/services/ai">Learn More</a>
    <a href="https://external.com/page">External</a>
  </main>
  <footer><p>Footer text</p></footer>
</body>
</html>
"""


def test_extract_content_strips_nav():
    content, links = extract_content(SAMPLE_HTML, BASE_URL)
    assert "Footer text" not in content.full_text
    assert "Login" not in content.full_text


def test_extract_content_gets_headings():
    content, _ = extract_content(SAMPLE_HTML, BASE_URL)
    texts = [h["text"] for h in content.headings]
    assert any("AI Solutions" in t for t in texts)


def test_extract_content_gets_paragraphs():
    content, _ = extract_content(SAMPLE_HTML, BASE_URL)
    assert any("enterprise AI" in p for p in content.paragraphs)


def test_extract_content_gets_lists():
    content, _ = extract_content(SAMPLE_HTML, BASE_URL)
    combined = " ".join(content.lists)
    assert "Machine Learning" in combined


def test_link_extractor_internal_only():
    soup = BeautifulSoup(SAMPLE_HTML, "lxml")
    links = extract_internal_links(soup, BASE_URL)
    urls = [url for url, _ in links]
    assert all("technossus.com" in url for url in urls)
    assert not any("external.com" in url for url in urls)


def test_matches_skip_pattern():
    assert matches_skip_pattern("https://technossus.com/admin/users", ["/admin"], [".pdf"])
    assert matches_skip_pattern("https://technossus.com/file.pdf", ["/admin"], [".pdf"])
    assert not matches_skip_pattern("https://technossus.com/services", ["/admin"], [".pdf"])
