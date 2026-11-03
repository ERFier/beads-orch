"""The feature registry lives in a stdlib-only leaf module that hooks re-exports."""

from __future__ import annotations

from beads_orch import feature_registry, hooks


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
