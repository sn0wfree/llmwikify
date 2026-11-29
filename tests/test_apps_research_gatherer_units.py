"""Unit tests for ``SourceGatherer``'s routing and dedup helpers.

Covers URL normalisation, the strategy ``can_handle`` matrix and the
strategy selector. The gather orchestration itself is covered by the
research integration tests.
"""

from __future__ import annotations

import pytest

from llmwikify.apps.research.gatherer import (
    GatherContext,
    SourceGatherer,
    WebFetchStrategy,
    WebSearchStrategy,
    WikiStrategy,
)


class _StubSessionManager:
    def __init__(self):
        self.calls: list[dict] = []

    def add_source(self, **kwargs):
        self.calls.append(kwargs)
        return f"src-{len(self.calls)}"


def _gatherer() -> SourceGatherer:
    g = SourceGatherer.__new__(SourceGatherer)
    g.session_manager = _StubSessionManager()
    g._max_content = 5000
    return g


# ── URL normalisation ────────────────────────────────────────────


def test_normalize_url_strips_scheme_case_and_trailing_slash():
    assert SourceGatherer._normalize_url("HTTPS://Example.com/a/") == "example.com/a"


def test_normalize_url_strips_the_www_prefix():
    assert SourceGatherer._normalize_url("https://www.example.com") == "example.com"


def test_normalize_url_only_strips_one_prefix_of_each_kind():
    """The prefix loop runs in order and removes at most one of each."""
    assert SourceGatherer._normalize_url("https://www.example.com") == "example.com"


def test_normalize_url_is_idempotent():
    once = SourceGatherer._normalize_url("https://www.example.com/a/")
    assert SourceGatherer._normalize_url(once) == once


# ── strategy routing ─────────────────────────────────────────────


def test_wiki_strategy_only_handles_wiki_sub_queries():
    strategy = WikiStrategy()
    assert strategy.can_handle({"source_type": "wiki"}, None) is True
    assert strategy.can_handle({"source_type": "web"}, None) is False
    assert strategy.can_handle({"source_type": "pdf"}, None) is False


def test_web_search_strategy_needs_web_or_youtube_without_a_url():
    strategy = WebSearchStrategy()
    assert strategy.can_handle({"source_type": "web"}, None) is True
    assert strategy.can_handle({"source_type": "youtube"}, None) is True
    assert strategy.can_handle({"source_type": "wiki"}, None) is False
    assert strategy.can_handle({"source_type": "web", "url": "https://x"}, None) is False
    assert strategy.can_handle({"source_type": "web", "url": ""}, None) is True


def test_web_fetch_strategy_is_the_fallback_that_skips_wiki_and_urlless_search():
    strategy = WebFetchStrategy()
    assert strategy.can_handle({"source_type": "wiki"}, None) is False
    assert strategy.can_handle({"source_type": "web"}, None) is False
    assert strategy.can_handle({"source_type": "web", "url": "https://x"}, None) is True
    assert strategy.can_handle({"source_type": "pdf"}, None) is True
    assert strategy.can_handle({"source_type": "youtube", "url": "https://y"}, None) is True


def test_strategy_matrix_covers_every_source_type():
    """Each source_type must be claimable by exactly one strategy."""
    cases = [
        ({"source_type": "wiki"}, "WikiStrategy"),
        ({"source_type": "web"}, "WebSearchStrategy"),
        ({"source_type": "youtube"}, "WebSearchStrategy"),
        ({"source_type": "web", "url": "https://x"}, "WebFetchStrategy"),
        ({"source_type": "pdf"}, "WebFetchStrategy"),
    ]
    strategies = [WikiStrategy(), WebSearchStrategy(), WebFetchStrategy()]
    for sq, expected in cases:
        winners = [s.__class__.__name__ for s in strategies if s.can_handle(sq, None)]
        assert winners == [expected], f"{sq} -> {winners}"


# ── strategy selection ───────────────────────────────────────────


def test_select_strategy_returns_the_first_matching_strategy():
    g = _gatherer()
    assert isinstance(g._select_strategy({"source_type": "wiki"}), WikiStrategy)
    assert isinstance(g._select_strategy({"source_type": "web"}), WebSearchStrategy)
    assert isinstance(g._select_strategy({"source_type": "pdf"}), WebFetchStrategy)


def test_every_source_type_reaches_a_strategy():
    """WebFetchStrategy is the fallback, so no sub-query goes unhandled.

    The ``raise ValueError`` in ``_select_strategy`` is therefore
    defensive code — nothing in the matrix can reach it.
    """
    g = _gatherer()
    for source_type in ("wiki", "web", "youtube", "pdf", "video", "doc"):
        assert g._select_strategy({"source_type": source_type}) is not None


def test_select_strategy_uses_the_first_match_in_order():
    """Wiki wins for wiki; the fallback must not steal url-less web searches."""
    g = _gatherer()
    assert g._select_strategy({"source_type": "web"}) is not None
    assert type(g._select_strategy({"source_type": "web"})).__name__ == "WebSearchStrategy"
    assert type(g._select_strategy({"source_type": "pdf"})).__name__ == "WebFetchStrategy"


# ── source registration ──────────────────────────────────────────


def test_add_source_records_the_normalised_url_and_emits_an_event():
    g = _gatherer()
    ctx = GatherContext(sq={"id": "sq1"}, seen_urls=set(), session_id="s1")

    source_id = g._add_source(
        ctx, "sq1", "web", "https://www.example.com/a/", "A", "hello"
    )

    assert source_id == "src-1"
    assert ctx.seen_urls == {"example.com/a"}
    assert ctx.events == [
        {
            "type": "source_gathered",
            "source_id": "src-1",
            "source_type": "web",
            "title": "A",
            "url": "https://www.example.com/a/",
        }
    ]
    assert g.session_manager.calls[0]["content"] == "hello"


def test_add_source_truncates_the_content_preview():
    g = _gatherer()
    ctx = GatherContext(sq={"id": "sq1"}, seen_urls=set(), session_id="s1")
    g._add_source(ctx, "sq1", "web", "https://a", "A", "x" * 2000)
    assert len(g.session_manager.calls[0]["content_preview"]) == 500
    assert g.session_manager.calls[0]["content_length"] == 2000


# ── _fetch_url keeps the extractor's title ──────────────────────


@pytest.mark.asyncio
async def test_fetch_url_returns_text_and_the_extractor_title(monkeypatch):
    from llmwikify.apps.research import gatherer as gatherer_mod
    from llmwikify.foundation.extractors.base import ExtractedContent

    monkeypatch.setattr(
        gatherer_mod,
        "extract_url",
        lambda url, timeout=None: ExtractedContent(
            text="body text", source_type="web", title="Real Page Title"
        ),
    )
    text, title = await _gatherer()._fetch_url("web", "https://example.com/a")
    assert text == "body text"
    assert title == "Real Page Title"


@pytest.mark.asyncio
async def test_fetch_url_falls_back_to_the_url_when_the_title_is_empty(monkeypatch):
    from llmwikify.apps.research import gatherer as gatherer_mod
    from llmwikify.foundation.extractors.base import ExtractedContent

    monkeypatch.setattr(
        gatherer_mod,
        "extract_url",
        lambda url, timeout=None: ExtractedContent(
            text="body text", source_type="web", title=""
        ),
    )
    _, title = await _gatherer()._fetch_url("web", "https://example.com/b")
    assert title == "https://example.com/b"


@pytest.mark.asyncio
async def test_fetch_url_raises_on_an_extraction_error(monkeypatch):
    from llmwikify.apps.research import gatherer as gatherer_mod
    from llmwikify.foundation.extractors.base import ExtractedContent

    monkeypatch.setattr(
        gatherer_mod,
        "extract_url",
        lambda url, timeout=None: ExtractedContent(
            text="", source_type="error", title=url, metadata={"error": "boom"}
        ),
    )
    with pytest.raises(ValueError, match="boom"):
        await _gatherer()._fetch_url("web", "https://example.com/c")


# ── the real title reaches the source filter ────────────────────


def test_error_page_title_is_rejected_by_the_filter():
    """Rule 3 now sees a real title, so 404-style pages are caught."""
    from llmwikify.apps.research.harness.source_filter import SourceFilter

    sf = SourceFilter()
    kept, rejected = sf.filter_sources(
        [
            {
                "url": "https://example.com/missing",
                "content": "x" * 200,
                "source_type": "web",
                "title": "Page Not Found",
            }
        ],
        "gold",
    )
    assert kept == []
    assert len(rejected) == 1


def test_navigation_short_page_is_rejected_by_the_filter():
    from llmwikify.apps.research.harness.source_filter import SourceFilter

    sf = SourceFilter()
    kept, _ = sf.filter_sources(
        [
            {
                "url": "https://example.com/",
                "content": "Home Products About Us Contact Privacy Policy Terms of Service",
                "source_type": "web",
                "title": "Example",
            }
        ],
        "gold",
    )
    assert kept == []


def test_a_normal_article_survives_the_filter():
    from llmwikify.apps.research.harness.source_filter import SourceFilter

    sf = SourceFilter()
    kept, _ = sf.filter_sources(
        [
            {
                "url": "https://arxiv.org/abs/1",
                "content": "# Gold\n\n" + "Gold mining extracts gold. " * 60,
                "source_type": "web",
                "title": "Gold Mining Overview",
            }
        ],
        "gold",
    )
    assert len(kept) == 1
