"""REQ-539: a real idle process group is ended by the hang watch."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import pytest

from beads_orch import gatephases, util

pytestmark = pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="needs /proc")


@pytest.mark.req("REQ-539")
def test_req539_real_sleep_is_stopped(tmp_path):
    mark = tmp_path / "pid"
    cmd = ["bash", "-c", f"sleep 60 & echo $! > {mark}; wait"]
    watch = gatephases.HangWatch(1, 1.0, None, time.monotonic(), util.current_group_cpu)
    with pytest.raises(util.GateHung) as exc:
        util.sh(cmd, cwd=tmp_path, check=False, timeout=50, group=True, watch=watch.check)
    assert exc.value.idle_s >= 1
    pid = int(mark.read_text())
    for _ in range(100):
        if subprocess.run(
            ["ps", "-p", str(pid), "-o", "stat="], capture_output=True
        ).stdout.strip() in (b"", b"Z"):
            break
        time.sleep(0.1)
    else:
        pytest.fail("sleep survived")
    assert sys.platform  # outcome only


def _alive(pid: int) -> bool:
    out = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True).stdout
    return out.strip() not in (b"", b"Z")


@pytest.mark.req("REQ-539")
def test_req539_busy_loop_gate_is_not_stopped(tmp_path):
    """A gate that burns CPU for a few seconds survives a 1 s stretch."""
    cmd = ["bash", "-c", "while ((SECONDS < 4)); do :; done; echo done"]
    watch = gatephases.HangWatch(1, 1.0, None, time.monotonic(), util.current_group_cpu)
    r = util.sh(cmd, cwd=tmp_path, check=False, timeout=60, group=True, watch=watch.check)
    assert r.returncode == 0 and "done" in r.stdout
    assert watch.idle_max_s is not None


@pytest.mark.req("REQ-539")
def test_req539_hung_parent_waiting_on_children_leaves_nothing(tmp_path):
    """The parent waits without CPU while two nested children sleep: all of them are ended."""
    mark = tmp_path / "pids"
    script = f"(sleep 60 & echo $! >> {mark}; wait) & sleep 60 & echo $! >> {mark}; wait"
    watch = gatephases.HangWatch(1, 1.0, None, time.monotonic(), util.current_group_cpu)
    with pytest.raises(util.GateHung):
        util.sh(
            ["bash", "-c", script],
            cwd=tmp_path,
            check=False,
            timeout=50,
            group=True,
            watch=watch.check,
        )
    pids = [int(x) for x in mark.read_text().split()]
    assert pids
    for _ in range(100):
        if not any(_alive(p) for p in pids):
            break
        time.sleep(0.1)
    else:
        pytest.fail("a gate process survived")


@pytest.mark.req("REQ-539")
@pytest.mark.skipif(shutil.which("setsid") is None, reason="needs setsid")
def test_req539_process_in_another_session_is_not_ended(tmp_path):
    """Only the gate's own group is scanned and killed; a setsid child is foreign."""
    mark = tmp_path / "pid"
    script = f"setsid sleep 60 >/dev/null 2>&1 & echo $! > {mark}; wait"
    watch = gatephases.HangWatch(1, 1.0, None, time.monotonic(), util.current_group_cpu)
    try:
        with pytest.raises(util.GateHung):
            util.sh(
                ["bash", "-c", script],
                cwd=tmp_path,
                check=False,
                timeout=50,
                group=True,
                watch=watch.check,
            )
        pid = int(mark.read_text())
        # `$!` may be the setsid wrapper (exec'd into sleep) or a forked child; either way it
        # left the group, so it must not have been ended by the group kill
        assert _alive(pid)
    finally:
        if mark.exists():
            try:
                os.kill(int(mark.read_text()), 9)
            except ProcessLookupError:
                pass
