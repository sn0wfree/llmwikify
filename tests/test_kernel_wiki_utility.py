"""Unit tests for ``WikiUtilityMixin``'s pure helpers.

These are the small utilities every wiki operation funnels through:
wikilink target parsing, slug generation, timestamps, version lookup
and file-type detection.
"""

from __future__ import annotations

import re

from llmwikify.kernel.wiki.mixins.core.utility import WikiUtilityMixin

# ── _parse_wikilink_target ───────────────────────────────────────


def test_wikilink_target_strips_an_alias():
    assert WikiUtilityMixin._parse_wikilink_target("Target|Display") == "Target"


def test_wikilink_target_strips_a_section():
    assert WikiUtilityMixin._parse_wikilink_target("Target#Section") == "Target"


def test_wikilink_target_strips_alias_and_section_together():
    assert (
        WikiUtilityMixin._parse_wikilink_target("Target#Section|Display") == "Target"
    )


def test_wikilink_target_trims_surrounding_whitespace():
    assert WikiUtilityMixin._parse_wikilink_target("  Target  ") == "Target"


def test_wikilink_target_passes_a_plain_name_through():
    assert WikiUtilityMixin._parse_wikilink_target("Target") == "Target"


def test_wikilink_target_of_an_empty_string_is_empty():
    assert WikiUtilityMixin._parse_wikilink_target("") == ""


def test_wikilink_target_keeps_only_the_first_alias_segment():
    assert WikiUtilityMixin._parse_wikilink_target("A|B|C") == "A"


# ── _slugify ─────────────────────────────────────────────────────


def test_slugify_lowercases_and_hyphenates_spaces():
    assert WikiUtilityMixin._slugify("Hello World") == "hello-world"


def test_slugify_strips_punctuation():
    assert WikiUtilityMixin._slugify("Gold! Mining?") == "gold-mining"


def test_slugify_collapses_runs_of_separators():
    assert WikiUtilityMixin._slugify("a   b") == "a-b"
    assert WikiUtilityMixin._slugify("a---b") == "a-b"


def test_slugify_keeps_underscores():
    assert WikiUtilityMixin._slugify("gold_mining") == "gold_mining"


def test_slugify_trims_the_input_first():
    assert WikiUtilityMixin._slugify("  Hello World  ") == "hello-world"


def test_slugify_of_an_empty_string_is_empty():
    assert WikiUtilityMixin._slugify("") == ""


def test_slugify_differs_from_the_tool_registry_variant():
    """The two slug helpers in the codebase are deliberately different.

    ``WikiUtilityMixin`` keeps word characters (underscores, CJK) and drops
    punctuation; ``WikiToolRegistry`` keeps CJK but drops underscores and
    falls back to "untitled".
    """
    from llmwikify.apps.wiki.tool_registry import WikiToolRegistry

    text = "金矿 Mining"
    assert WikiUtilityMixin._slugify(text) == "金矿-mining"
    assert WikiToolRegistry._slugify(text) == "金矿-mining"

    assert WikiUtilityMixin._slugify("a_b") == "a_b"
    assert WikiToolRegistry._slugify("a_b") == "a-b"


# ── _now ─────────────────────────────────────────────────────────


def test_now_is_an_iso_timestamp_ending_in_z():
    stamp = WikiUtilityMixin._now()
    assert stamp.endswith("Z")
    assert "+00:00" not in stamp
    # parseable as ISO-8601 once the Z is expanded
    from datetime import datetime

    assert datetime.fromisoformat(stamp.replace("Z", "+00:00"))


# ── _get_version ─────────────────────────────────────────────────


def test_get_version_returns_a_non_empty_string():
    version = WikiUtilityMixin._get_version()
    assert isinstance(version, str)
    assert version
    assert re.fullmatch(r"\d+\.\d+\.\d+.*", version) or version == "0.0.0"


# ── _detect_file_type ────────────────────────────────────────────


def test_detect_file_type_maps_known_extensions():
    detect = WikiUtilityMixin._detect_file_type
    assert detect("a.md") == "markdown"
    assert detect("a.markdown") == "markdown"
    assert detect("a.pdf") == "pdf"
    assert detect("a.txt") == "text"
    assert detect("a.html") == "html"
    assert detect("a.htm") == "html"
    assert detect("a.csv") == "csv"
    assert detect("a.json") == "json"
    assert detect("a.xml") == "xml"
    assert detect("a.docx") == "docx"
    assert detect("a.doc") == "doc"


def test_detect_file_type_is_case_insensitive():
    assert WikiUtilityMixin._detect_file_type("A.MD") == "markdown"
    assert WikiUtilityMixin._detect_file_type("A.PDF") == "pdf"


def test_detect_file_type_of_an_unknown_extension_is_unknown():
    assert WikiUtilityMixin._detect_file_type("a.zip") == "unknown"


def test_detect_file_type_of_a_file_without_extension_is_unknown():
    assert WikiUtilityMixin._detect_file_type("README") == "unknown"
