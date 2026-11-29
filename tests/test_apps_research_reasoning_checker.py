"""Unit tests for the rule-based reasoning-chain checker.

Each of the six dimensions is a pure function of the synthesis text (plus
sources / premises where relevant), so each is pinned separately, then
``check()`` locks the aggregation.
"""

from __future__ import annotations

from llmwikify.apps.research.reasoning_checker import ReasoningChecker


def _rc() -> ReasoningChecker:
    return ReasoningChecker()


# ── conclusion_evidence_alignment ────────────────────────────────


def test_alignment_of_empty_synthesis_is_zero():
    assert _rc()._check_alignment("", [], []) == 0.0


def test_alignment_scores_twice_the_cited_sentence_ratio():
    synthesis = "Gold rises. Cited here [[Source:a1]]. Another point."
    # 1 of 3 sentences cited → ratio 1/3 → 0.667
    assert round(_rc()._check_alignment(synthesis, [], []), 3) == 0.667


def test_alignment_caps_at_one():
    synthesis = "First [[Source:a]]. Second [Source:b]."
    assert _rc()._check_alignment(synthesis, [], []) == 1.0


def test_alignment_recognises_every_citation_form():
    rc = _rc()
    for marker in ("[[Source:a1]]", "[Source: a1]", "[Ref: a1]", "(Source: a1)", "(Ref: a1)"):
        assert rc._check_alignment(f"Claim {marker}.", [], []) == 1.0


def test_alignment_flags_a_low_citation_ratio_when_sources_exist():
    issues: list[dict[str, str]] = []
    _rc()._check_alignment("Gold rises. Silver falls.", [{"id": "a"}], issues)
    assert len(issues) == 1
    assert issues[0]["dimension"] == "conclusion_evidence_alignment"
    assert issues[0]["severity"] == "warning"


def test_alignment_stays_quiet_without_sources():
    issues: list[dict[str, str]] = []
    _rc()._check_alignment("Gold rises. Silver falls.", [], issues)
    assert issues == []


def test_alignment_does_not_flag_a_healthy_ratio():
    issues: list[dict[str, str]] = []
    _rc()._check_alignment("A [[Source:a]]. B [[Source:b]].", [{"id": "a"}], issues)
    assert issues == []


# ── logical_contradiction ────────────────────────────────────────


def test_contradiction_of_empty_text_is_zero():
    assert _rc()._check_contradiction("   ", []) == 0.0


def test_contradiction_is_neutral_without_a_reconciliation_marker():
    assert _rc()._check_contradiction("Gold rises and silver falls.", []) == 0.7


def test_contradiction_reaches_full_with_a_reconciliation_marker():
    rc = _rc()
    assert rc._check_contradiction("综合来看，两者各有优势。", []) == 1.0
    assert rc._check_contradiction("On balance, the evidence is mixed.", []) == 1.0


# ── causal_coverage ──────────────────────────────────────────────


def test_causal_without_markers_scores_low_and_raises_an_issue():
    issues: list[dict[str, str]] = []
    assert _rc()._check_causal("Gold rises. Silver falls.", issues) == 0.3
    assert issues[0]["dimension"] == "causal_coverage"
    assert issues[0]["severity"] == "info"


def test_causal_with_one_or_two_markers_scores_mid():
    assert _rc()._check_causal("因为需求上升，所以金价上涨。", []) == 0.6


def test_causal_with_three_markers_scores_full():
    text = "因为需求上升，所以金价上涨，因此矿企受益。"
    assert _rc()._check_causal(text, []) == 1.0


def test_causal_recognises_english_markers():
    assert _rc()._check_causal("Demand rises because supply falls.", []) == 0.6


# ── premise_evidence_alignment ───────────────────────────────────


def test_premises_without_stated_premises_is_neutral():
    assert _rc()._check_premises("any synthesis", [], {}, []) == 0.8


def test_premises_are_covered_by_token_overlap():
    clarification = {"premises": ["market demand grows"]}
    assert _rc()._check_premises("Demand is strong.", [], clarification, []) == 1.0


def test_premises_flag_uncovered_premises():
    issues: list[dict[str, str]] = []
    clarification = {"premises": ["market demand grows"]}
    score = _rc()._check_premises("Unrelated text.", [], clarification, issues)
    assert score == 0.0
    assert issues[0]["dimension"] == "premise_evidence_alignment"


def test_premises_requires_tokens_of_at_least_five_characters():
    """Short premise tokens cannot satisfy the overlap test."""
    clarification = {"premises": ["big oil"]}  # both tokens < 5 chars
    issues: list[dict[str, str]] = []
    assert _rc()._check_premises("big oil is strong", [], clarification, issues) == 0.0
    assert issues  # flagged as uncovered


def test_premises_score_is_capped_at_one():
    clarification = {"premises": ["market demand grows"]}
    assert _rc()._check_premises("market demand grows a lot", [], clarification, []) == 1.0


# ── assumption_visibility ────────────────────────────────────────


def test_assumptions_full_score_when_explicit():
    rc = _rc()
    assert rc._check_assumptions("假设利率保持不变。", []) == 1.0
    assert rc._check_assumptions("Given that rates stay flat.", []) == 1.0


def test_assumptions_mid_score_and_issue_when_missing():
    issues: list[dict[str, str]] = []
    assert _rc()._check_assumptions("Rates will stay flat.", issues) == 0.5
    assert issues[0]["dimension"] == "assumption_visibility"


# ── uncertainty_quantification ───────────────────────────────────


def test_uncertainty_full_with_two_markers():
    assert _rc()._check_uncertainty("可能上涨，大约 10%。", []) == 1.0


def test_uncertainty_mid_with_one_marker():
    assert _rc()._check_uncertainty("可能上涨。", []) == 0.7


def test_uncertainty_low_and_issue_without_markers():
    issues: list[dict[str, str]] = []
    assert _rc()._check_uncertainty("Gold will rise.", issues) == 0.4
    assert issues[0]["dimension"] == "uncertainty_quantification"


def test_uncertainty_recognises_english_markers():
    assert _rc()._check_uncertainty("It likely rises, roughly 10%.", []) == 1.0


# ── check() aggregation ──────────────────────────────────────────


def test_check_returns_all_six_dimensions():
    out = _rc().check("Gold rises.")
    assert set(out["scores"]) == set(ReasoningChecker.DIMENSIONS)
    assert len(out["scores"]) == 6


def test_check_aggregate_is_the_mean_of_the_dimensions():
    out = _rc().check("Gold rises.")
    expected = round(sum(out["scores"].values()) / 6, 3)
    assert out["aggregate_score"] == expected


def test_check_reports_the_method():
    assert _rc().check("x")["method"] == "rule_based"


def test_check_on_empty_input_still_returns_all_dimensions():
    out = _rc().check("")
    assert set(out["scores"]) == set(ReasoningChecker.DIMENSIONS)
    assert out["scores"]["conclusion_evidence_alignment"] == 0.0


def test_check_collects_issues_from_several_dimensions():
    out = _rc().check("Gold rises.", evidence_sources=[{"id": "a"}])
    dimensions = {issue["dimension"] for issue in out["issues"]}
    # no citations, no causal words, no assumptions, no uncertainty markers
    assert "conclusion_evidence_alignment" in dimensions
    assert "causal_coverage" in dimensions
    assert "assumption_visibility" in dimensions
    assert "uncertainty_quantification" in dimensions


def test_check_scores_a_well_formed_analysis_higher():
    rc = _rc()
    weak = rc.check("Gold rises.", evidence_sources=[{"id": "a"}])["aggregate_score"]
    strong = rc.check(
        "因为需求上升，所以金价上涨 [[Source:a1]]。"
        "因此矿企受益 [[Source:a2]]。"
        "假设利率不变，金价可能上涨约 10%。"
        "综合来看，趋势偏正面。",
        evidence_sources=[{"id": "a"}, {"id": "b"}],
        clarification={"premises": ["demand rises"]},
    )["aggregate_score"]
    assert strong > weak


def test_every_issue_carries_dimension_severity_and_message():
    out = _rc().check("Gold rises.", evidence_sources=[{"id": "a"}])
    for issue in out["issues"]:
        assert set(issue) == {"dimension", "severity", "message"}
        assert issue["severity"] in {"info", "warning"}
