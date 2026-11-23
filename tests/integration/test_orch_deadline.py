"""Workspace.orch fails a hung pass with a clear message and kills the whole process tree."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
from _pytest.outcomes import Failed

from tests.conftest import (
    ORCH_DEADLINE,
    ORCH_RUN_DEADLINE,
    TREE_MARK,
    Workspace,
    _is_exiting,
    _marked_pids,
    run_with_deadline,
)

pytestmark = pytest.mark.component("dispatch")

# A parent that starts a grandchild in a session of its own (as orch does for agents), then hangs.
HANG = (
    "import subprocess, sys, time\n"
    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'],"
    " start_new_session=True)\n"
    "open(sys.argv[1], 'w').write(str(p.pid))\n"
    "time.sleep(600)\n"
)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # a zombie of a killed process counts as gone
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except OSError:
        return False


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc")
def test_hang_fails_with_message_and_kills_grandchild(tmp_path):
    pidfile = tmp_path / "pid"
    t0 = time.monotonic()
    with pytest.raises(Failed) as e:
        run_with_deadline([sys.executable, "-c", HANG, str(pidfile)], timeout=5, what="hang demo")
    assert time.monotonic() - t0 < 30
    assert "hang demo hung: no exit within 5 s" in str(e.value)
    assert pidfile.exists(), "child did not start within the deadline"
    grandchild = int(pidfile.read_text())
    for _ in range(50):
        if not _alive(grandchild):
            break
        time.sleep(0.1)
    assert not _alive(grandchild)


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc")
def test_marked_grandchild_left_after_normal_exit_fails_and_is_killed(tmp_path):
    pidfile = tmp_path / "pid"
    leak = (
        "import subprocess, sys\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'],"
        " start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "open(sys.argv[1], 'w').write(str(p.pid))\n"
    )
    with pytest.raises(Failed) as e:
        run_with_deadline([sys.executable, "-c", leak, str(pidfile)], timeout=60, what="leaky")
    assert "leaky exited but left processes running" in str(e.value)
    grandchild = int(pidfile.read_text())
    for _ in range(50):
        if not _alive(grandchild):
            break
        time.sleep(0.1)
    assert not _alive(grandchild)


def test_finished_command_returns_output(tmp_path):
    r = run_with_deadline(
        [sys.executable, "-c", "print('out'); import sys; sys.exit(3)"], timeout=30, what="x"
    )
    assert (r.returncode, r.stdout.strip()) == (3, "out")
    assert TREE_MARK not in os.environ


def test_workspace_orch_default_and_override(tmp_path, monkeypatch):
    seen = []

    def fake(cmd, *, timeout, what, cwd=None, env=None):
        seen.append(timeout)
        import subprocess

        return subprocess.CompletedProcess(cmd, 0, "o", "e")

    monkeypatch.setattr("tests.conftest.run_with_deadline", fake)
    ws = Workspace(tmp_path)
    ws.orch("pending")
    ws.orch("run", "--once")
    ws.orch("pending", timeout=7)
    assert seen == [ORCH_DEADLINE, ORCH_RUN_DEADLINE, 7]
    assert ORCH_RUN_DEADLINE > ORCH_DEADLINE > 60
    assert _marked_pids("no-such-mark") == []


LEAK = (
    "import subprocess, sys\n"
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(2)'], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
)


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc")
def test_live_child_that_ends_soon_is_still_a_leak():
    with pytest.raises(Failed) as e:
        run_with_deadline([sys.executable, "-c", LEAK], timeout=30, what="leak demo")
    assert "leak demo exited but left processes running" in str(e.value)


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc")
def test_exiting_state_is_told_from_a_live_process():
    import subprocess

    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert not _is_exiting(p.pid)
        p.kill()
        for _ in range(100):  # killed but not yet reaped: a zombie
            if _is_exiting(p.pid):
                break
            time.sleep(0.02)
        assert _is_exiting(p.pid)
    finally:
        p.kill()
        p.wait()
    assert _is_exiting(p.pid)  # gone


def test_exiting_survivor_that_disappears_in_the_grace_period_is_no_leak(monkeypatch):
    import tests.conftest as conftest

    scans = iter([[4242], [4242]])
    monkeypatch.setattr(
        conftest, "_marked_pids", lambda mark: next(scans, [])
    )  # exiting twice, then gone
    monkeypatch.setattr(conftest, "_is_exiting", lambda pid: True)
    done = run_with_deadline([sys.executable, "-c", "pass"], timeout=30, what="grace demo")
    assert done.returncode == 0
