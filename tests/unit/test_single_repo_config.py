"""Config.load rejects a repo-level system repo next to other repos (ADR-0014 Decision 3)."""

from __future__ import annotations

import pytest

from beads_orch.platform.config import ConfigError, _check_workspace_structure

EXTRA_REPO = '\n[repos.b]\npath = "b"\nlevel = "repo"\n'
MESSAGE = (
    "orch.toml: system_repo 'app' has level \"repo\": that is single-repo mode and allows "
    "only one repo. Set level = \"system\" for 'app' or remove the other repos."
)


def test_error_message_is_exact():
    with pytest.raises(ConfigError) as exc:
        _check_workspace_structure("app", {"app": {}, "b": {}})
    assert str(exc.value) == MESSAGE


def test_unknown_system_repo_is_skipped():
    _check_workspace_structure("nope", {"a": {}, "b": {}})


def test_non_table_system_entry_is_skipped():
    _check_workspace_structure("a", {"a": "x", "b": {}})


def test_system_level_system_repo_is_allowed():
    _check_workspace_structure("a", {"a": {"level": "system"}, "b": {"level": "repo"}})


def test_single_repo_is_allowed():
    _check_workspace_structure("a", {"a": {"level": "repo"}})
