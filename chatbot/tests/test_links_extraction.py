"""Unit tests for formatter.extract_links_from_text and postprocess_response."""


from chatbot.conversation.formatter import extract_links_from_text, postprocess_response
from chatbot.models.chat import PageLink


def test_markdown_link_extracted():
    text = "Visit [About Us](https://dev.technossus.com/about-us) for more."
    clean, links = extract_links_from_text(text)
    assert clean == "Visit About Us for more."
    assert len(links) == 1
    assert links[0].label == "About Us"
    assert links[0].url == "https://dev.technossus.com/about-us"


def test_bare_url_extracted():
    text = "See https://dev.technossus.com/contact for details."
    clean, links = extract_links_from_text(text)
    assert "https://" not in clean
    assert len(links) == 1
    assert links[0].url == "https://dev.technossus.com/contact"


def test_mixed_markdown_and_bare():
    text = (
        "Visit [About Us](https://dev.technossus.com/about-us) "
        "or go to https://dev.technossus.com/contact directly."
    )
    clean, links = extract_links_from_text(text)
    assert "https://" not in clean
    assert "[" not in clean
    assert len(links) == 2
    urls = {link.url for link in links}
    assert "https://dev.technossus.com/about-us" in urls
    assert "https://dev.technossus.com/contact" in urls


def test_duplicate_url_deduplicated():
    text = (
        "[About Us](https://dev.technossus.com/about-us) and "
        "https://dev.technossus.com/about-us"
    )
    clean, links = extract_links_from_text(text)
    assert len(links) == 1
    assert links[0].url == "https://dev.technossus.com/about-us"


def test_no_urls_unchanged():
    text = "Technossus is a technology services company."
    clean, links = extract_links_from_text(text)
    assert clean == text
    assert links == []


def test_postprocess_response_merge_dedup():
    chunk_link = PageLink(label="Services", url="https://dev.technossus.com/services")
    text = "See [Services](https://dev.technossus.com/services) for more."
    clean, links = postprocess_response(text, [chunk_link])
    assert "https://" not in clean
    assert len(links) == 1
    assert links[0].url == "https://dev.technossus.com/services"


def test_postprocess_response_cap_at_four():
    chunk_links = [
        PageLink(label=f"Page {i}", url=f"https://dev.technossus.com/page{i}")
        for i in range(3)
    ]
    text = (
        "See https://dev.technossus.com/extra1 and "
        "https://dev.technossus.com/extra2 for more."
    )
    clean, links = postprocess_response(text, chunk_links)
    assert "https://" not in clean
    assert len(links) == 4


def test_postprocess_response_chunk_links_take_priority():
    chunk_link = PageLink(label="From chunk", url="https://dev.technossus.com/a")
    text = "Also see https://dev.technossus.com/b."
    clean, links = postprocess_response(text, [chunk_link])
    assert links[0].url == "https://dev.technossus.com/a"
    assert links[1].url == "https://dev.technossus.com/b"
