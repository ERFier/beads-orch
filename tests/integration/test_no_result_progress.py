"""A run that ends in a quota or crash without a result keeps its edits (beads-orch-ulk7d)."""

from __future__ import annotations

import subprocess

import pytest

pytestmark = pytest.mark.component("dispatch")

HOOK = """\
import os, subprocess
here = os.path.dirname(__file__)
if not os.path.exists(os.path.join(here, "edited")):
    open("wip.txt", "w").write("unfinished work\\n")
    open(os.path.join(here, "edited"), "w").close()
    if "CRASH" in p:
        EXIT = 1
else:
    wip = open("wip.txt").read().strip() if os.path.exists("wip.txt") else "missing"
    log = subprocess.run(["git", "log", "--format=%s", "HEAD"], capture_output=True,
                         text=True, check=True).stdout
    head = ("wip-in-head" if f"Work in progress on {tid} (run ended without a result" in log
            else "no-wip")
    with open(os.path.join(here, "resumed"), "a") as f:
        f.write(wip + " + " + head + "\\n")
"""


@pytest.mark.parametrize("fail", ["FAKE_FAIL: quota", "CRASH"])
def test_a_run_ended_by_quota_or_crash_commits_its_edits(workspace, tmp_path, fail):
    ws = workspace(single=True)
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK)
    tid = ws.bd(
        "app", "create", "Update readme", "-t", "task", "-l", "role:impl-simple",
        "--metadata", '{"test": "true"}', "-p", "1", "-d", f"FAKE_HOOK: {hook}\n{fail}",
    )["id"]  # fmt: skip
    out = ""
    for _ in range(4):  # the failure occurs once; then the same ticket starts again
        out += ws.orch("run", "--once")
        if (tmp_path / "resumed").exists():
            break
    git = lambda *a: subprocess.run(  # noqa: E731
        ["git", *a], cwd=ws.root / "app", capture_output=True, text=True, check=True
    ).stdout  # fmt: skip
    assert out.count(f"{tid} (app): starting") >= 2, out
    resumed = (tmp_path / "resumed").read_text(encoding="utf-8").splitlines()
    assert resumed[0] == "unfinished work + wip-in-head", resumed
    assert f"Work in progress on {tid} (run ended without a result" in git(
        "log", "--all", "--format=%s"
    )
    assert "deferred" not in out


def test_a_run_ended_by_a_tool_failure_after_edits_commits_them(workspace, tmp_path):
    ws = workspace(single=True)
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import sys\n"
        "open('wip.txt', 'w').write('unfinished work\\n')\n"
        "sys.stderr.write('error: unknown option --bogus\\n')\n"
        "EXIT = 2\n"
    )
    tid = ws.bd(
        "app", "create", "Update readme", "-t", "task", "-l", "role:impl-simple",
        "--metadata", '{"test": "true"}', "-p", "1", "-d", f"FAKE_HOOK: {hook}",
    )["id"]  # fmt: skip
    out = ws.orch("run", "--once")
    log = subprocess.run(
        ["git", "log", "--all", "--format=%s"],
        cwd=ws.root / "app", capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    assert f"{tid} (app): starting" in out, out
    assert f"Work in progress on {tid} (run ended without a result" in log, out
