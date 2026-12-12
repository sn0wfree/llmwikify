"""Unit tests for the shared research config defaults and merge helper.

``BaseResearchConfig.DEFAULT`` is loaded from
``apps/research/config_defaults.yaml`` (immutable + mutable merged) and
``merge`` is the only supported way to derive a runtime config.
"""

from __future__ import annotations

from llmwikify.apps.research.base import (
    BaseResearchConfig,
    _load_research_defaults,
)

# ── defaults loading ─────────────────────────────────────────────


def test_defaults_are_loaded_from_the_yaml_file():
    defaults = _load_research_defaults()
    assert defaults
    assert isinstance(defaults, dict)


def test_defaults_are_the_same_object_as_the_class_attribute():
    assert BaseResearchConfig.DEFAULT == _load_research_defaults()


def test_defaults_contain_the_gate_thresholds():
    defaults = BaseResearchConfig.DEFAULT
    assert "gate_min_sources" in defaults
    assert "gate_enabled" in defaults


def test_defaults_are_not_empty():
    """A missing/broken yaml would silently produce an empty config."""
    assert len(BaseResearchConfig.DEFAULT) > 20


# ── merge ────────────────────────────────────────────────────────


def test_merge_without_overrides_returns_the_defaults():
    merged = BaseResearchConfig.merge()
    assert merged == BaseResearchConfig.DEFAULT


def test_merge_returns_a_fresh_copy():
    merged = BaseResearchConfig.merge()
    merged["gate_min_sources"] = 999
    assert BaseResearchConfig.DEFAULT["gate_min_sources"] != 999


def test_merge_applies_a_known_override():
    merged = BaseResearchConfig.merge({"gate_min_sources": 42})
    assert merged["gate_min_sources"] == 42


def test_merge_ignores_unknown_keys():
    merged = BaseResearchConfig.merge({"totally_unknown_key": 1})
    assert "totally_unknown_key" not in merged
    assert merged == BaseResearchConfig.DEFAULT


def test_merge_ignores_a_none_value():
    original = BaseResearchConfig.DEFAULT["gate_min_sources"]
    merged = BaseResearchConfig.merge({"gate_min_sources": None})
    assert merged["gate_min_sources"] == original


def test_merge_keeps_a_falsy_override():
    """Only ``None`` is ignored — 0 / False / "" are real values."""
    merged = BaseResearchConfig.merge({"gate_enabled": False})
    assert merged["gate_enabled"] is False


def test_merge_does_not_mutate_the_overrides_argument():
    overrides = {"gate_min_sources": 7}
    BaseResearchConfig.merge(overrides)
    assert overrides == {"gate_min_sources": 7}


def test_merge_handles_a_none_argument():
    assert BaseResearchConfig.merge(None) == BaseResearchConfig.DEFAULT


def test_merge_applies_several_overrides():
    merged = BaseResearchConfig.merge(
        {"gate_min_sources": 3, "max_react_rounds": 2, "unknown": 9}
    )
    assert merged["gate_min_sources"] == 3
    assert merged["max_react_rounds"] == 2
    assert "unknown" not in merged


def test_default_is_only_reachable_as_a_dict():
    """``DEFAULT`` is a plain dict — "read-only" is a convention, not enforced.

    The guard is that every caller goes through :meth:`merge`, which
    copies before applying overrides.
    """
    assert isinstance(BaseResearchConfig.DEFAULT, dict)
    assert BaseResearchConfig.merge() is not BaseResearchConfig.DEFAULT
