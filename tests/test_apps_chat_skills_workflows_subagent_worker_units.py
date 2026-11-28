"""Unit tests for the subagent worker's prompt and JSON helpers.

``test_subagent_tool_loop.py`` covers the tool-loop dispatch; these pin
the prompt builders and the best-effort JSON extractor that turn a raw
model response into a result object.
"""

from __future__ import annotations

from llmwikify.apps.chat.skills.workflows.subagent_runner import SubagentRequest
from llmwikify.apps.chat.skills.workflows.subagent_worker import (
    _build_system_prompt,
    _build_user_prompt,
    _try_parse_json,
)


def _request(**overrides) -> SubagentRequest:
    kwargs = {
        "actor_name": "gatherer",
        "actor_prompt_source": "inline:'You gather'...",
        "actor_prompt_text": "You gather sources.",
        "actor_model": "m",
        "actor_tools": (),
        "actor_permission_mode": "default",
        "inputs": {"question": "gold mining"},
        "budget": {},
        "session_id": "s1",
        "worktree_path": None,
    }
    kwargs.update(overrides)
    return SubagentRequest(**kwargs)


# ── _try_parse_json ──────────────────────────────────────────────


def test_parse_accepts_a_bare_json_object():
    assert _try_parse_json('{"a": 1}') == {"a": 1}


def test_parse_accepts_surrounding_whitespace():
    assert _try_parse_json('  \n{"a": 1}\n ') == {"a": 1}


def test_parse_extracts_a_json_fenced_block():
    text = 'Here you go:\n```json\n{"a": 1}\n```\ndone'
    assert _try_parse_json(text) == {"a": 1}


def test_parse_extracts_a_fence_without_a_language_tag():
    text = '```\n{"a": 1}\n```'
    assert _try_parse_json(text) == {"a": 1}


def test_parse_returns_the_first_valid_object_when_the_greedy_match_fails():
    """The greedy ``{.*}`` spans from the first ``{`` to the last ``}`` and
    usually fails to parse; raw_decode then yields the first valid object.
    """
    text = 'intro {"a": 1} middle {"b": 2} outro'
    assert _try_parse_json(text) == {"a": 1}


def test_parse_falls_back_to_raw_decode_for_prose_prefaces():
    """Stage 4 scans for the first ``{`` that starts a valid object."""
    text = 'The answer is {"a": {"b": 2}} as requested.'
    assert _try_parse_json(text) == {"a": {"b": 2}}


def test_parse_skips_braces_that_do_not_open_valid_json():
    text = "not {json} here, but this {\"ok\": true} works"
    assert _try_parse_json(text) == {"ok": True}


def test_parse_returns_raw_text_when_nothing_parses():
    text = "just some prose with no object"
    assert _try_parse_json(text) == {"raw_text": text}


def test_parse_returns_raw_text_for_empty_input():
    assert _try_parse_json("") == {"raw_text": ""}


def test_parse_rejects_non_dict_json_at_the_top_level():
    """Only objects are results; arrays/scalars fall through to raw_text."""
    assert _try_parse_json("[1, 2, 3]") == {"raw_text": "[1, 2, 3]"}
    assert _try_parse_json("42") == {"raw_text": "42"}


def test_parse_ignores_a_fenced_non_dict_payload():
    """A fenced array must not be mistaken for the result object."""
    text = '```json\n[1, 2]\n```'
    assert _try_parse_json(text) == {"raw_text": text}


def test_parse_handles_unicode_content():
    assert _try_parse_json('{"name": "中文 / 🎉"}') == {"name": "中文 / 🎉"}


# ── _build_system_prompt ─────────────────────────────────────────


def test_system_prompt_starts_with_the_actor_prompt():
    prompt = _build_system_prompt(_request())
    assert prompt.startswith("You gather sources.")


def test_system_prompt_includes_the_isolation_notice():
    prompt = _build_system_prompt(_request())
    assert "isolated subagent" in prompt
    assert "single JSON object" in prompt


def test_system_prompt_mentions_accept_edits_mode():
    prompt = _build_system_prompt(_request(actor_permission_mode="acceptEdits"))
    assert "acceptEdits" in prompt
    assert "do not need approval" in prompt


def test_system_prompt_omits_accept_edits_for_default_mode():
    prompt = _build_system_prompt(_request(actor_permission_mode="default"))
    assert "acceptEdits" not in prompt


def test_system_prompt_mentions_the_worktree():
    prompt = _build_system_prompt(_request(worktree_path="/tmp/wt-1"))
    assert "/tmp/wt-1" in prompt
    assert "isolated git worktree" in prompt


def test_system_prompt_omits_the_worktree_section_when_absent():
    prompt = _build_system_prompt(_request(worktree_path=None))
    assert "git worktree" not in prompt


def test_system_prompt_lists_budget_entries():
    prompt = _build_system_prompt(_request(budget={"max_tokens": 500, "turns": 3}))
    assert "Budget for this run:" in prompt
    assert "  - max_tokens: 500" in prompt
    assert "  - turns: 3" in prompt


def test_system_prompt_omits_the_budget_section_when_empty():
    prompt = _build_system_prompt(_request(budget={}))
    assert "Budget for this run:" not in prompt


# ── _build_user_prompt ───────────────────────────────────────────


def test_user_prompt_embeds_the_inputs_as_json():
    prompt = _build_user_prompt(_request(inputs={"question": "gold mining"}))
    assert prompt.startswith("Inputs:")
    assert '"question": "gold mining"' in prompt


def test_user_prompt_insists_on_a_bare_json_object():
    prompt = _build_user_prompt(_request())
    assert "Return ONLY a JSON object" in prompt
    assert "No prose" in prompt


def test_user_prompt_preserves_unicode_inputs():
    prompt = _build_user_prompt(_request(inputs={"q": "中文"}))
    assert "中文" in prompt
