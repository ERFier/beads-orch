"""REQ-251 and REQ-253: agent runs get their own temp dir; `orch run` sweeps stale ones.

One `orch run --once` pass with the fake agent: the agent and the gate each see TMPDIR, TEMP
and TMP in their own directory under `<root>/.orch-tmp`, nothing is left there or in orch's
own temp dir afterwards, and a directory a killed run left behind is removed at startup
without following a link out of the root (ADR-0042, beads-orch-12f6).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.unit.test_req_agent_env import HOOK

pytestmark = pytest.mark.component("telemetry")

DEAD = 4194305  # above Linux's PID_MAX_LIMIT (2**22): never a live process
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions and symlinks")


@POSIX
def test_req251_agent_and_gate_runs_have_own_temp_dirs_and_req253_sweep(
    workspace, monkeypatch, tmp_path
):
    ws = workspace()
    system = tmp_path / "system-tmp"
    system.mkdir()
    monkeypatch.setenv("TMPDIR", str(system))
    root = ws.root / ".orch-tmp"
    # What a killed run (of a gone process) leaves: a read-only tree and a run-dir-named link
    # out of the root; and a stray entry orch did not make, which the sweep keeps.
    stale = root / f"gate-{DEAD}-0123456789abcdef"
    (stale / "tmp" / "pytest-of-x").mkdir(parents=True)
    (stale / "tmp" / "pytest-of-x" / "f").write_text("x")
    (stale / "tmp" / "pytest-of-x").chmod(0o500)
    (root / "stray").write_text("x")
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "file").write_text("keep")
    (root / f"agent-{DEAD}-fedcba9876543210").symlink_to(keep, target_is_directory=True)

    agent_env = tmp_path / "agent-env.jsonl"
    gate_env = tmp_path / "gate-env.txt"
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK.format(out=str(agent_env)))
    ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": f'echo "$TMPDIR $TEMP $TMP" > {gate_env}'}),
        "-d",
        f"FAKE_HOOK: {hook}",
        "-p",
        "1",
    )
    out = ws.orch("run", "--once")

    assert f"removed 2 stale temp dir(s) under {root}" in out
    assert f"kept 1 entries under {root} not made by orch: stray" in out
    assert (keep / "file").read_text() == "keep"
    assert (root / "stray").read_text() == "x"
    env = json.loads(agent_env.read_text(encoding="utf-8").splitlines()[0])
    agent_tmp = Path(env["TMPDIR"])
    assert env["TEMP"] == env["TMP"] == str(agent_tmp)
    assert agent_tmp.parent.parent == root and agent_tmp.parent.name.startswith("agent-")
    gate_tmp, temp, tmp = gate_env.read_text(encoding="utf-8").split()
    assert gate_tmp == temp == tmp
    assert Path(gate_tmp).parent.parent == root and Path(gate_tmp).parent.name.startswith("gate-")
    assert Path(gate_tmp).parent != agent_tmp.parent
    worktrees = ws.root / ".orch-worktrees"
    assert not str(agent_tmp).startswith(str(worktrees))
    assert [p.name for p in root.iterdir()] == ["stray"]
    assert list(system.iterdir()) == []
