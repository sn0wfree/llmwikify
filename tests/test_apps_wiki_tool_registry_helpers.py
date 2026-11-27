"""Unit tests for ``WikiToolRegistry``'s pure helpers.

The registry's HTTP-level behaviour is covered by the wiki-service tests;
these pin the slug / source-hash / confirmation-group / citation-link
helpers that research-save and the confirmation flow depend on.
"""

from __future__ import annotations

import hashlib

from llmwikify.apps.wiki.tool_registry import WikiToolRegistry


def _registry() -> WikiToolRegistry:
    """An instance that skips __init__ — the helpers need no state."""
    return WikiToolRegistry.__new__(WikiToolRegistry)


def _md5_12(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()[:12]


# ── _slugify ─────────────────────────────────────────────────────


def test_slugify_lowercases_and_hyphenates():
    assert WikiToolRegistry._slugify("Hello World") == "hello-world"


def test_slugify_strips_leading_and_trailing_separators():
    assert WikiToolRegistry._slugify("  --Hello--  ") == "hello"


def test_slugify_keeps_cjk_characters():
    assert WikiToolRegistry._slugify("金矿开采") == "金矿开采"


def test_slugify_mixed_cjk_and_latin():
    slug = WikiToolRegistry._slugify("Gold 金矿 Mining")
    assert slug == "gold-金矿-mining"


def test_slugify_collapses_punctuation_runs_into_one_hyphen():
    assert WikiToolRegistry._slugify("a!!b@@c") == "a-b-c"


def test_slugify_truncates_to_sixty_characters():
    slug = WikiToolRegistry._slugify("x" * 200)
    assert len(slug) == 60
    assert slug == "x" * 60


def test_slugify_falls_back_to_untitled_when_empty():
    assert WikiToolRegistry._slugify("") == "untitled"
    assert WikiToolRegistry._slugify("!!!") == "untitled"


# ── _source_slug ─────────────────────────────────────────────────


def test_source_slug_hashes_the_url_when_present():
    assert WikiToolRegistry._source_slug("https://a.example", "Title") == (
        f"src-{_md5_12('https://a.example')}"
    )


def test_source_slug_falls_back_to_the_title():
    assert WikiToolRegistry._source_slug("", "My Title") == (
        f"src-{_md5_12('My Title')}"
    )


def test_source_slug_ignores_blank_url_and_uses_the_title():
    assert WikiToolRegistry._source_slug("   ", "My Title") == (
        f"src-{_md5_12('My Title')}"
    )


def test_source_slug_is_none_when_both_are_empty():
    assert WikiToolRegistry._source_slug("", "") is None
    assert WikiToolRegistry._source_slug("  ", "  ") is None


def test_source_slug_is_stable_for_the_same_input():
    first = WikiToolRegistry._source_slug("https://a.example", "T")
    second = WikiToolRegistry._source_slug("https://a.example", "T")
    assert first == second


def test_source_slug_uses_the_url_key_rather_than_the_title():
    """With a url present the title is display-only, not the hash key."""
    with_url = WikiToolRegistry._source_slug("https://a.example", "My Title")
    without_url = WikiToolRegistry._source_slug("", "My Title")
    assert with_url != without_url


# ── _classify_page_group ─────────────────────────────────────────


def test_classify_page_group_prefix_and_infix_match():
    reg = _registry()
    assert reg._classify_page_group({"page_name": "entities/Gold"}) == "entity_pages"
    assert reg._classify_page_group({"page_name": "wiki/entities/Gold"}) == (
        "entity_pages"
    )
    assert reg._classify_page_group({"page_name": "concepts/Supply"}) == "concept_pages"
    assert reg._classify_page_group({"page_name": "sources/Report"}) == "source_pages"
    assert reg._classify_page_group({"page_name": "models/Vol"}) == "model_pages"


def test_classify_page_group_is_prefix_only_for_research_and_synthesis():
    reg = _registry()
    assert reg._classify_page_group({"page_name": "research/Run"}) == "research_pages"
    assert reg._classify_page_group({"page_name": "wiki/research/Run"}) == "other_pages"
    assert reg._classify_page_group({"page_name": "synthesis/Compare"}) == (
        "synthesis_pages"
    )


def test_classify_page_group_defaults_to_other():
    reg = _registry()
    assert reg._classify_page_group({"page_name": "Gold Mining"}) == "other_pages"
    assert reg._classify_page_group({}) == "other_pages"


# ── _build_source_link_map ───────────────────────────────────────


def test_build_source_link_map_uses_the_url_as_the_key():
    link_map = WikiToolRegistry._build_source_link_map(
        [{"url": "https://a.example", "title": "A"}]
    )
    h = _md5_12("https://a.example")
    assert link_map[h] == {"slug": f"src-{h}", "title": "A", "url": "https://a.example"}


def test_build_source_link_map_falls_back_to_the_title():
    link_map = WikiToolRegistry._build_source_link_map([{"title": "My Title"}])
    h = _md5_12("My Title")
    assert link_map[h]["slug"] == f"src-{h}"
    assert link_map[h]["title"] == "My Title"


def test_build_source_link_map_uses_url_as_display_title_when_title_missing():
    link_map = WikiToolRegistry._build_source_link_map([{"url": "https://a.example"}])
    assert link_map[_md5_12("https://a.example")]["title"] == "https://a.example"


def test_build_source_link_map_skips_empty_sources():
    assert WikiToolRegistry._build_source_link_map([{}]) == {}
    assert WikiToolRegistry._build_source_link_map([{"url": "", "title": ""}]) == {}


def test_build_source_link_map_ignores_leading_whitespace_in_keys():
    link_map = WikiToolRegistry._build_source_link_map([{"url": "  https://a.example"}])
    assert _md5_12("https://a.example") in link_map


# ── _linkify_source_citations ────────────────────────────────────


def test_linkify_replaces_known_citations():
    h = _md5_12("https://a.example")
    link_map = {h: {"slug": f"src-{h}", "title": "A Title", "url": "https://a.example"}}
    md = f"See [[Source:{h}]] for details."
    out = WikiToolRegistry._linkify_source_citations(md, link_map)
    assert out == f"See [[src-{h}|A Title]] for details."


def test_linkify_leaves_unknown_citations_untouched():
    link_map = {"deadbeef0000": {"slug": "src-deadbeef0000", "title": "X", "url": ""}}
    md = "See [[Source:cafebabe0000]]."
    assert WikiToolRegistry._linkify_source_citations(md, link_map) == md


def test_linkify_returns_unchanged_when_no_citations():
    link_map = {"deadbeef0000": {"slug": "s", "title": "X", "url": ""}}
    md = "Nothing to link here."
    assert WikiToolRegistry._linkify_source_citations(md, link_map) == md


def test_linkify_returns_unchanged_when_link_map_is_empty():
    md = "See [[Source:deadbeef0000]]."
    assert WikiToolRegistry._linkify_source_citations(md, {}) == md


def test_linkify_replaces_multiple_citations():
    a, b = _md5_12("a"), _md5_12("b")
    link_map = {
        a: {"slug": f"src-{a}", "title": "Alpha", "url": ""},
        b: {"slug": f"src-{b}", "title": "Beta", "url": ""},
    }
    md = f"[[Source:{a}]] and [[Source:{b}]]."
    out = WikiToolRegistry._linkify_source_citations(md, link_map)
    assert out == f"[[src-{a}|Alpha]] and [[src-{b}|Beta]]."


def test_linkify_ignores_uppercase_hashes():
    """The citation regex is lowercase-hex only."""
    md = "See [[Source:DEADBEEF]]."
    assert WikiToolRegistry._linkify_source_citations(md, {}) == md
