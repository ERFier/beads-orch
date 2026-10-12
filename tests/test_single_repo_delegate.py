from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.config import C


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


@pytest.mark.e2e
def test_delegate_to_system_repo_goes_to_needs_human(workspace):
    ws = workspace()
    ws.bd("sys", "create", "WP", "-t", "feature", "-l", "role:delegate,repo:sys", "-d", "x")
    ws.orch("run", "--once")
    issues = ws.issues("sys")
    assert any("needs-human" in x["labels"] for x in issues.values())
    assert [x for x in issues.values() if x["issue_type"] == "epic"] == []
    for repo in ("csaf-toolkit", "csaf-pipeline"):
        assert ws.issues(repo) == {}


@pytest.mark.e2e
def test_single_repo_does_not_snapshot_itself(workspace):
    ws = workspace(single=True)
    ws.bd("app", "create", "Impl", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true")
    ws.orch("run", "--once")
    assert not (ws.root / ".orch-snapshot" / "app").exists()


def test_reference_dirs_single_repo_is_empty(workspace):
    ws = workspace(single=True)
    _load(ws)
    assert gitops.reference_dirs({"reference": "system"}, "app") == []


def test_reference_dirs_multi_repo(workspace):
    ws = workspace()
    _load(ws)
    assert gitops.reference_dirs({}, "csaf-toolkit") == [C.snap / "sys"]
    assert gitops.reference_dirs({}, "sys") == []
