"""Unit tests for the source filter's scoring functions.

Every dimension of the quality / evidence score is a pure function of the
source dict, so each is pinned here. ``compute_quality_score`` and
``compute_evidence_score`` then lock the weighting and the clamp.
"""

from __future__ import annotations

from llmwikify.apps.research.harness.source_filter import SourceFilter


def _sf() -> SourceFilter:
    return SourceFilter()


# ── _score_domain ─────────────────────────────────────────────────


def test_domain_score_of_an_empty_url_is_neutral():
    assert _sf()._score_domain("") == 0.5


def test_domain_score_recognises_a_high_quality_domain():
    assert _sf()._score_domain("https://arxiv.org/abs/1234") == 1.0


def test_domain_score_matches_subdomains_of_high_quality_domains():
    assert _sf()._score_domain("https://docs.python.org/3/library") == 1.0


def test_domain_score_ignores_a_www_prefix():
    assert _sf()._score_domain("https://www.github.com/x") == 1.0


def test_domain_score_penalises_low_quality_domains():
    assert _sf()._score_domain("https://quora.com/some/answer") == 0.2
    assert _sf()._score_domain("https://pinterest.com/pin/1") == 0.2
    assert _sf()._score_domain("https://someone.substack.com/p/post") == 0.2


def test_domain_score_of_an_unknown_domain_is_neutral():
    assert _sf()._score_domain("https://random.example/page") == 0.5


def test_low_quality_pattern_with_a_slash_can_never_match_a_hostname():
    """``medium.com/@`` contains a slash, so it can never occur in a hostname.

    The subdomain form ``medium.com/@user`` does not match either — the
    pattern is effectively dead. Pinned so the behaviour is not mistaken
    for a working rule.
    """
    assert _sf()._score_domain("https://medium.com/@someone/post") == 0.5


# ── _score_content_length ─────────────────────────────────────────


def test_content_length_bands():
    sf = _sf()
    assert sf._score_content_length("") == 0.0
    assert sf._score_content_length("x" * 100) == 0.2
    assert sf._score_content_length("x" * 200) == 0.4
    assert sf._score_content_length("x" * 500) == 0.6
    assert sf._score_content_length("x" * 1000) == 0.8
    assert sf._score_content_length("x" * 2000) == 1.0


def test_content_length_band_boundaries_are_inclusive():
    sf = _sf()
    assert sf._score_content_length("x" * 1999) == 0.8
    assert sf._score_content_length("x" * 1999 + "y") == 1.0


# ── _score_content_structure ──────────────────────────────────────


def test_structure_score_of_empty_content_is_zero():
    assert _sf()._score_content_structure("") == 0.0


def test_structure_score_awards_headings():
    assert _sf()._score_content_structure("# Title\nbody") == 0.3


def test_structure_score_awards_lists():
    assert _sf()._score_content_structure("- item\nbody") == 0.2


def test_structure_score_awards_numbered_lists():
    assert _sf()._score_content_structure("1. item\nbody") == 0.2


def test_structure_score_awards_long_paragraphs():
    para = "x" * 100
    assert _sf()._score_content_structure(f"{para}\n{para}\n{para}") == 0.3
    assert _sf()._score_content_structure(para) == 0.15


def test_structure_score_awards_many_lines():
    body = "\n".join(["short"] * 6)
    assert _sf()._score_content_structure(body) == 0.2


def test_structure_score_combines_dimensions():
    para = "x" * 100
    body = "\n".join(["# Title", "- item", para, para, para, "short", "short"])
    assert _sf()._score_content_structure(body) == 1.0


# ── _score_url_clarity ────────────────────────────────────────────


def test_url_clarity_of_an_empty_url_is_mid():
    assert _sf()._score_url_clarity("") == 0.3


def test_url_clarity_is_full_for_a_clean_url():
    assert _sf()._score_url_clarity("https://example.com/article") == 1.0


def test_url_clarity_deducts_for_a_long_query():
    sf = _sf()
    assert sf._score_url_clarity("https://example.com/?q=" + "x" * 60) == 0.85
    assert sf._score_url_clarity("https://example.com/?q=" + "x" * 120) == 0.7


def test_url_clarity_deducts_once_for_tracking_params():
    sf = _sf()
    assert sf._score_url_clarity("https://example.com/a?utm_source=x") == 0.8
    # several tracking params still only cost one deduction
    assert sf._score_url_clarity("https://example.com/a?utm_source=x&fbclid=y") == 0.8


def test_url_clarity_deducts_for_a_very_long_path():
    sf = _sf()
    assert sf._score_url_clarity("https://example.com/" + "a" * 250) == 0.8


def test_url_clarity_floor_is_three_tenths_for_an_extreme_url():
    """The deductions cap out at 0.7: query length only costs one band.

    A long query (-0.3), tracking params (-0.2) and a long path (-0.2)
    are the three possible penalties, so 0.3 is the minimum.
    """
    sf = _sf()
    url = "https://example.com/" + "a" * 300 + "?" + "q=" + "x" * 200 + "&utm_source=y"
    # float arithmetic leaves 0.29999999999999993 — round before comparing
    assert round(sf._score_url_clarity(url), 6) == 0.3


# ── _score_type_match ─────────────────────────────────────────────


def test_type_match_scores_known_types():
    sf = _sf()
    assert sf._score_type_match("wiki") == 1.0
    assert sf._score_type_match("pdf") == 0.9
    assert sf._score_type_match("arxiv") == 0.9
    assert sf._score_type_match("web") == 0.6
    assert sf._score_type_match("youtube") == 0.5


def test_type_match_of_an_unknown_type_is_neutral():
    assert _sf()._score_type_match("podcast") == 0.5


# ── _score_traceability ───────────────────────────────────────────


def test_traceability_needs_a_url_and_a_title():
    sf = _sf()
    assert sf._score_traceability({}) == 0.0
    assert sf._score_traceability({"url": "https://a.com"}) == 0.5
    assert sf._score_traceability({"title": "T"}) == 0.3
    assert sf._score_traceability({"url": "https://a.com", "title": "T"}) == 0.8


def test_traceability_credits_an_author():
    sf = _sf()
    assert sf._score_traceability(
        {"url": "https://a.com", "title": "T", "author": "A"}
    ) == 1.0


def test_traceability_accepts_owner_as_an_author_alias():
    sf = _sf()
    assert sf._score_traceability(
        {"url": "https://a.com", "title": "T", "owner": "O"}
    ) == 1.0


def test_traceability_treats_a_wiki_url_as_fully_traceable():
    sf = _sf()
    assert sf._score_traceability({"url": "wiki://Gold Mining", "title": "T"}) == 1.0


# ── _score_authority ──────────────────────────────────────────────


def test_authority_follows_the_domain_score():
    sf = _sf()
    assert sf._score_authority({"url": "https://arxiv.org/x"}) == 1.0
    assert sf._score_authority({"url": "https://unknown.example/x"}) == 0.5


def test_authority_adds_a_bonus_for_pdf_and_arxiv():
    sf = _sf()
    base = sf._score_authority({"url": "https://unknown.example/x"})
    assert sf._score_authority(
        {"url": "https://unknown.example/x", "source_type": "pdf"}
    ) == min(1.0, base + 0.1)
    assert sf._score_authority(
        {"url": "https://unknown.example/x", "source_type": "arxiv"}
    ) == min(1.0, base + 0.1)


def test_authority_gives_no_type_bonus_for_web():
    sf = _sf()
    assert sf._score_authority(
        {"url": "https://unknown.example/x", "source_type": "web"}
    ) == sf._score_authority({"url": "https://unknown.example/x"})


# ── _normalize_url ────────────────────────────────────────────────


def test_normalize_url_strips_scheme_case_and_trailing_slash():
    assert _sf()._normalize_url("HTTPS://WWW.Example.com/A/") == "example.com/a"


def test_normalize_url_cuts_at_a_tracking_parameter():
    """The cut happens *at* the tracking param — a surviving query prefix stays."""
    sf = _sf()
    assert sf._normalize_url("https://example.com/a?utm_source=x") == "example.com/a"
    assert sf._normalize_url("https://example.com/a?ref=x") == "example.com/a"
    assert sf._normalize_url("https://example.com/a?b=1&utm_source=x") == (
        "example.com/a?b=1"
    )


# ── _is_nav_page ──────────────────────────────────────────────────


def test_nav_page_detected_by_title_pattern():
    sf = _sf()
    assert sf._is_nav_page("Home | Example", "") is True
    assert sf._is_nav_page("Page Not Found", "") is True
    assert sf._is_nav_page("Skip to content", "") is True


def test_non_nav_title_is_not_a_nav_page():
    assert _sf()._is_nav_page("Gold Mining Overview", "some real content") is False


def test_nav_page_content_check_matches_phrases():
    """Keywords are phrases, matched as substrings rather than tokens."""
    sf = _sf()
    content = "Home Products About Us Contact Privacy Policy Terms of Service"
    assert sf._is_nav_page("Some Title", content) is True


def test_nav_page_needs_three_distinct_phrases():
    sf = _sf()
    # two phrases only
    assert sf._is_nav_page("Some Title", "Home About Us Products Pricing") is False
    # three phrases
    assert (
        sf._is_nav_page("Some Title", "Home About Us Contact Privacy Policy")
        is True
    )


def test_a_few_nav_keywords_in_real_content_is_not_a_nav_page():
    sf = _sf()
    content = "home contact " + " ".join(["real words"] * 20)
    assert sf._is_nav_page("Some Title", content) is False


def test_nav_content_heuristic_is_skipped_for_long_bodies():
    """Long bodies have already been through boilerplate removal.

    The same navigation-heavy text is ignored once it exceeds the
    short-body limit, because a real article's navigation share is ~0.
    """
    sf = _sf()
    nav = "Home About Us Contact Privacy Policy "
    assert sf._is_nav_page("Some Title", nav) is True
    padded = nav + "x" * SourceFilter.NAV_CONTENT_MAX_CHARS
    assert sf._is_nav_page("Some Title", padded) is False


# ── compute_quality_score ─────────────────────────────────────────


def test_quality_score_is_clamped_to_the_unit_range():
    sf = _sf()
    assert 0.0 <= sf.compute_quality_score({}) <= 1.0
    assert 0.0 <= sf.compute_quality_score(
        {"url": "https://arxiv.org/x", "content": "x" * 5000, "source_type": "wiki"}
    ) <= 1.0


def test_quality_score_rises_with_a_better_source():
    sf = _sf()
    poor = sf.compute_quality_score({"url": "", "content": "short"})
    rich = sf.compute_quality_score(
        {
            "url": "https://arxiv.org/abs/1",
            "content": "# Title\n- item\n" + "\n".join(["x" * 100] * 3) + "\nmore",
            "source_type": "wiki",
        }
    )
    assert rich > poor


def test_quality_score_falls_back_to_the_content_preview():
    sf = _sf()
    with_preview = sf.compute_quality_score(
        {"url": "https://arxiv.org/x", "content_preview": "y" * 3000}
    )
    without = sf.compute_quality_score({"url": "https://arxiv.org/x"})
    assert with_preview > without


# ── compute_evidence_score ────────────────────────────────────────


def test_evidence_score_is_clamped_to_the_unit_range():
    sf = _sf()
    assert 0.0 <= sf.compute_evidence_score({}) <= 1.0


def test_evidence_score_rises_with_a_traceable_authoritative_source():
    sf = _sf()
    poor = sf.compute_evidence_score({"url": "https://unknown.example/x"})
    good = sf.compute_evidence_score(
        {
            "url": "https://arxiv.org/abs/1",
            "title": "A Title",
            "author": "An Author",
            "content": "# T\n- i\n" + "\n".join(["x" * 100] * 3),
            "source_type": "arxiv",
        }
    )
    assert good > poor


def test_evidence_score_uses_the_quality_score_as_its_base():
    sf = _sf()
    source = {"url": "https://arxiv.org/abs/1", "title": "T"}
    base = sf.compute_quality_score(source)
    traceability = sf._score_traceability(source)
    authority = sf._score_authority(source)
    expected = round(min(1.0, max(0.0, base * 0.4 + traceability * 0.3 + authority * 0.3)), 3)
    assert sf.compute_evidence_score(source) == expected
