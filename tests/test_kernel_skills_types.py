"""Unit tests for the skill framework's core types.

``SkillResult`` / ``SkillAction`` / ``SkillContext`` are the contract every
skill handler is written against, so their constructors and validation
are pinned here.
"""

from __future__ import annotations

import pytest

from llmwikify.kernel.skills.types import SkillAction, SkillContext, SkillResult


async def _handler(args: dict, ctx: SkillContext) -> SkillResult:
    return SkillResult.ok({"echo": args})


# ── SkillResult ───────────────────────────────────────────────────


def test_ok_defaults_to_an_empty_payload():
    result = SkillResult.ok()
    assert result.status == "ok"
    assert result.data == {}
    assert result.error is None
    assert result.confirmation_id is None


def test_ok_carries_the_payload():
    assert SkillResult.ok({"a": 1}).data == {"a": 1}


def test_ok_treats_an_empty_payload_as_empty():
    assert SkillResult.ok({}).data == {}


def test_fail_records_the_message_and_extras():
    result = SkillResult.fail("boom", code=7, detail="x")
    assert result.status == "error"
    assert result.error == "boom"
    assert result.data == {"code": 7, "detail": "x"}


def test_fail_without_extras_has_empty_data():
    assert SkillResult.fail("boom").data == {}


def test_needs_confirmation_records_id_message_and_data():
    result = SkillResult.needs_confirmation("c-1", "please approve", path="/x")
    assert result.status == "needs_confirmation"
    assert result.confirmation_id == "c-1"
    assert result.error == "please approve"
    assert result.data == {"path": "/x"}


def test_needs_confirmation_uses_a_default_message():
    assert SkillResult.needs_confirmation("c-1").error == "User approval required"


def test_to_dict_omits_absent_optional_fields():
    assert SkillResult.ok({"a": 1}).to_dict() == {"status": "ok", "data": {"a": 1}}


def test_to_dict_includes_error_and_confirmation_id_when_set():
    result = SkillResult.needs_confirmation("c-1", "approve")
    payload = result.to_dict()
    assert payload["status"] == "needs_confirmation"
    assert payload["error"] == "approve"
    assert payload["confirmation_id"] == "c-1"


def test_to_dict_of_a_failure_carries_the_error():
    payload = SkillResult.fail("boom").to_dict()
    assert payload == {"status": "error", "data": {}, "error": "boom"}


def test_to_dict_is_json_serializable():
    import json

    payload = SkillResult.ok({"n": 1}).to_dict()
    assert json.loads(json.dumps(payload)) == payload


# ── SkillAction ───────────────────────────────────────────────────


def test_action_requires_a_handler():
    with pytest.raises(ValueError, match="requires a handler"):
        SkillAction(name="search", description="d")


def test_action_accepts_a_handler():
    action = SkillAction(name="search", description="d", handler=_handler)
    assert action.handler is _handler


def test_action_rejects_an_unknown_action_type():
    with pytest.raises(ValueError, match="action_type must be"):
        SkillAction(name="search", handler=_handler, action_type="delete")


@pytest.mark.parametrize("action_type", ["read", "write"])
def test_action_accepts_read_and_write(action_type):
    action = SkillAction(name="x", handler=_handler, action_type=action_type)
    assert action.action_type == action_type


def test_action_defaults_to_a_read_type_and_no_confirmation():
    action = SkillAction(name="x", handler=_handler)
    assert action.action_type == "read"
    assert action.requires_confirmation is False


def test_action_input_schema_defaults_to_an_empty_object():
    action = SkillAction(name="x", handler=_handler)
    assert action.input_schema == {"type": "object", "properties": {}, "required": []}


def test_action_qualified_name_is_the_action_name():
    """The skill name is filled in during registration; bare actions keep it."""
    assert SkillAction(name="search", handler=_handler).qualified_name == "search"


def test_action_defaults_for_tags_triggers_and_trigger_param():
    action = SkillAction(name="x", handler=_handler)
    assert action.tags == []
    assert action.triggers == []
    assert action.trigger_param == "question"


# ── SkillContext ──────────────────────────────────────────────────


def test_context_defaults_are_empty_and_none():
    ctx = SkillContext()
    assert ctx.wiki is None
    assert ctx.db is None
    assert ctx.config == {}
    assert ctx.session_id == ""


def test_with_overrides_returns_a_modified_copy():
    ctx = SkillContext(session_id="s1", config={"a": 1})
    other = ctx.with_overrides(session_id="s2")
    assert other.session_id == "s2"
    # the parent is untouched
    assert ctx.session_id == "s1"


def test_with_overrides_keeps_the_other_fields():
    ctx = SkillContext(session_id="s1", config={"a": 1})
    other = ctx.with_overrides(session_id="s2")
    assert other.config == {"a": 1}


def test_with_overrides_can_set_new_fields():
    ctx = SkillContext()
    other = ctx.with_overrides(wiki="W", db="D")
    assert other.wiki == "W"
    assert other.db == "D"
    assert ctx.wiki is None


def test_with_overrides_shares_the_config_object():
    """``dataclasses.replace`` is shallow — the config dict is shared."""
    ctx = SkillContext(config={"a": 1})
    other = ctx.with_overrides(session_id="s2")
    assert other.config is ctx.config
