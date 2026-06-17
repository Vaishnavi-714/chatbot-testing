"""CompanyExtractor — extract company profile data from crawled contact/about pages."""

from __future__ import annotations

import re
from typing import Dict, List, Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup

_PHONE_RE = re.compile(r"\+?[\d\s\(\)\-\.]{10,20}")
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
_TITLE_SUFFIXES = re.compile(
    r"\s*[|\-–—]\s*(Home|Contact|About|Services|Welcome|Official Site).*$", re.I
)


class CompanyExtractor:
    """Extract company profile data from crawled contact/about page content."""

    def extract(self, pages: Dict[str, dict], base_url: str = "") -> dict:
        """Return a company profile dict from the best available page.

        pages: mapping of url → CrawledDocument-like dict.
        """
        contact_doc = self._find_best_page(pages, ["contact", "about"])
        homepage_doc = self._find_homepage(pages, base_url)

        name = self._extract_company_name(homepage_doc or contact_doc, base_url)
        phone = self._extract_phone(contact_doc)
        email = self._extract_email(contact_doc)
        addresses = self._extract_addresses(contact_doc)

        return {
            "name": name or "",
            "hq_address": addresses[0] if addresses else "",
            "contact_phone": phone or "",
            "contact_email": email or "",
            "offices": [{"city": a} for a in addresses],
        }

    def _find_best_page(self, pages: Dict[str, dict], page_types: List[str]) -> Optional[dict]:
        for doc in pages.values():
            pt = doc.get("metadata", {}).get("page_type", "")
            if pt in page_types:
                return doc
        # fallback: look in URL
        for url, doc in pages.items():
            lower = url.lower()
            if any(t in lower for t in ["contact", "about-us", "about"]):
                return doc
        return None

    def _find_homepage(self, pages: Dict[str, dict], base_url: str) -> Optional[dict]:
        for doc in pages.values():
            if doc.get("metadata", {}).get("page_type") == "homepage":
                return doc
        if base_url:
            clean = base_url.rstrip("/")
            for url, doc in pages.items():
                if url.rstrip("/") == clean:
                    return doc
        return None

    def _get_full_text(self, doc: Optional[dict]) -> str:
        if not doc:
            return ""
        return doc.get("content", {}).get("full_text", "")

    def _get_soup(self, doc: Optional[dict]) -> Optional[BeautifulSoup]:
        if not doc:
            return None
        html = doc.get("_raw_html", "")
        if html:
            return BeautifulSoup(html, "lxml")
        return None

    def _extract_company_name(self, doc: Optional[dict], base_url: str) -> str:
        if not doc:
            return self._name_from_domain(base_url)
        title = doc.get("metadata", {}).get("title", "")
        if title:
            clean = _TITLE_SUFFIXES.sub("", title).strip()
            if clean:
                return clean
        # Fallback to domain
        return self._name_from_domain(base_url)

    def _name_from_domain(self, base_url: str) -> str:
        if not base_url:
            return ""
        netloc = urlparse(base_url).netloc
        domain = netloc.removeprefix("www.").split(".")[0]
        return domain.replace("-", " ").title()

    def _extract_phone(self, doc: Optional[dict]) -> str:
        text = self._get_full_text(doc)
        if not text:
            return ""
        matches = _PHONE_RE.findall(text)
        # Prefer matches that look like full phone numbers with country code
        for m in matches:
            cleaned = re.sub(r"\s+", "", m)
            if len(cleaned) >= 10:
                return m.strip()
        return ""

    def _extract_email(self, doc: Optional[dict]) -> str:
        text = self._get_full_text(doc)
        if not text:
            return ""
        matches = _EMAIL_RE.findall(text)
        for m in matches:
            lower = m.lower()
            if "noreply" in lower or "no-reply" in lower:
                continue
            return m
        return ""

    def _extract_addresses(self, doc: Optional[dict]) -> List[str]:
        text = self._get_full_text(doc)
        if not text:
            return []

        addresses = []
        # Look for lines near address keywords
        lines = text.split("\n")
        keywords = re.compile(r"\b(headquarters|hq|office|address|located at|suite|floor)\b", re.I)
        for i, line in enumerate(lines):
            if keywords.search(line):
                # Collect this line and the next 2 as candidate address
                snippet = " ".join(lines[i:i+3]).strip()
                if len(snippet) > 10:
                    addresses.append(snippet[:200])
                    break  # just the first address

        # If no keyword context found, try <address> tags or zip-code-like patterns
        if not addresses:
            zip_re = re.compile(r"\b[A-Z]{2}\s+\d{5}\b")
            for line in lines:
                if zip_re.search(line) and len(line.strip()) > 5:
                    addresses.append(line.strip()[:200])
                    break

        return addresses
