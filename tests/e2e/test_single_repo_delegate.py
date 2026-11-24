from __future__ import annotations

import pytest

pytestmark = pytest.mark.component("gate")


def test_delegate_to_system_repo_goes_to_needs_human(workspace):
    ws = workspace()
    ws.bd("sys", "create", "WP", "-t", "feature", "-l", "role:delegate,repo:sys", "-d", "x")
    ws.orch("run", "--once")
    issues = ws.issues("sys")
    assert any("needs-human" in x["labels"] for x in issues.values())
    assert [x for x in issues.values() if x["issue_type"] == "epic"] == []
    for repo in ("csaf-toolkit", "csaf-pipeline"):
        assert ws.issues(repo) == {}


def test_single_repo_does_not_snapshot_itself(workspace):
    ws = workspace(single=True)
    ws.bd(
        "app",
        "create",
        "Impl",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
    )
    ws.orch("run", "--once")
    assert not (ws.root / ".orch-snapshot" / "app").exists()
