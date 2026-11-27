"""Unit tests for ``QuerySink``'s pure helpers.

Covers hashing/normalisation, query/topic similarity, entry counting and
the suggestion generators. The sink file flow itself is covered by
``tests/test_sink_flow.py`` and ``tests/test_sink_dedup.py``.
"""

from __future__ import annotations

import hashlib

from llmwikify.kernel.storage.query_sink import QuerySink


def _sink(tmp_path) -> QuerySink:
    wiki_dir = tmp_path / "wiki"
    (wiki_dir / ".sink").mkdir(parents=True)
    return QuerySink(tmp_path, wiki_dir)


def _write_formal(sink: QuerySink, page_name: str, text: str) -> None:
    (sink.wiki_dir / f"{page_name}.md").write_text(text, encoding="utf-8")


# ── normalisation and hashing ────────────────────────────────────


def test_normalize_for_hash_strips_and_collapses_whitespace():
    assert QuerySink._normalize_for_hash("  a   b\n\tc  ") == "a b c"


def test_normalize_for_hash_unifies_quote_styles():
    out = QuerySink._normalize_for_hash("“x” 'y' 「z」")
    assert out == '"x" \'y\' "z"'


def test_normalize_for_hash_unifies_dash_styles():
    out = QuerySink._normalize_for_hash("a—b–c−d")
    assert out == "a-b-c-d"


def test_content_hash_matches_sha256_of_the_normalised_text(tmp_path):
    sink = _sink(tmp_path)
    text = "Gold mining is extraction."
    assert sink._content_hash(text) == hashlib.sha256(text.encode()).hexdigest()[:8]


def test_content_hash_is_stable_across_format_variants(tmp_path):
    sink = _sink(tmp_path)
    a = sink._content_hash("Gold  mining  is  extraction")
    b = sink._content_hash("Gold mining is extraction")
    assert a == b


def test_content_hash_length_is_hash_len(tmp_path):
    sink = _sink(tmp_path)
    assert len(sink._content_hash("anything")) == QuerySink.HASH_LEN


# ── query similarity ─────────────────────────────────────────────


def test_query_similarity_identical_is_one():
    assert QuerySink._query_similarity("gold mining", "gold mining") == 1.0


def test_query_similarity_ignores_stop_words_and_short_tokens():
    # "what is the gold mining" and "gold mining" share the same content words
    assert QuerySink._query_similarity("what is the gold mining", "gold mining") == 1.0
    # tokens of length <= 2 are filtered out entirely
    assert QuerySink._query_similarity("ab cd", "ab cd") == 0.0


def test_query_similarity_disjoint_is_zero():
    assert QuerySink._query_similarity("gold mining", "quantum physics") == 0.0


def test_query_similarity_empty_is_zero():
    assert QuerySink._query_similarity("what is it", "how do you") == 0.0


def test_query_similarity_is_partial_for_overlapping_queries():
    sim = QuerySink._query_similarity("gold mining extraction", "gold mining process")
    assert 0.0 < sim < 1.0


# ── topic extraction ─────────────────────────────────────────────


def test_extract_topics_keeps_words_of_four_or_more_letters():
    # "and"/"the" are too short; "mine" is 4 letters so it is kept
    assert QuerySink._extract_topics("gold mining and the mine") == {
        "gold",
        "mining",
        "mine",
    }


def test_extract_topics_lowercases_and_dedupes():
    assert QuerySink._extract_topics("Gold gold GOLD") == {"gold"}


def test_extract_topics_drops_stop_words():
    assert QuerySink._extract_topics("this that these those with from") == set()


# ── entry counting ───────────────────────────────────────────────


def test_count_entries_uses_the_entry_log_when_present(tmp_path):
    sink = _sink(tmp_path)
    content = (
        "## Entry Log\n"
        "| # | Timestamp | Query | Hash | Note |\n"
        "| 1 | 2026-01-01 | gold mining | `deadbeef` | ok |\n"
        "| 2 | 2026-01-02 | gold price | `cafebabe` | ok |\n"
    )
    assert sink._count_entries(content) == 2


def test_count_entries_falls_back_to_legacy_markers(tmp_path):
    sink = _sink(tmp_path)
    content = (
        "## [2026-01-01 10:00]\nanswer one\n\n"
        "## [2026-01-02 11:00]\nanswer two\n"
    )
    assert sink._count_entries(content) == 2


# ── content gap suggestions ──────────────────────────────────────


def test_detect_content_gaps_returns_empty_without_a_formal_page(tmp_path):
    sink = _sink(tmp_path)
    assert sink._detect_content_gaps("any answer", "Gold Mining") == []


def test_detect_content_gaps_reports_missing_coverage(tmp_path):
    sink = _sink(tmp_path)
    _write_formal(
        sink,
        "Gold Mining",
        "Gold mining relies on cyanide leaching and flotation.",
    )
    out = sink._detect_content_gaps("Flotation uses bubbles.", "Gold Mining")
    assert any("Content Gap" in s for s in out)


def test_detect_content_gaps_reports_new_coverage(tmp_path):
    sink = _sink(tmp_path)
    _write_formal(sink, "Gold Mining", "Gold mining is hard work.")
    out = sink._detect_content_gaps(
        "Gold mining adds cyanide leaching and flotation.", "Gold Mining"
    )
    assert any("New Coverage" in s for s in out)


def test_detect_content_gaps_quiet_when_they_match(tmp_path):
    sink = _sink(tmp_path)
    text = "Gold mining cyanide leaching flotation."
    _write_formal(sink, "Gold Mining", text)
    assert sink._detect_content_gaps(text, "Gold Mining") == []


# ── source improvement suggestions ───────────────────────────────


def test_suggest_source_improvements_flags_an_answer_without_sources(tmp_path):
    sink = _sink(tmp_path)
    out = sink._suggest_source_improvements([], [], "Gold Mining")
    assert any("No Sources" in s for s in out)


def test_suggest_source_improvements_flags_missing_citations(tmp_path):
    sink = _sink(tmp_path)
    _write_formal(sink, "Gold Mining", "See [[Gold Mining]] and [[Cyanide]].")
    out = sink._suggest_source_improvements([], [], "Gold Mining")
    assert any("Missing Sources" in s for s in out)


def test_suggest_source_improvements_flags_new_raw_sources(tmp_path):
    sink = _sink(tmp_path)
    out = sink._suggest_source_improvements([], ["raw/report.pdf"], "Gold Mining")
    assert any("New Sources" in s for s in out)


def test_suggest_source_improvements_is_quiet_when_sources_match(tmp_path):
    sink = _sink(tmp_path)
    _write_formal(sink, "Gold Mining", "Cited [Source: x](raw/report.pdf) here.")
    out = sink._suggest_source_improvements([], ["raw/report.pdf"], "Gold Mining")
    assert out == []


# ── query pattern analysis ───────────────────────────────────────


def test_analyze_query_patterns_returns_empty_without_a_sink_file(tmp_path):
    sink = _sink(tmp_path)
    assert sink._analyze_query_patterns("any query", "Gold Mining") == []


def _write_entry_log(sink: QuerySink, page_name: str, queries: list[str]) -> None:
    path = sink._sink_file(page_name)
    rows = "\n".join(
        f"| {i} | 2026-01-0{i} | {q} | `deadbeef` | ok |"
        for i, q in enumerate(queries, start=1)
    )
    path.write_text(
        "## Entry Log\n| # | Timestamp | Query | Hash | Note |\n" + rows + "\n",
        encoding="utf-8",
    )


def test_analyze_query_patterns_flags_repeated_questions(tmp_path):
    """Two near-identical past queries trip the >0.7 similarity threshold."""
    sink = _sink(tmp_path)
    _write_entry_log(
        sink,
        "Gold Mining",
        ["gold mining cyanide extraction", "gold mining cyanide extraction"],
    )
    out = sink._analyze_query_patterns("gold mining cyanide extraction", "Gold Mining")
    assert any("Repeated Question" in s for s in out)


def test_analyze_query_patterns_flags_increasing_complexity(tmp_path):
    sink = _sink(tmp_path)
    _write_entry_log(sink, "Gold Mining", ["gold mining", "cyanide leaching"])
    out = sink._analyze_query_patterns(
        "how does cyanide leaching compare with flotation recovery rates", "Gold Mining"
    )
    assert any("Increasing Complexity" in s for s in out)


def test_analyze_query_patterns_is_quiet_for_a_simple_short_query(tmp_path):
    sink = _sink(tmp_path)
    _write_entry_log(sink, "Gold Mining", ["gold mining", "cyanide leaching"])
    assert sink._analyze_query_patterns("gold", "Gold Mining") == []
