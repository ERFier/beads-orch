"""The feature registry lives in a stdlib-only leaf module that hooks re-exports."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch.platform import feature_registry, hooks

SCRIPT = """
import sys
sys.path.insert(0, sys.argv[1])
import beads_orch.platform.feature_registry
print("\\n".join(sorted(m for m in sys.modules if m.split(".")[0] == "beads_orch")))
"""


def test_req498_registry_is_a_leaf(monkeypatch: pytest.MonkeyPatch) -> None:
    # The import-isolation contract needs a fresh interpreter, so this one test lifts the
    # unit tier's process guard (ADR-0020) that the autouse fixture installed.
    monkeypatch.undo()
    src = Path(feature_registry.__file__).resolve().parents[2]
    out = subprocess.run(
        [sys.executable, "-I", "-c", SCRIPT, str(src)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.split() == [
        "beads_orch",
        "beads_orch.platform",
        "beads_orch.platform.feature_registry",
    ]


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
