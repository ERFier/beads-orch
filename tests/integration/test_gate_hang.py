"""REQ-539: a real idle process group is ended by the hang watch."""

from __future__ import annotations

import os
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
