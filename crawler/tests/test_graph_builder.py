"""Tests for graph builder and context merger."""

import json
import tempfile
from pathlib import Path

from crawler.graph.graph_builder import GraphBuilder
from crawler.graph.context_merger import ContextMerger
from crawler.models import CrawledDocument, PageContent, PageMetadata, PageLinks


def test_graph_builder_adds_edge():
    g = GraphBuilder()
    g.add_edge("https://a.com", "https://a.com/child", "Child Page", depth=1)
    assert g.edge_count == 1
    children = g.get_children("https://a.com")
    assert len(children) == 1
    assert children[0][0] == "https://a.com/child"


def test_graph_builder_multiple_children():
    g = GraphBuilder()
    g.add_edge("https://a.com", "https://a.com/c1", "C1")
    g.add_edge("https://a.com", "https://a.com/c2", "C2")
    assert g.edge_count == 2
    assert len(g.get_children("https://a.com")) == 2


def test_context_merger_builds_tree():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Write pages.jsonl
        parent = CrawledDocument(
            id="p1", url="https://a.com", parent_url=None,
            content=PageContent(full_text="Parent content"),
            metadata=PageMetadata(title="Parent", page_type="homepage", depth=0),
            links=PageLinks(internal=["https://a.com/child"], internal_with_text=[("https://a.com/child", "Child")]),
        )
        child = CrawledDocument(
            id="c1", url="https://a.com/child", parent_url="https://a.com",
            content=PageContent(full_text="Child content"),
            metadata=PageMetadata(title="Child", page_type="page", depth=1),
            links=PageLinks(),
        )
        pages_path = Path(tmpdir) / "pages.jsonl"
        with open(pages_path, "w") as f:
            f.write(parent.model_dump_json() + "\n")
            f.write(child.model_dump_json() + "\n")

        # Write page_graph.jsonl
        from crawler.models import PageGraphEdge
        from datetime import datetime
        edge = PageGraphEdge(
            parent_url="https://a.com",
            child_url="https://a.com/child",
            link_text="Child",
            depth=1,
            discovered_at=datetime.utcnow(),
        )
        graph_path = Path(tmpdir) / "page_graph.jsonl"
        with open(graph_path, "w") as f:
            f.write(edge.model_dump_json() + "\n")

        # Run merger
        merger = ContextMerger(tmpdir)
        count = merger.build_enriched_documents()
        assert count == 2  # both parent and child are enriched

        # Check output
        enriched_path = Path(tmpdir) / "pages_enriched.jsonl"
        assert enriched_path.exists()
        with open(enriched_path) as f:
            lines = f.readlines()
        data = json.loads(lines[0])
        assert data["url"] == "https://a.com"
        assert len(data["child_context"]) == 1
        assert data["child_context"][0]["url"] == "https://a.com/child"
