"""Unit tests for the built-in slash commands.

These are the commands the chat input box handles before the LLM loop:
``/stop`` ``/help`` ``/clear`` ``/status`` ``/title`` ``/memory_dream``
``/goal``. The event shape and each handler's contract are pinned here.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from llmwikify.apps.chat.agent.builtin_commands import (
    _summarize_goal,
    clear_handler,
    command_done_event,
    help_handler,
    make_skill_ctx,
    register_builtin_commands,
    status_handler,
    stop_handler,
    title_handler,
)

# ── command_done_event ───────────────────────────────────────────


def test_event_has_the_wire_shape():
    ev = command_done_event("/help", True, "ok")
    assert ev == {
        "type": "command_done",
        "command": "/help",
        "ok": True,
        "message": "ok",
    }


def test_event_omits_data_when_none():
    assert "data" not in command_done_event("/x", True, "m", data=None)


def test_event_keeps_falsy_data_that_is_not_none():
    ev = command_done_event("/x", True, "m", data={})
    assert ev["data"] == {}
    ev = command_done_event("/x", True, "m", data=[])
    assert ev["data"] == []


def test_event_records_a_failure():
    ev = command_done_event("/title", False, "Usage")
    assert ev["ok"] is False


# ── make_skill_ctx ───────────────────────────────────────────────


def _cmd_ctx(**kwargs):
    defaults = {
        "session_id": "s1",
        "wiki_id": "w1",
        "db": "DB",
        "args": "",
        "ctx": None,
        "abort_event": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_make_skill_ctx_carries_the_session_id():
    stub = make_skill_ctx(_cmd_ctx(session_id="s9"))
    assert stub.session_id == "s9"


def test_make_skill_ctx_defaults_a_missing_session_id_to_empty():
    stub = make_skill_ctx(_cmd_ctx(session_id=None))
    assert stub.session_id == ""


def test_make_skill_ctx_only_attaches_db_when_asked():
    assert not hasattr(make_skill_ctx(_cmd_ctx()), "db")
    stub = make_skill_ctx(_cmd_ctx(), include_db=True)
    assert stub.db == "DB"


def test_make_skill_ctx_injects_the_memory_manager():
    stub = make_skill_ctx(_cmd_ctx(), memory_manager="MM")
    assert stub.config["memory_manager"] == "MM"


def test_make_skill_ctx_leaves_config_empty_without_a_manager():
    assert make_skill_ctx(_cmd_ctx()).config == {}


# ── _summarize_goal ──────────────────────────────────────────────


def _result(**data):
    return SimpleNamespace(data=data)


def test_summarize_goal_without_args_reports_no_active_goal():
    assert _summarize_goal("", _result(active=False)) == "No active goal"


def test_summarize_goal_without_args_shows_the_active_objective():
    out = _summarize_goal("", _result(active=True, goal={"objective": "ship v1"}))
    assert out == "Active: ship v1"


def test_summarize_goal_truncates_long_objectives():
    long = "x" * 200
    out = _summarize_goal("", _result(active=True, goal={"objective": long}))
    assert len(out) <= len("Active: ") + 100


def test_summarize_goal_done_reports_completion():
    out = _summarize_goal("done", _result(completed=True, objective="ship v1"))
    assert out == "Completed: ship v1"


def test_summarize_goal_done_accepts_a_recap_suffix():
    out = _summarize_goal("done shipped it", _result(completed=True, objective="v1"))
    assert out.startswith("Completed:")


def test_summarize_goal_done_without_a_goal_reports_the_reason():
    assert _summarize_goal("done", _result(completed=False, reason="no active goal")) == (
        "no active goal"
    )


def test_summarize_goal_done_without_a_reason_uses_a_fallback():
    assert _summarize_goal("done", _result(completed=False)) == "no active goal"


def test_summarize_goal_with_text_registers_the_objective():
    out = _summarize_goal("ship v1", _result(objective="ship v1"))
    assert out == "Goal registered: ship v1"


def test_summarize_goal_handles_a_result_without_data():
    assert _summarize_goal("", SimpleNamespace()) == "No active goal"


# ── handlers ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_stop_sets_the_abort_event():
    ev = SimpleNamespace(set=False)

    class _Abort:
        def set(self):
            ev.set = True

    out = await stop_handler(_cmd_ctx(abort_event=_Abort()))
    assert ev.set is True
    assert out["command"] == "/stop"
    assert out["ok"] is True


@pytest.mark.asyncio
async def test_stop_without_an_abort_event_still_succeeds():
    out = await stop_handler(_cmd_ctx(abort_event=None))
    assert out["ok"] is True


@pytest.mark.asyncio
async def test_help_lists_every_command():
    out = await help_handler(_cmd_ctx())
    for command in ("/stop", "/help", "/clear", "/status", "/title", "/goal"):
        assert command in out["message"]


@pytest.mark.asyncio
async def test_clear_calls_the_context_clear():
    class _Ctx:
        cleared = False

        def clear(self):
            self.cleared = True

    ctx = _Ctx()
    out = await clear_handler(_cmd_ctx(ctx=ctx))
    assert ctx.cleared is True
    assert out["message"] == "Context cleared"


@pytest.mark.asyncio
async def test_clear_tolerates_a_missing_context():
    out = await clear_handler(_cmd_ctx(ctx=None))
    assert out["ok"] is True


@pytest.mark.asyncio
async def test_status_reports_session_and_wiki():
    out = await status_handler(_cmd_ctx(session_id="s1", wiki_id="w1"))
    assert "session_id=s1" in out["message"]
    assert "wiki_id=w1" in out["message"]


@pytest.mark.asyncio
async def test_title_requires_an_argument():
    out = await title_handler(_cmd_ctx(args="   "))
    assert out["ok"] is False
    assert "Usage" in out["message"]


@pytest.mark.asyncio
async def test_title_updates_the_session_title():
    calls = []

    class _Db:
        def update_chat_session_title(self, sid, title):
            calls.append((sid, title))

    out = await title_handler(_cmd_ctx(db=_Db(), session_id="s1", args="New Title"))
    assert calls == [("s1", "New Title")]
    assert out["message"] == "Title set: New Title"


@pytest.mark.asyncio
async def test_title_swallows_a_db_error():
    class _Db:
        def update_chat_session_title(self, sid, title):
            raise RuntimeError("db down")

    out = await title_handler(_cmd_ctx(db=_Db(), session_id="s1", args="T"))
    assert out["ok"] is True


# ── registration ─────────────────────────────────────────────────


class _Router:
    def __init__(self):
        self.priority_cmds = []
        self.exact_cmds = []
        self.prefix_cmds = []

    def priority(self, name, handler):
        self.priority_cmds.append(name)
        return self

    def exact(self, name, handler):
        self.exact_cmds.append(name)
        return self

    def prefix(self, name, handler):
        self.prefix_cmds.append(name)
        return self


def test_registration_wires_all_seven_commands():
    router = register_builtin_commands(_Router())
    assert router.priority_cmds == ["/stop"]
    assert router.exact_cmds == ["/help", "/clear", "/status"]
    assert router.prefix_cmds == ["/title", "/memory_dream", "/goal"]


def test_registration_returns_the_router_for_chaining():
    router = _Router()
    assert register_builtin_commands(router) is router
