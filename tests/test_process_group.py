"""Unit tests for util.sh with group=True: process-group isolation and tree kill on timeout."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from beads_orch.util import sh


def _pid_alive(pid: int) -> bool:
    """Return True if the process is still running (best-effort, cross-platform)."""
    if sys.platform == "win32":
        r = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return str(pid) in (r.stdout or "")
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def test_group_kills_grandchild_on_timeout(tmp_path):
    """Child + grandchild sleeping 60 s are both gone after a 1 s timeout."""
    pid_file = tmp_path / "gc.pid"
    grandchild_args = repr([sys.executable, "-c", "import time; time.sleep(60)"])
    script = (
        "import subprocess, time\n"
        f"p = subprocess.Popen({grandchild_args})\n"
        f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        sh([sys.executable, "-c", script], cwd=tmp_path, timeout=1, group=True)
    # Brief pause so the OS can finish reaping the killed processes.
    time.sleep(0.5)
    assert pid_file.exists(), "child script did not record the grandchild PID before the timeout"
    gc_pid = int(pid_file.read_text().strip())
    assert not _pid_alive(gc_pid), f"grandchild PID {gc_pid} was not killed after timeout"
