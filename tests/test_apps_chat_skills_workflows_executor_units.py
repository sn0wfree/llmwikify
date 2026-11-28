"""Unit tests for ``WorkflowExecutor``'s pure helpers.

Covers the whitelisted ``skip_if`` evaluator, the phase-status
summary builder and the run-id format. The DSL parser and the
$-reference resolver are covered by ``test_apps_chat_skills_workflows_*``.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from llmwikify.apps.chat.skills.workflows.executor import (
    WorkflowExecutor,
    WorkflowInputs,
    WorkflowRunResult,
    _eval_int_compare,
)


def _executor(*, inputs=None, outputs=None, completed=(), failed=(), skipped=(),
              live=None) -> WorkflowExecutor:
    """An executor that skips __init__ — only the state these helpers read."""
    exc = WorkflowExecutor.__new__(WorkflowExecutor)
    exc.inputs = WorkflowInputs(data=inputs or {})
    exc._outputs = outputs or {}
    exc._completed = set(completed)
    exc._failed = set(failed)
    exc._skipped = set(skipped)
    phases = live if live is not None else {}
    exc.dag = SimpleNamespace(
        topological_order=list(phases), phases_by_id=dict(phases)
    )
    exc._live_phases = dict(phases)
    return exc


def _phase(phase_id: str, skip_if: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=phase_id, skip_if=skip_if)


# ── _eval_int_compare ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("op", "actual", "expected", "want"),
    [
        ("<", 0, 1, True),
        ("<", 1, 1, False),
        ("<=", 1, 1, True),
        ("<=", 2, 1, False),
        (">", 2, 1, True),
        (">", 1, 1, False),
        (">=", 1, 1, True),
        (">=", 0, 1, False),
        ("==", 3, 3, True),
        ("==", 3, 4, False),
        ("!=", 3, 4, True),
        ("!=", 3, 3, False),
    ],
)
def test_eval_int_compare_covers_the_whitelisted_operators(op, actual, expected, want):
    assert _eval_int_compare(actual, op, expected) is want


def test_eval_int_compare_rejects_unknown_operators():
    assert _eval_int_compare(1, "~~", 1) is False
    assert _eval_int_compare(1, "", 1) is False


# ── _should_skip ────────────────────────────────────────────────


def test_should_skip_is_false_without_a_condition():
    assert _executor()._should_skip(_phase("p1")) is False


def test_should_skip_evaluates_len_of_a_list_input():
    exc = _executor(inputs={"items": [1, 2, 3]})
    assert exc._should_skip(_phase("p1", "len($inputs.items) > 2")) is True
    assert exc._should_skip(_phase("p1", "len($inputs.items) > 5")) is False


def test_should_skip_evaluates_len_of_a_phase_output():
    exc = _executor(outputs={"gather": ["a", "b"]})
    assert exc._should_skip(_phase("p1", "len($gather) >= 2")) is True


def test_should_skip_treats_a_missing_key_as_empty():
    """An unresolvable ref yields no length, which counts as 0."""
    exc = _executor(inputs={})
    assert exc._should_skip(_phase("p1", "len($inputs.missing) == 0")) is True
    assert exc._should_skip(_phase("p1", "len($inputs.missing) > 0")) is False


def test_should_skip_ignores_unparseable_expressions():
    """Anything outside the whitelisted ``len(...)`` form must not skip."""
    exc = _executor(inputs={"items": []})
    assert exc._should_skip(_phase("p1", "os.system('rm -rf /')")) is False
    assert exc._should_skip(_phase("p1", "len($inputs.items) > 2 && True")) is False


def test_should_skip_rejects_non_list_values():
    """Only lists have a length; scalars are treated as empty."""
    exc = _executor(inputs={"items": "not-a-list"})
    assert exc._should_skip(_phase("p1", "len($inputs.items) == 0")) is True


# ── _phase_summaries ─────────────────────────────────────────────


def test_phase_summaries_classify_dag_phases():
    exc = _executor(
        completed={"a", "b"},
        failed={"c"},
        skipped={"d"},
        live={"a": _phase("a"), "b": _phase("b"), "c": _phase("c"), "d": _phase("d"),
              "e": _phase("e")},
    )
    exc.dag.topological_order = ["a", "b", "c", "d", "e"]
    status = {s["phase_id"]: s["status"] for s in exc._phase_summaries()}
    assert status == {
        "a": "complete",
        "b": "complete",
        "c": "failed",
        "d": "skipped",
        "e": "pending",
    }


def test_phase_summaries_append_materialized_fanout_instances():
    """Instances not in the DAG are reported after the DAG phases."""
    exc = _executor(live={"p1": _phase("p1")}, completed={"p1"})
    exc.dag.topological_order = ["p1"]
    exc.dag.phases_by_id = {"p1": _phase("p1")}
    # A materialized fan-out instance that is not part of the original DAG.
    exc._live_phases["p1__1"] = _phase("p1__1")
    exc._completed.add("p1__1")

    summaries = exc._phase_summaries()
    assert [s["phase_id"] for s in summaries] == ["p1", "p1__1"]
    assert summaries[-1]["status"] == "complete"


def test_phase_summaries_preserve_dag_order():
    exc = _executor(live={"b": _phase("b"), "a": _phase("a")})
    exc.dag.topological_order = ["b", "a"]
    assert [s["phase_id"] for s in exc._phase_summaries()] == ["b", "a"]


# ── run id and result payload ────────────────────────────────────


def test_new_run_id_has_the_documented_prefix_and_shape():
    exc = _executor()
    run_id = exc._new_run_id()
    assert re.fullmatch(r"wf_\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}_[0-9a-f]{8}", run_id)


def test_new_run_id_is_unique_per_call():
    exc = _executor()
    ids = {exc._new_run_id() for _ in range(5)}
    assert len(ids) == 5


def test_workflow_inputs_gets_with_a_default():
    inputs = WorkflowInputs(data={"a": 1})
    assert inputs.get("a") == 1
    assert inputs.get("missing") is None
    assert inputs.get("missing", "fallback") == "fallback"


def test_workflow_run_result_to_dict_round_trips_the_fields():
    result = WorkflowRunResult(
        run_id="wf_1",
        status="ok",
        outputs={"p1": {"x": 1}},
        total_tokens_used=10,
        total_agents_spawned=2,
        duration_seconds=1.5,
        phase_summaries=[{"phase_id": "p1", "status": "complete"}],
    )
    payload = result.to_dict()
    assert payload["run_id"] == "wf_1"
    assert payload["status"] == "ok"
    assert payload["outputs"] == {"p1": {"x": 1}}
    assert payload["total_tokens_used"] == 10
    assert payload["total_agents_spawned"] == 2
    assert payload["duration_seconds"] == 1.5
    assert payload["phase_summaries"] == [{"phase_id": "p1", "status": "complete"}]
