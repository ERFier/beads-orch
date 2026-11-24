"""A run that ends in a quota or crash without a result keeps its edits (beads-orch-ulk7d)."""

from __future__ import annotations

import subprocess

import pytest

HOOK = 'open("wip.txt", "w").write("unfinished work\\n")\n'


@pytest.mark.parametrize("fail", ["FAKE_FAIL: quota", "FAKE_FAIL_ALWAYS: unfinished"])
def test_a_run_ended_by_quota_or_crash_commits_its_edits(workspace, tmp_path, fail):
    ws = workspace(single=True)
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK)
    tid = ws.bd(
        "app", "create", "Update readme", "-t", "task", "-l", "role:impl-simple",
        "--metadata", '{"test": "true"}', "-p", "1", "-d", f"FAKE_HOOK: {hook}\n{fail}",
    )["id"]  # fmt: skip
    out = "".join(ws.orch("run", "--once") for _ in range(3))
    git = lambda *a: subprocess.run(  # noqa: E731
        ["git", *a], cwd=ws.root / "app", capture_output=True, text=True, check=True
    ).stdout  # fmt: skip
    assert f"Work in progress on {tid} (run ended without a result" in git(
        "log", "--all", "--format=%s"
    )
    assert "wip.txt" in git("log", "--all", "--name-only", "--format=")
    assert "deferred" not in out
