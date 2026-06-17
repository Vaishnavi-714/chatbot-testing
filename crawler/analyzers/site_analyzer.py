"""SiteAnalyzer — post-crawl analysis that generates site_metadata.json.

Runs automatically after every crawl. Produces all dynamic metadata needed
by the chatbot pipeline so no site-specific values are hardcoded.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set
from urllib.parse import urlparse

import yaml

from crawler.analyzers.company_extractor import CompanyExtractor

log = logging.getLogger(__name__)

# Generic heuristics used by the analyzer to infer page types before site-specific
# patterns are known. Mirrors _GENERIC_PAGE_TYPE_PATTERNS in metadata_extractor.py.
_GENERIC_TYPE_HINTS = [
    (re.compile(r"/contact", re.I), "contact"),
    (re.compile(r"/about", re.I), "about"),
    (re.compile(r"/ai-studio/?$", re.I), "ai_studio"),
    (re.compile(r"/accelerator/?$", re.I), "accelerator"),
    (re.compile(r"/use-cases?/?$", re.I), "use_case"),
    (re.compile(r"/careers?/[^/]+", re.I), "job_listing"),
    (re.compile(r"/careers?/?$", re.I), "careers_index"),
    (re.compile(r"/jobs/[^/]+", re.I), "job_listing"),
    (re.compile(r"/jobs/?$", re.I), "careers_index"),
    (re.compile(r"/blog/?$", re.I), "blog_index"),
    (re.compile(r"/news/?$", re.I), "blog_index"),
    (re.compile(r"/insights/?$", re.I), "blog_index"),
    (re.compile(r"/articles/?$", re.I), "blog_index"),
    (re.compile(r"/blog/[^/]+", re.I), "blog_post"),
    (re.compile(r"/news/[^/]+", re.I), "blog_post"),
    (re.compile(r"/insights/[^/]+", re.I), "blog_post"),
    (re.compile(r"/team/?$", re.I), "leadership"),
    (re.compile(r"/leadership/?$", re.I), "leadership"),
    (re.compile(r"/people/?$", re.I), "leadership"),
    (re.compile(r"/case-studies?/?$", re.I), "case_studies_index"),
    (re.compile(r"/case-studies?/[^/]+", re.I), "case_study"),
    (re.compile(r"/success-stories?/?$", re.I), "case_studies_index"),
    (re.compile(r"/success-stories?/[^/]+", re.I), "case_study"),
    (re.compile(r"/work/?$", re.I), "case_studies_index"),
    (re.compile(r"/work/[^/]+", re.I), "case_study"),
    (re.compile(r"/services?/?$", re.I), "services_index"),
    (re.compile(r"/services?/[^/]+", re.I), "service_detail"),
    (re.compile(r"/solutions?/?$", re.I), "services_index"),
    (re.compile(r"/solutions?/[^/]+", re.I), "service_detail"),
    (re.compile(r"^/?$", re.I), "homepage"),
]

# Semantic mapping from intent_id to candidate page_types.
# Used when intent_labels.yaml is unavailable.
_INTENT_TYPE_HINTS: Dict[str, List[str]] = {
    "mission_vision":    ["about", "homepage", "mission"],
    "company_info":      ["contact", "about", "homepage"],
    "services_query":    ["service_overview", "service_detail", "service", "services_index"],
    "ai_capabilities":   ["ai_studio", "service_overview", "service_detail", "service", "services_index"],
    "ai_studio_query":   ["ai_studio"],
    "accelerator_query": ["accelerator", "use_case"],
    "industries_query":  ["industry", "industries_index"],
    "case_studies":       ["case_study", "case_studies_index"],
    "careers_query":      ["careers_index", "job_listing"],
    "blog_query":         ["blog_post", "blog_index"],
    "leadership_query":   ["about", "leadership"],
    "testimonials_query": ["about", "careers_index"],
}


class SiteAnalyzer:
    """Analyze crawl output and write site_metadata.json + company_profile.yaml."""

    def __init__(self, output_dir: str, base_url: str, config_dir: Optional[str] = None):
        self._output_dir = Path(output_dir)
        self._base_url = base_url.rstrip("/")
        self._config_dir = Path(config_dir) if config_dir else Path(__file__).parent.parent.parent / "config"

    def analyze(self) -> dict:
        """Run all analysis passes and write output files. Returns the metadata dict."""
        log.info("SiteAnalyzer: starting analysis for %s", self._base_url)

        pages = self._load_pages()
        edges = self._load_edges()

        if not pages:
            log.warning("SiteAnalyzer: no pages found in %s — skipping analysis", self._output_dir)
            return {}

        # Pass 1: URL structure
        slug_map, page_type_patterns = self._analyze_url_structure(pages)

        # Pass 2: Navigation structure
        nav_terms = self._analyze_nav_structure(edges, pages)

        # Pass 3: Page type discovery
        discovered_page_types = self._discover_page_types(pages)

        # Pass 4: Person page detection
        person_page_patterns, has_person_data = self._detect_person_pages(pages)

        # Pass 5: Blog root paths
        blog_root_paths = self._detect_blog_roots(pages)

        # Pass 5b: Case-studies and services root paths
        case_studies_root_paths = self._detect_case_studies_roots(pages)
        services_root_paths = self._detect_services_roots(pages)

        # Pass 6: Route map
        route_map = self._build_route_map(pages, discovered_page_types)

        # Pass 7: Intent filters (intersect preferred types with discovered types)
        intent_filters = self._build_intent_filters(discovered_page_types)

        # Pass 8: Company profile extraction
        company_profile = self._extract_company_profile(pages)

        metadata = {
            "base_url": self._base_url,
            "crawled_at": datetime.utcnow().isoformat(),
            "slug_map": slug_map,
            "page_type_patterns": [[p, t] for p, t in page_type_patterns],
            "nav_terms": nav_terms,
            "person_page_patterns": list(person_page_patterns),
            "blog_root_paths": list(blog_root_paths),
            "case_studies_root_paths": list(case_studies_root_paths),
            "services_root_paths": list(services_root_paths),
            "route_map": route_map,
            "intent_page_type_filters": intent_filters,
            "discovered_page_types": discovered_page_types,
            "company_profile": company_profile,
        }

        self._write_metadata(metadata)
        self._write_company_profile(company_profile)

        log.info(
            "SiteAnalyzer complete: %d page types, %d routes, %d nav terms",
            len(discovered_page_types), len(route_map), len(nav_terms),
        )
        return metadata

    # ── Data loading ──────────────────────────────────────────────────────────

    def _load_pages(self) -> List[dict]:
        path = self._output_dir / "pages.jsonl"
        if not path.exists():
            return []
        docs = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        docs.append(json.loads(line))
                    except Exception:
                        pass
        return docs

    def _load_edges(self) -> List[dict]:
        path = self._output_dir / "page_graph.jsonl"
        if not path.exists():
            return []
        edges = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        edges.append(json.loads(line))
                    except Exception:
                        pass
        return edges

    def _load_intent_labels(self) -> dict:
        path = self._config_dir / "intent_labels.yaml"
        if not path.exists():
            return {}
        try:
            with open(path, encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception:
            return {}

    # ── Pass 1: URL structure analysis ───────────────────────────────────────

    def _analyze_url_structure(self, pages: List[dict]) -> tuple[dict, list]:
        """Infer slug_map and site-specific page_type_patterns from URL corpus."""
        prefix_types: Dict[str, Counter] = defaultdict(Counter)
        top_level_pages: Dict[str, str] = {}  # slug → page_type

        for doc in pages:
            url = doc.get("url", "")
            page_type = doc.get("metadata", {}).get("page_type", "page")
            if not url or page_type == "page":
                continue
            path = urlparse(url).path
            segments = [s for s in path.strip("/").split("/") if s]

            if len(segments) == 0:
                pass  # homepage "/" — no slug/prefix to record
            elif len(segments) == 1:
                top_level_pages[segments[0].lower()] = page_type
            elif len(segments) == 2:
                prefix = f"/{segments[0]}"
                prefix_types[prefix][page_type] += 1
            else:
                # 3+-segment paths: use 2-segment prefix for specificity so we don't
                # emit a single broad pattern that misclassifies all sub-paths.
                prefix = f"/{segments[0]}/{segments[1]}"
                prefix_types[prefix][page_type] += 1

        # slug_map: top-level paths that unambiguously map to a page type
        slug_map = {
            slug: ptype
            for slug, ptype in top_level_pages.items()
            if ptype not in ("page", "blog_post")
        }

        # page_type_patterns: for prefixes with ≥2 pages of the same type, emit a pattern
        patterns: list = []
        seen_prefixes: Set[str] = set()
        for prefix, type_counter in sorted(prefix_types.items()):
            if prefix in seen_prefixes:
                continue
            dominant_type, count = type_counter.most_common(1)[0]
            if count >= 2:
                escaped = re.escape(prefix)
                # Pattern for leaf pages under this prefix
                patterns.append((f"{escaped}/[^/]+", dominant_type))
                # Pattern for the prefix root itself (index page)
                index_type = dominant_type + "s_index" if not dominant_type.endswith("_index") else dominant_type
                patterns.append((f"{escaped}/?$", index_type))
                seen_prefixes.add(prefix)

        # Sort: more specific (longer) patterns first
        patterns.sort(key=lambda x: -len(x[0]))

        return slug_map, patterns

    # ── Pass 2: Navigation structure analysis ─────────────────────────────────

    def _analyze_nav_structure(self, edges: List[dict], pages: List[dict]) -> List[str]:
        """Collect nav label strings from depth=0 link texts."""
        # Collect link texts from homepage/depth-0 edges
        depth0_texts: Counter = Counter()
        for edge in edges:
            depth = edge.get("depth", 99)
            link_text = (edge.get("link_text") or "").strip()
            if depth <= 1 and link_text and 1 <= len(link_text.split()) <= 5:
                depth0_texts[link_text] += 1

        # Collect from page nav data if available
        for doc in pages:
            depth = doc.get("metadata", {}).get("depth", 99)
            if depth > 1:
                continue
            for link in doc.get("links", {}).get("internal_with_text", []):
                if isinstance(link, (list, tuple)) and len(link) == 2:
                    text = str(link[1]).strip()
                    if text and 1 <= len(text.split()) <= 5:
                        depth0_texts[text] += 1

        # Take terms that appear ≥2 times — likely real nav items
        nav_terms = [text for text, count in depth0_texts.most_common(40) if count >= 2]

        # If too few discovered, keep any term found at least once that's short
        if len(nav_terms) < 5:
            nav_terms = [text for text, _ in depth0_texts.most_common(30)]

        return nav_terms[:40]

    # ── Pass 3: Page type discovery ───────────────────────────────────────────

    def _discover_page_types(self, pages: List[dict]) -> List[str]:
        """Return sorted list of all page_type values found in the crawl."""
        types: Set[str] = set()
        for doc in pages:
            pt = doc.get("metadata", {}).get("page_type", "page")
            if pt and pt != "page":
                types.add(pt)
        return sorted(types)

    # ── Pass 4: Person page detection ────────────────────────────────────────

    def _detect_person_pages(self, pages: List[dict]) -> tuple[Set[str], bool]:
        """Find pages that contain ≥2 person records or person-like headings."""
        patterns: Set[str] = set()
        has_data = False

        for doc in pages:
            url = doc.get("url", "")
            if not url:
                continue
            path = urlparse(url).path

            # Check explicit person_records from extraction
            records = doc.get("content", {}).get("person_records", [])
            if len(records) >= 2:
                patterns.add(path)
                has_data = True
                continue

            # Check page_type
            pt = doc.get("metadata", {}).get("page_type", "")
            if pt in ("leadership", "about"):
                patterns.add(path)

            # Generic heuristic: URL contains person-related segment
            if any(seg in path.lower() for seg in ["/team", "/leadership", "/people", "/about"]):
                patterns.add(path)

        return patterns, has_data

    # ── Pass 5: Blog root path detection ─────────────────────────────────────

    def _detect_blog_roots(self, pages: List[dict]) -> Set[str]:
        """Return URL paths of blog/insights index pages."""
        roots: Set[str] = set()
        for doc in pages:
            pt = doc.get("metadata", {}).get("page_type", "")
            if pt == "blog_index":
                path = urlparse(doc.get("url", "")).path
                if path:
                    roots.add(path)
        return roots

    def _detect_case_studies_roots(self, pages: List[dict]) -> Set[str]:
        """Return URL paths of case-study index pages."""
        roots: Set[str] = set()
        for doc in pages:
            pt = doc.get("metadata", {}).get("page_type", "")
            if pt == "case_studies_index":
                path = urlparse(doc.get("url", "")).path
                if path:
                    roots.add(path)
            # Infer from listing pages that have child_context with case_study children
            child_ctx = doc.get("child_context", [])
            if child_ctx and any(
                c.get("metadata", {}).get("page_type", "") == "case_study"
                for c in child_ctx
            ):
                path = urlparse(doc.get("url", "")).path
                if path:
                    roots.add(path)
        return roots

    def _detect_services_roots(self, pages: List[dict]) -> Set[str]:
        """Return URL paths of services index pages."""
        roots: Set[str] = set()
        for doc in pages:
            pt = doc.get("metadata", {}).get("page_type", "")
            if pt == "services_index":
                path = urlparse(doc.get("url", "")).path
                if path:
                    roots.add(path)
            # Infer from listing pages that have child_context with service_detail children
            child_ctx = doc.get("child_context", [])
            if child_ctx and any(
                c.get("metadata", {}).get("page_type", "") == "service_detail"
                for c in child_ctx
            ):
                path = urlparse(doc.get("url", "")).path
                if path:
                    roots.add(path)
        return roots

    # ── Pass 6: Route map ─────────────────────────────────────────────────────

    def _build_route_map(self, pages: List[dict], discovered_types: List[str]) -> Dict[str, str]:
        """Map page_type → canonical absolute URL for index/landing pages."""
        route_map: Dict[str, str] = {}

        # Priority: depth=0 or depth=1 pages; prefer nav-linked over deep pages
        depth_by_type: Dict[str, tuple] = {}  # page_type → (depth, url)

        for doc in pages:
            url = doc.get("url", "")
            pt = doc.get("metadata", {}).get("page_type", "page")
            depth = doc.get("metadata", {}).get("depth", 99)
            if not url or pt == "page":
                continue

            existing = depth_by_type.get(pt)
            if existing is None or depth < existing[0]:
                depth_by_type[pt] = (depth, url)

        for pt, (_, url) in depth_by_type.items():
            route_map[pt] = url

        return route_map

    # ── Pass 7: Intent filter generation ─────────────────────────────────────

    def _build_intent_filters(self, discovered_types: List[str]) -> Dict[str, dict]:
        """Generate pgvector WHERE filters by intersecting intent hints with discovered types."""
        discovered_set = set(discovered_types)
        intent_labels = self._load_intent_labels()
        filters: Dict[str, dict] = {}

        # Build mapping from intent_labels.yaml preferred_page_types
        intent_preferred: Dict[str, List[str]] = {}
        for intent_entry in intent_labels.get("intents", []):
            intent_id = intent_entry.get("id", "")
            preferred = intent_entry.get("preferred_page_types", [])
            if intent_id and preferred:
                intent_preferred[intent_id] = preferred

        # Merge with hardcoded hints (YAML takes priority if present)
        all_intents = {**_INTENT_TYPE_HINTS, **intent_preferred}

        # Infer case_studies_index if we only have case_study detail pages
        if "case_study" in discovered_set and "case_studies_index" not in discovered_set:
            discovered_set.add("case_studies_index")

        # Infer services_index if we only have service_detail pages
        if "service_detail" in discovered_set and "services_index" not in discovered_set:
            discovered_set.add("services_index")

        for intent_id, preferred_types in all_intents.items():
            # Intersect with discovered types — only emit filter for types that actually exist
            matching = [t for t in preferred_types if t in discovered_set]
            if matching:
                filters[intent_id] = {"page_type": {"$in": matching}}

        return filters

    # ── Pass 8: Company profile extraction ───────────────────────────────────

    def _extract_company_profile(self, pages: List[dict]) -> dict:
        pages_by_url = {doc.get("url", ""): doc for doc in pages if doc.get("url")}
        extractor = CompanyExtractor()
        return extractor.extract(pages_by_url, self._base_url)

    # ── File output ───────────────────────────────────────────────────────────

    def _write_metadata(self, metadata: dict) -> None:
        # Written as *.pending.json, never directly to the canonical
        # site_metadata.json that the live chatbot's SiteMetadataRegistry reads.
        # Crawling must stay independent of what the chatbot serves — only a
        # successful ingestion run (chatbot/ingestion/pipeline.py) promotes
        # this pending file to the canonical path. Otherwise route_map / nav
        # links / intent filters for a crawled-but-not-yet-ingested site would
        # leak into live chat responses before any of its content is indexed.
        out_path = self._output_dir / "site_metadata.pending.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2, default=str)
        log.info("SiteAnalyzer: wrote %s (pending ingestion)", out_path)

    def _write_company_profile(self, company_profile: dict) -> None:
        """Write auto-generated company_profile.yaml (treated as generated output)."""
        if not company_profile.get("name"):
            return
        out_path = self._config_dir / "company_profile.yaml"
        try:
            profile_data = {
                "company": {
                    "name": company_profile.get("name", ""),
                    "headquarters": "",
                    "hq_address": company_profile.get("hq_address", ""),
                    "contact_email": company_profile.get("contact_email", ""),
                    "contact_phone": company_profile.get("contact_phone", ""),
                    "website": self._base_url,
                    "offices": company_profile.get("offices", []),
                }
            }
            with open(out_path, "w", encoding="utf-8") as f:
                yaml.dump(profile_data, f, allow_unicode=True, default_flow_style=False)
            log.info("SiteAnalyzer: wrote %s", out_path)
        except Exception as e:
            log.warning("SiteAnalyzer: failed to write company_profile.yaml: %s", e)
