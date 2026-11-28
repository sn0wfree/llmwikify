"""Unit tests for the LAL workflow DSL's dataclass validation.

Every ``__post_init__`` guard is pinned here — these raise
``WorkflowValidationError`` / ``WorkflowParseError`` before anything is
run, so they are the contract the YAML parser and any hand-built spec
must honour. Parsing happy paths live in
``tests/test_apps_chat_skills_workflows_dsl.py``.
"""

from __future__ import annotations

import pytest

from llmwikify.apps.chat.skills.workflows.dag import (
    ActorSpec,
    BudgetSpec,
    FanOutSpec,
    InputsSpec,
    LimitsSpec,
    PhaseSpec,
    WorkflowParseError,
    WorkflowSpec,
    WorkflowValidationError,
    _require,
)

# ── ActorSpec ────────────────────────────────────────────────────


def test_actor_accepts_either_prompt_source():
    assert ActorSpec(name="a", prompt_file="p.md").prompt_file == "p.md"
    assert ActorSpec(name="a", system_prompt="x").system_prompt == "x"


def test_actor_requires_one_prompt_source():
    with pytest.raises(WorkflowValidationError, match="prompt_file or system_prompt"):
        ActorSpec(name="a")


def test_actor_rejects_both_prompt_sources():
    with pytest.raises(WorkflowValidationError, match="mutually exclusive"):
        ActorSpec(name="a", prompt_file="p.md", system_prompt="x")


def test_actor_rejects_max_turns_below_one():
    with pytest.raises(WorkflowValidationError, match="max_turns must be >= 1"):
        ActorSpec(name="a", system_prompt="x", max_turns=0)
    with pytest.raises(WorkflowValidationError, match="max_turns must be >= 1"):
        ActorSpec(name="a", system_prompt="x", max_turns=-3)


def test_actor_accepts_max_turns_of_one():
    assert ActorSpec(name="a", system_prompt="x", max_turns=1).max_turns == 1


def test_actor_prompt_source_reports_a_file():
    actor = ActorSpec(name="a", prompt_file="prompts/x.md")
    assert actor.effective_prompt_source == "file:prompts/x.md"


def test_actor_prompt_source_reports_an_inline_snippet():
    actor = ActorSpec(name="a", system_prompt="y" * 200)
    source = actor.effective_prompt_source
    assert source.startswith("inline:")
    # the snippet is capped at 60 chars
    assert "y" * 61 not in source


def test_actor_prompt_source_flattens_newlines_in_snippets():
    actor = ActorSpec(name="a", system_prompt="line1\nline2\nline3")
    assert "\n" not in actor.effective_prompt_source


# ── FanOutSpec ───────────────────────────────────────────────────


def test_fan_out_requires_a_dollar_reference():
    with pytest.raises(WorkflowValidationError, match="must be a \\$-reference"):
        FanOutSpec(from_ref="plan.phases", id_prefix="g_", per_item_actor="a")


def test_fan_out_requires_a_non_empty_prefix():
    with pytest.raises(WorkflowValidationError, match="id_prefix must be non-empty"):
        FanOutSpec(from_ref="$plan.phases", id_prefix="", per_item_actor="a")


def test_fan_out_accepts_a_valid_spec():
    spec = FanOutSpec(from_ref="$plan.phases", id_prefix="g_", per_item_actor="a")
    assert spec.from_ref == "$plan.phases"


# ── PhaseSpec ────────────────────────────────────────────────────


def test_phase_accepts_a_minimal_definition():
    phase = PhaseSpec(id="p1", actor="a")
    assert phase.needs == ()
    assert phase.retry_attempts == 0


def test_phase_rejects_an_empty_id():
    with pytest.raises(WorkflowValidationError, match="phase id must be non-empty"):
        PhaseSpec(id="", actor="a")


def test_phase_rejects_a_missing_actor():
    with pytest.raises(WorkflowValidationError, match="actor is required"):
        PhaseSpec(id="p1", actor="")


def test_phase_rejects_fan_out_with_count():
    fan = FanOutSpec(from_ref="$i", id_prefix="g_", per_item_actor="a")
    with pytest.raises(WorkflowValidationError, match="mutually exclusive"):
        PhaseSpec(id="p1", actor="a", fan_out=fan, count=3)


def test_phase_rejects_count_greater_than_one_without_fan_out():
    with pytest.raises(WorkflowValidationError, match="count without fan_out"):
        PhaseSpec(id="p1", actor="a", count=2)


def test_phase_accepts_count_of_one_without_fan_out():
    assert PhaseSpec(id="p1", actor="a", count=1).count == 1


def test_phase_rejects_negative_retry_attempts():
    with pytest.raises(WorkflowValidationError, match="retry_attempts must be >= 0"):
        PhaseSpec(id="p1", actor="a", retry_attempts=-1)


def test_phase_rejects_negative_retry_backoff():
    with pytest.raises(
        WorkflowValidationError, match="retry_backoff_seconds must be >= 0"
    ):
        PhaseSpec(id="p1", actor="a", retry_backoff_seconds=-0.5)


def test_phase_accepts_zero_retry_backoff():
    assert PhaseSpec(id="p1", actor="a", retry_backoff_seconds=0).retry_backoff_seconds == 0


# ── BudgetSpec ───────────────────────────────────────────────────


def test_budget_defaults_are_sane():
    budget = BudgetSpec()
    assert budget.max_concurrent_agents == 8
    assert budget.max_total_tokens is None


def test_budget_rejects_zero_concurrency():
    with pytest.raises(WorkflowValidationError, match="max_concurrent_agents must be >= 1"):
        BudgetSpec(max_concurrent_agents=0)


def test_budget_warns_but_accepts_concurrency_above_sixteen():
    """Mirrors Claude Code's 16-agent limit: warn, do not reject."""
    budget = BudgetSpec(max_concurrent_agents=17)
    assert budget.max_concurrent_agents == 17


def test_budget_rejects_negative_token_ceiling():
    with pytest.raises(WorkflowValidationError, match="max_total_tokens must be >= 0"):
        BudgetSpec(max_total_tokens=-1)


def test_budget_allows_a_zero_token_ceiling():
    assert BudgetSpec(max_total_tokens=0).max_total_tokens == 0


# ── LimitsSpec ───────────────────────────────────────────────────


def test_limits_defaults_are_sane():
    limits = LimitsSpec()
    assert limits.max_total_agents == 100
    assert limits.max_phase_timeout_seconds == 1800
    assert limits.max_wallclock_seconds == 14400


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_total_agents", 0),
        ("max_phase_timeout_seconds", 0),
        ("max_wallclock_seconds", 0),
    ],
)
def test_limits_rejects_non_positive_bounds(field, value):
    with pytest.raises(WorkflowValidationError, match="must be >= 1"):
        LimitsSpec(**{field: value})


# ── InputsSpec ───────────────────────────────────────────────────


def test_inputs_accepts_the_object_type():
    assert InputsSpec().type == "object"


def test_inputs_rejects_a_non_object_type():
    with pytest.raises(WorkflowValidationError, match="must be 'object'"):
        InputsSpec(type="array")  # type: ignore[arg-type]


def test_inputs_rejects_a_required_key_missing_from_properties():
    with pytest.raises(WorkflowValidationError, match="not in properties"):
        InputsSpec(required=("q",))


def test_inputs_accepts_a_required_key_present_in_properties():
    spec = InputsSpec(
        properties={"q": {"type": "string"}}, required=("q",)
    )
    assert spec.required == ("q",)


# ── WorkflowSpec ─────────────────────────────────────────────────


def _spec(**overrides) -> WorkflowSpec:
    kwargs = {
        "name": "wf",
        "description": "d",
        "version": 1,
        "inputs": InputsSpec(),
        "actors": {"a": ActorSpec(name="a", system_prompt="x")},
        "phases": (PhaseSpec(id="p1", actor="a"),),
        "budget": BudgetSpec(),
        "limits": LimitsSpec(),
    }
    kwargs.update(overrides)
    return WorkflowSpec(**kwargs)


def test_workflow_accepts_a_minimal_definition():
    assert _spec().name == "wf"


def test_workflow_requires_a_name():
    with pytest.raises(WorkflowValidationError, match="name is required"):
        _spec(name="")


def test_workflow_requires_a_description():
    with pytest.raises(WorkflowValidationError, match="description is required"):
        _spec(description="")


def test_workflow_requires_at_least_one_actor():
    with pytest.raises(WorkflowValidationError, match="at least one actor"):
        _spec(actors={})


def test_workflow_requires_at_least_one_phase():
    with pytest.raises(WorkflowValidationError, match="at least one phase"):
        _spec(phases=())


# ── _require ─────────────────────────────────────────────────────


def test_require_returns_the_value_when_present():
    assert _require({"k": 5}, "k", "ctx") == 5


def test_require_raises_on_a_missing_key():
    with pytest.raises(WorkflowParseError, match="missing required key"):
        _require({}, "k", "ctx")


def test_require_names_the_context_in_the_error():
    with pytest.raises(WorkflowParseError, match="my-ctx"):
        _require({}, "k", "my-ctx")
