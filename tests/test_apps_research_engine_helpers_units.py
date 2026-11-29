"""Unit tests for the research engine's JSON repair and LLM-param resolution.

``_repair_truncated_json`` is the bracket/string-aware repairer behind
``safe_json_loads``; ``resolve_llm_params`` implements the 3-layer
priority chain for LLM call parameters.
"""

from __future__ import annotations

from llmwikify.apps.research.engine_helpers import (
    DEFAULT_LLM_PARAMS,
    _repair_truncated_json,
    resolve_llm_params,
)

# ── _repair_truncated_json ───────────────────────────────────────


def test_repair_preserves_complete_values_including_the_tail():
    """Closing brackets on the full text keeps every complete value.

    Regression: the repairer used to cut at the last comma, silently
    dropping the tail (``2`` here, or a whole subtree when the cut
    landed inside a nested object).
    """
    assert _repair_truncated_json('{"a": 1, "b": [1, 2, 3]}') == {
        "a": 1,
        "b": [1, 2, 3],
    }
    assert _repair_truncated_json('{"items": ["x", "y", "z"') == {
        "items": ["x", "y", "z"]
    }


def test_repair_rescues_a_complete_nested_subtree():
    """The whole ``b`` subtree is complete; only its closers are missing.

    Regression: cutting at the last comma used to discard ``b`` entirely.
    """
    out = _repair_truncated_json('{"a": 1, "b": {"c": {"d": 2')
    assert out == {"a": 1, "b": {"c": {"d": 2}}}


def test_repair_rescues_a_truncated_report_payload():
    """The realistic shape: a summary plus an array of findings."""
    raw = '{"summary": "ok", "findings": [{"t": "a"}, {"t": "b"}, {"t": "c"'
    assert _repair_truncated_json(raw) == {
        "summary": "ok",
        "findings": [{"t": "a"}, {"t": "b"}, {"t": "c"}],
    }


def test_repair_leaves_a_complete_object_untouched():
    assert _repair_truncated_json('{"a": 1, "b": 2}') == {"a": 1, "b": 2}
    assert _repair_truncated_json('{"a": 1}') == {"a": 1}


def test_repair_closes_a_truncated_object_after_a_complete_pair():
    """A dangling trailing comma forces the last-comma fallback."""
    out = _repair_truncated_json('{"a": 1, "b": 2, "c": 3,')
    assert out == {"a": 1, "b": 2, "c": 3}


def test_repair_closes_a_truncated_nested_array():
    out = _repair_truncated_json('{"a": [1, 2,')
    assert out == {"a": [1, 2]}


def test_repair_closes_an_unterminated_string():
    out = _repair_truncated_json('{"a": "unfinished')
    assert out == {"a": "unfinished"}


def test_repair_keeps_the_complete_part_of_a_truncated_string():
    """Only the open string is closed; the earlier pair survives intact."""
    out = _repair_truncated_json('{"a": "done", "b": "unfinis')
    assert out == {"a": "done", "b": "unfinis"}


def test_repair_handles_escaped_quotes_inside_strings():
    """A ``\\"`` must not flip the in-string state."""
    out = _repair_truncated_json('{"a": "say \\"hi\\" and more')
    assert out == {"a": 'say "hi" and more'}


def test_repair_handles_escaped_backslashes():
    out = _repair_truncated_json('{"a": "path\\\\and more')
    assert out == {"a": "path\\and more"}


def test_repair_survives_a_trailing_lone_backslash():
    """A cut that lands right after ``\\`` must not eat the closing quote.

    Regression: the added quote was escaped by the dangling backslash,
    so the whole response used to fail to parse.
    """
    raw = '{"a": "x' + chr(92)
    assert _repair_truncated_json(raw) == {"a": "x" + chr(92)}


def test_repair_survives_a_cut_inside_an_escape_sequence():
    raw = '{"note": "line1' + chr(92) + "nline2" + chr(92)
    out = _repair_truncated_json(raw)
    assert out is not None
    assert out["note"].startswith("line1\nline2")
    assert out["note"].endswith(chr(92))


def test_repair_closes_both_string_and_brackets_when_needed():
    out = _repair_truncated_json('{"a": 1, "b": {"c": "tail')
    assert out == {"a": 1, "b": {"c": "tail"}}


def test_repair_uses_the_fallback_when_there_is_no_comma():
    """No comma-separated safe point -> close whatever is still open."""
    assert _repair_truncated_json("[1") == [1]
    # `{"a"` closes to `{"a"}`, which is not valid JSON -> None
    assert _repair_truncated_json('{"a"') is None


def test_repair_returns_none_for_unrepairable_input():
    assert _repair_truncated_json("not json at all") is None
    assert _repair_truncated_json("") is None
    assert _repair_truncated_json("{} garbage") is None


def test_repair_returns_none_when_closing_does_not_parse():
    """A bare word cannot be turned into valid JSON by closing brackets."""
    assert _repair_truncated_json("hello") is None


def test_repair_truncates_at_the_last_complete_pair():
    """A half-written pair is dropped rather than guessed at."""
    out = _repair_truncated_json('{"a": 1, "b": 2, "c": ')
    assert out == {"a": 1, "b": 2}


def test_repair_handles_top_level_arrays():
    assert _repair_truncated_json("[1, 2, 3,") == [1, 2, 3]


def test_repair_handles_a_truncated_second_element():
    out = _repair_truncated_json('{"a": 1, "b": {"x": 1}, "c": {"y": ')
    assert out == {"a": 1, "b": {"x": 1}}


# ── resolve_llm_params ───────────────────────────────────────────


class _Registry:
    def __init__(self, params: dict[str, dict]):
        self._params = params

    def get_api_params(self, name: str) -> dict:
        return self._params.get(name, {})


def test_defaults_come_from_the_safety_net():
    params = resolve_llm_params(None, None, "research_plan")
    assert params == DEFAULT_LLM_PARAMS
    assert params["max_tokens"] == 2048
    assert params["temperature"] == 0.3
    assert params["json_mode"] is False


def test_registry_layer_overrides_the_defaults():
    reg = _Registry({"research_plan": {"max_tokens": 4096}})
    params = resolve_llm_params(reg, None, "research_plan")
    assert params["max_tokens"] == 4096
    assert params["temperature"] == DEFAULT_LLM_PARAMS["temperature"]


def test_config_layer_overrides_the_registry():
    reg = _Registry({"research_plan": {"max_tokens": 4096}})
    config = {"llm_params": {"research_plan": {"max_tokens": 7777}}}
    params = resolve_llm_params(reg, config, "research_plan", config_section="llm_params")
    assert params["max_tokens"] == 7777


def test_config_layer_is_skipped_without_a_section():
    reg = _Registry({"research_plan": {"max_tokens": 4096}})
    config = {"llm_params": {"research_plan": {"max_tokens": 7777}}}
    params = resolve_llm_params(reg, config, "research_plan", config_section=None)
    assert params["max_tokens"] == 4096


def test_config_layer_is_skipped_when_the_prompt_is_absent():
    reg = _Registry({"research_plan": {"max_tokens": 4096}})
    config = {"llm_params": {"other_prompt": {"max_tokens": 7777}}}
    params = resolve_llm_params(reg, config, "research_plan", config_section="llm_params")
    assert params["max_tokens"] == 4096


def test_a_partial_config_value_falls_back_per_param():
    reg = _Registry({"research_plan": {"max_tokens": 4096, "temperature": 0.9}})
    config = {"llm_params": {"research_plan": {"max_tokens": 7777}}}
    params = resolve_llm_params(reg, config, "research_plan", config_section="llm_params")
    assert params["max_tokens"] == 7777
    assert params["temperature"] == 0.9
    assert params["json_mode"] is DEFAULT_LLM_PARAMS["json_mode"]


def test_unknown_prompt_falls_back_to_the_defaults():
    reg = _Registry({})
    params = resolve_llm_params(reg, None, "no_such_prompt")
    assert params == DEFAULT_LLM_PARAMS
