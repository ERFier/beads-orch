"""A plan or replan run without a result file is retried, then succeeds (beads-orch-4onwe)."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"
TEST = '{"test": "true"}'


def _ticket(ws, title, labels, description=""):
    return ws.bd(
        DB, "create", title, "-t", "task", "-l", labels, "--metadata", TEST, "-d", description
    )["id"]


FAIL_ONCE_HOOK = (
    "import os, sys\n"
    "m = {marker!r}\n"
    "if not os.path.exists(m):\n"
    "    open(m, 'w').close()\n"
    "    print('progress on stdout', flush=True)\n"
    "    sys.stderr.write('Failed to authenticate. API Error: 403\\n')\n"
    "    EXIT = 1\n"
)


@pytest.mark.parametrize("labels", ["role:plan", "role:replan,role:test"])
def test_plan_and_replan_without_result_file_are_retried_then_done(
    workspace, monkeypatch, tmp_path, labels
):
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    hook = tmp_path / "hook.py"
    hook.write_text(FAIL_ONCE_HOOK.format(marker=str(tmp_path / "seen")))
    ws = workspace()
    desc = f"FAKE_HOOK: {hook}\n"
    if labels == "role:plan":
        epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
        tid = ws.bd(
            DB,
            "create",
            "Plan it",
            "-t",
            "task",
            "-l",
            labels,
            "--metadata",
            TEST,
            "-d",
            desc,
            "--parent",
            epic,
        )["id"]
    else:
        tid = _ticket(ws, "Big thing", labels, desc)
    out = ws.orch("run", "--once")
    assert out.count(f"{tid} (csaf-toolkit): starting") == 2  # the second run is the retry
    assert (
        f"{tid}: {'plan' if labels == 'role:plan' else 'replan'} run failed (no result file" in out
    )
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]
    assert (tmp_path / "seen").exists()
    kind = "plan" if labels == "role:plan" else "replan"
    assert f"{tid}: {kind} done, created" in out
