# tests/scenarios/test_17_search_scope.py
"""Scenario 17: Multi-wiki search — scope, cap and the REST twin.

The operator-facing story: three wikis with overlapping content, one
query, and the rules that decide which wikis are searched, how many
results come back, and that the HTTP endpoint agrees with the MCP tool.

No LLM required.
"""

from __future__ import annotations

import json

import pytest

from llmwikify import create_wiki
from llmwikify.kernel.multi_wiki.registry import WikiRegistry


@pytest.fixture
def three_wikis(temp_dir):
    """Three local wikis; 'alpha' and 'beta' share content, 'gamma' does not."""
    roots = {}
    for name, body in (
        ("alpha", "gold mining cyanide leaching"),
        ("beta", "gold mining flotation recovery"),
        ("gamma", "copper smelting processes"),
    ):
        root = temp_dir / name
        wiki = create_wiki(root)
        for i in range(5):
            wiki.write_page(f"note-{i}", f"# Note {i}\n\n{body} variant {i}\n")
        wiki.write_page("only-here", f"# Only In {name}\n\nunique marker {name}\n")
        roots[name] = root

    registry = WikiRegistry({})
    for name in ("alpha", "beta", "gamma"):
        registry.register_wiki(name, name, roots[name], is_default=(name == "alpha"))
    return registry


def _mcp(registry):
    from llmwikify.interfaces.mcp.adapter import MCPAdapter

    return MCPAdapter(registry)._mcp


def _payload(result):
    content = getattr(result, "content", None)
    first = content[0] if content else result
    return json.loads(getattr(first, "text", None) or str(first))


def _search(mcp, **args):
    import asyncio

    return _payload(asyncio.run(mcp.call_tool("wiki_search", args)))


class TestScopeSelection:
    """`wiki_ids` is the one knob that picks the wikis."""

    def test_omitted_scope_searches_every_wiki(self, three_wikis):
        # "variant" appears in every wiki's notes; "gold" only in alpha/beta
        results = _search(_mcp(three_wikis), query="variant", limit=50)
        assert {r["wiki_id"] for r in results} == {"alpha", "beta", "gamma"}

    def test_a_single_id_narrows_to_one_wiki(self, three_wikis):
        results = _search(_mcp(three_wikis), query="gold", wiki_ids="beta", limit=50)
        assert {r["wiki_id"] for r in results} == {"beta"}

    def test_a_comma_list_narrows_to_those_wikis(self, three_wikis):
        results = _search(_mcp(three_wikis), query="gold", wiki_ids="alpha,beta", limit=50)
        assert {r["wiki_id"] for r in results} == {"alpha", "beta"}

    def test_star_means_every_wiki_explicitly(self, three_wikis):
        results = _search(_mcp(three_wikis), query="variant", wiki_ids="*", limit=50)
        assert {r["wiki_id"] for r in results} == {"alpha", "beta", "gamma"}

    def test_every_result_carries_its_origin(self, three_wikis):
        for r in _search(_mcp(three_wikis), query="gold", limit=50):
            assert r["wiki_id"] in {"alpha", "beta", "gamma"}
            assert r["wiki_name"]


class TestGlobalLimit:
    """`limit` caps the merged set, not each wiki."""

    def test_limit_bounds_the_total_across_wikis(self, three_wikis):
        # 5 matching notes per wiki = 15 candidates without a cap
        results = _search(_mcp(three_wikis), query="gold", limit=4)
        assert len(results) <= 4

    def test_a_large_limit_returns_more(self, three_wikis):
        small = _search(_mcp(three_wikis), query="gold", limit=2)
        large = _search(_mcp(three_wikis), query="gold", limit=12)
        assert len(small) < len(large)

    def test_results_are_ordered_by_score(self, three_wikis):
        results = _search(_mcp(three_wikis), query="gold", limit=10)
        scores = [r.get("score", 0) for r in results]
        assert scores == sorted(scores, reverse=True)


class TestUnknownWikiIds:
    """A bad scope fails loudly instead of returning nothing."""

    def test_entirely_unknown_scope_is_an_error(self, three_wikis):
        out = _search(_mcp(three_wikis), query="gold", wiki_ids="nope")
        assert isinstance(out, dict)
        assert "error" in out

    def test_partially_unknown_scope_searches_the_known_ones(self, three_wikis):
        results = _search(_mcp(three_wikis), query="gold", wiki_ids="alpha,nope", limit=50)
        assert isinstance(results, list)
        assert {r["wiki_id"] for r in results} == {"alpha"}


class TestDeprecatedTwin:
    """`wiki_search_cross` keeps working while pointing at the new tool."""

    def test_it_returns_the_documented_payload(self, three_wikis):
        import asyncio

        mcp = _mcp(three_wikis)
        out = _payload(
            asyncio.run(
                mcp.call_tool("wiki_search_cross", {"query": "gold", "limit": 50})
            )
        )
        assert set(out) == {"results", "total_results", "searched_wikis"}
        assert out["total_results"] == len(out["results"])

    def test_it_agrees_with_the_new_tool(self, three_wikis):
        import asyncio

        mcp = _mcp(three_wikis)
        new = _search(mcp, query="gold", limit=6)
        old = _payload(
            asyncio.run(mcp.call_tool("wiki_search_cross", {"query": "gold", "limit": 6}))
        )
        assert [r["page_name"] for r in old["results"]] == [r["page_name"] for r in new]


class TestRestTwin:
    """`GET /api/search/cross` reports the same scope the MCP tool does."""

    @pytest.fixture
    def client(self, three_wikis):
        from fastapi.testclient import TestClient

        from llmwikify.interfaces.server.core import WikiServer

        server = WikiServer(
            three_wikis,
            enable_mcp=False,
            enable_rest=True,
            enable_webui=False,
            local_mode=True,
        )
        return TestClient(server.app)

    def test_cross_search_returns_the_structured_payload(self, client):
        resp = client.get("/api/search/cross", params={"q": "gold", "limit": 50})
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) == {"results", "total_results", "searched_wikis"}

    def test_the_wikis_filter_narrows_the_search(self, client):
        resp = client.get(
            "/api/search/cross", params={"q": "gold", "wikis": "alpha", "limit": 50}
        )
        body = resp.json()
        assert {r["wiki_id"] for r in body["results"]} == {"alpha"}
        assert body["searched_wikis"] == ["alpha"]

    def test_the_backend_parameter_is_accepted(self, client):
        resp = client.get(
            "/api/search/cross", params={"q": "gold", "backend": "fts5", "limit": 5}
        )
        assert resp.status_code == 200
