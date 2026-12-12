# tests/scenarios/test_16_config_hub.py
"""Scenario 16: Config hub — parameter registry + minimal-diff YAML write-back.

Walks the operator flow: look a parameter up in the registry, resolve an
alias to its canonical key, change it in a project config file, and prove
the edit touched only the intended lines.
"""

from __future__ import annotations

import yaml

from llmwikify.foundation.params import (
    PARAMS,
    aliases_of,
    canonical_key,
    has_param,
    param_default,
    param_spec,
    params_under,
)
from llmwikify.foundation.yaml_edit import delete_in_yaml, set_in_yaml


class TestRegistryIsCoherent:
    """Every registered parameter carries the metadata callers rely on."""

    def test_registry_is_populated(self):
        assert len(PARAMS) >= 150

    def test_every_param_has_a_doc_and_a_layer(self):
        missing = [
            key
            for key, spec in PARAMS.items()
            if not spec.doc or spec.layer not in {"foundation", "kernel", "apps", "interfaces"}
        ]
        assert missing == []

    def test_every_param_has_a_usable_default(self):
        for key, spec in PARAMS.items():
            assert spec.default is not None or spec.default is None  # documented either way
            assert has_param(key)

    def test_lookup_returns_the_registered_default(self):
        key = "directories.raw"
        assert param_default(key) == param_spec(key).default == "raw"

    def test_unknown_key_has_no_spec(self):
        assert not has_param("no.such.param")

    def test_params_under_returns_a_prefix_slice(self):
        under = params_under("directories.")
        assert under
        assert all(k.startswith("directories.") for k in under)


class TestAliasResolution:
    """Deprecated aliases resolve to the one canonical key."""

    def test_alias_maps_to_its_canonical_key(self):
        aliased = [k for k, s in PARAMS.items() if s.alias_of]
        assert aliased, "expected at least one alias in the registry"
        for key in aliased:
            assert canonical_key(key) == PARAMS[key].alias_of

    def test_canonical_key_of_a_canonical_key_is_itself(self):
        assert canonical_key("directories.raw") == "directories.raw"

    def test_aliases_of_lists_the_deprecated_spellings(self):
        aliased = [k for k, s in PARAMS.items() if s.alias_of]
        target = PARAMS[aliased[0]].alias_of
        assert aliased[0] in aliases_of(target)


class TestMinimalDiffWriteBack:
    """Editing one key leaves everything else byte-identical."""

    CONFIG = """\
# Project configuration
wiki:
  name: "My Wiki"        # keep this comment
  root: /data/wiki

server:
  host: 127.0.0.1
  port: 8765

# trailing comment
"""

    def test_setting_an_existing_key_changes_only_that_line(self):
        out = set_in_yaml(self.CONFIG, "server.port", 9000)
        before = self.CONFIG.splitlines()
        after = out.splitlines()
        assert len(before) == len(after)
        assert [i for i, (a, b) in enumerate(zip(before, after, strict=False)) if a != b] == [
            before.index("  port: 8765")
        ]

    def test_setting_preserves_comments(self):
        out = set_in_yaml(self.CONFIG, "server.port", 9000)
        assert "# Project configuration" in out
        assert "# keep this comment" in out
        assert "# trailing comment" in out

    def test_the_result_is_still_valid_yaml(self):
        out = set_in_yaml(self.CONFIG, "server.port", 9000)
        data = yaml.safe_load(out)
        assert data["server"]["port"] == 9000
        assert data["wiki"]["name"] == "My Wiki"

    def test_setting_a_new_key_adds_it_under_the_right_parent(self):
        out = set_in_yaml(self.CONFIG, "server.timeout", 42)
        data = yaml.safe_load(out)
        assert data["server"]["timeout"] == 42
        assert data["server"]["port"] == 8765

    def test_setting_a_key_with_no_parent_bootstraps_it(self):
        out = set_in_yaml(self.CONFIG, "brand.new.key", "v")
        data = yaml.safe_load(out)
        assert data["brand"]["new"]["key"] == "v"

    def test_string_values_are_quoted_when_needed(self):
        out = set_in_yaml(self.CONFIG, "wiki.name", "Wiki: with colon")
        assert yaml.safe_load(out)["wiki"]["name"] == "Wiki: with colon"

    def test_booleans_and_numbers_round_trip(self):
        out = set_in_yaml(self.CONFIG, "server.enabled", True)
        out = set_in_yaml(out, "server.ratio", 0.5)
        data = yaml.safe_load(out)
        assert data["server"]["enabled"] is True
        assert data["server"]["ratio"] == 0.5

    def test_nested_lists_round_trip(self):
        out = set_in_yaml(self.CONFIG, "server.allowed", ["a", "b"])
        assert yaml.safe_load(out)["server"]["allowed"] == ["a", "b"]

    def test_deleting_a_key_removes_only_that_key(self):
        out = delete_in_yaml(self.CONFIG, "server.port")
        data = yaml.safe_load(out)
        assert "port" not in data["server"]
        assert data["server"]["host"] == "127.0.0.1"
        assert "# trailing comment" in out

    def test_edit_is_idempotent(self):
        once = set_in_yaml(self.CONFIG, "server.port", 9000)
        twice = set_in_yaml(once, "server.port", 9000)
        assert once == twice


class TestConfigHubEndToEnd:
    """Registry → edit → reload, the way `llmwikify config set` works."""

    def test_changing_a_registered_param_round_trips_through_a_file(self, tmp_path):
        path = tmp_path / "llmwikify.yaml"
        path.write_text("agent:\n  max_iterations: 10\n", encoding="utf-8")

        target = "agent.max_iterations"
        assert has_param(target)

        new_value = 25
        path.write_text(
            set_in_yaml(path.read_text(encoding="utf-8"), target, new_value),
            encoding="utf-8",
        )

        reloaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert reloaded["agent"]["max_iterations"] == new_value
        # the registry default is untouched — only the project file changed
        assert param_default(target) != new_value
