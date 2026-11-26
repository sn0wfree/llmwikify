"""Unit tests for the microcompact tool-result compactor.

Pure-function level: the marker format, the keep/skip rules, the
original-result cache and the stats counter. The runner-level behaviour
is covered by ``tests/test_apps_chat_agent_runner_v2.py``.
"""

from __future__ import annotations

import json

from llmwikify.apps.chat.agent.microcompact import (
    build_microcompact_fn,
    microcompact_serialize,
)
from llmwikify.apps.chat.agent.spec import ChatRunSpec


def _spec(**kwargs) -> ChatRunSpec:
    defaults = {
        "messages": [{"role": "user", "content": "x"}],
        "tool_registry": object(),
        "session_id": "s1",
        "microcompact": True,
        "microcompact_keep_chars": 100,
        "microcompact_compactable_tools": frozenset({"read_file", "exec"}),
    }
    defaults.update(kwargs)
    return ChatRunSpec(**defaults)


# ── serialisation ────────────────────────────────────────────────


def test_string_results_are_passed_through():
    spec = _spec()
    content, compacted, saved = microcompact_serialize("plain", "read_file", "c1", spec)
    assert content == "plain"
    assert compacted is False
    assert saved == 0


def test_structured_results_are_json_serialised():
    spec = _spec()
    content, compacted, _ = microcompact_serialize({"a": 1}, "read_file", "c1", spec)
    assert json.loads(content) == {"a": 1}
    assert compacted is False


# ── skip rules ────────────────────────────────────────────────────


def test_disabled_microcompact_never_compacts():
    spec = _spec(microcompact=False)
    content, compacted, saved = microcompact_serialize(
        "x" * 5000, "read_file", "c1", spec
    )
    assert compacted is False
    assert saved == 0
    assert len(content) == 5000


def test_tool_outside_the_compactable_set_is_untouched():
    spec = _spec()
    content, compacted, _ = microcompact_serialize(
        "x" * 5000, "write_page", "c1", spec
    )
    assert compacted is False
    assert len(content) == 5000


def test_result_at_the_keep_threshold_is_untouched():
    spec = _spec(microcompact_keep_chars=100)
    content, compacted, _ = microcompact_serialize(
        "x" * 100, "read_file", "c1", spec
    )
    assert compacted is False
    assert content == "x" * 100


def test_one_char_over_the_threshold_is_compacted():
    spec = _spec(microcompact_keep_chars=100)
    _, compacted, _ = microcompact_serialize("x" * 101, "read_file", "c1", spec)
    assert compacted is True


# ── marker format ─────────────────────────────────────────────────


def test_marker_carries_the_documented_fields():
    spec = _spec(microcompact_keep_chars=10)
    content, compacted, _ = microcompact_serialize(
        "0123456789ABCDEFGHIJ", "read_file", "call-42", spec
    )
    assert compacted is True
    assert content.startswith("[Tool result compacted]\n")
    assert "Tool: read_file\n" in content
    assert "Original: 20 chars\n" in content
    assert "Kept: 10 chars (head)\n" in content
    assert "tool_call_id: call-42\n" in content
    assert content.endswith("\n\n0123456789")


def test_marker_keeps_the_head_of_the_result():
    spec = _spec(microcompact_keep_chars=10)
    content, _, _ = microcompact_serialize(
        "0123456789ABCDEFGHIJ", "read_file", "c1", spec
    )
    assert "0123456789" in content
    assert "ABCDEFGHIJ" not in content


def test_chars_saved_is_the_reduction_against_the_original():
    spec = _spec(microcompact_keep_chars=10)
    original = "x" * 5000
    content, compacted, saved = microcompact_serialize(original, "read_file", "c1", spec)
    assert compacted is True
    assert saved == len(original) - len(content)
    assert saved > 0


def test_original_result_is_cached_for_inspection():
    spec = _spec(microcompact_keep_chars=10)
    payload = {"big": "y" * 5000}
    microcompact_serialize(payload, "read_file", "c1", spec)
    assert spec._compacted_results["c1"] is payload
    assert spec.compacted() == [("c1", payload)]


def test_compacted_results_are_not_cached_when_nothing_was_compacted():
    spec = _spec()
    microcompact_serialize("small", "read_file", "c1", spec)
    assert spec._compacted_results == {}


# ── build_microcompact_fn ─────────────────────────────────────────


def test_counter_aggregates_count_and_chars_saved():
    spec = _spec(microcompact_keep_chars=10)
    counter: dict[str, int] = {}
    fn = build_microcompact_fn(spec, counter)

    fn("x" * 500, "read_file", "c1")
    fn("x" * 800, "exec", "c2")

    assert counter["count"] == 2
    assert counter["chars_saved"] > 0


def test_counter_ignores_non_compacted_results():
    spec = _spec()
    counter: dict[str, int] = {}
    fn = build_microcompact_fn(spec, counter)
    fn("small", "read_file", "c1")
    assert "count" not in counter


def test_fn_works_without_a_counter():
    spec = _spec(microcompact_keep_chars=10)
    fn = build_microcompact_fn(spec)
    content, compacted, saved = fn("x" * 500, "read_file", "c1")
    assert compacted is True
    assert saved > 0
    assert content.startswith("[Tool result compacted]")


def test_fn_matches_the_direct_call():
    spec = _spec(microcompact_keep_chars=10)
    fn = build_microcompact_fn(spec)
    assert fn("x" * 500, "read_file", "c1") == microcompact_serialize(
        "x" * 500, "read_file", "c1", spec
    )
