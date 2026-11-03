"""The feature registry lives in a stdlib-only leaf module that hooks re-exports."""

from __future__ import annotations

import importlib
import sys

import pytest

from beads_orch import feature_registry, hooks


def test_req498_registry_is_a_leaf(monkeypatch: pytest.MonkeyPatch) -> None:
    # Unit tests start no process: re-import the module in a clean beads_orch namespace.
    for name in [m for m in sys.modules if m.split(".")[0] == "beads_orch"]:
        monkeypatch.delitem(sys.modules, name)
    importlib.import_module("beads_orch.feature_registry")
    loaded = sorted(m for m in sys.modules if m.split(".")[0] == "beads_orch")
    assert loaded == ["beads_orch", "beads_orch.feature_registry"]


def test_req498_hooks_reexports_the_registry() -> None:
    for name in (
        "Feature",
        "register_feature",
        "FEATURES",
        "_FEATURE_MODULES",
        "FEATURE_NAME_RE",
        "FEATURE_SINCE_RE",
        "FEATURE_KEY_RE",
        "FEATURE_COMMAND_RE",
        "FEATURE_PROMPT_RE",
    ):
        assert getattr(hooks, name) is getattr(feature_registry, name), name
