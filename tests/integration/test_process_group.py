"""Unit tests for util.sh with group=True: process-group isolation and tree kill on timeout."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from beads_orch import util
from beads_orch.util import sh

pytestmark = pytest.mark.serial


@pytest.mark.skipif(sys.platform == "win32", reason="os.getpgid is POSIX only")
def test_group_child_in_own_process_group(tmp_path):
    """sh(group=True) starts the child in a different process group than the caller (POSIX).

    REQ-9: agents and gates must start in their own process group/session so a console
    Ctrl+C does not reach them directly.  This unit test proves the isolation at the
    util.sh level: the child's PGID must differ from the test process's PGID.
    """
    parent_pgid = os.getpgid(0)
    script = "import os; print(os.getpgid(0))"
    result = sh([sys.executable, "-c", script], cwd=str(tmp_path), group=True)
    child_pgid = int(result.stdout.strip())
    assert child_pgid != parent_pgid, (
        f"child process group {child_pgid} must differ from parent {parent_pgid}"
    )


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


def test_group_large_output_no_deadlock(tmp_path):
    """A child producing > 1 MB of output does not deadlock; drain threads prevent pipe saturation."""
    script = (
        "import sys\n"
        "line = 'x' * 1000\n"
        "for _ in range(1100):\n"
        "    print(line)\n"
        "sys.stdout.flush()\n"
    )
    result = sh([sys.executable, "-c", script], cwd=str(tmp_path), group=True)
    assert result.returncode == 0
    assert len(result.stdout) > 1_000_000


def test_group_timeout_carries_output(tmp_path):
    """TimeoutExpired carries captured stdout and stderr from the timed-out child."""
    script = (
        "import sys, time\n"
        "print('before_timeout', flush=True)\n"
        "sys.stderr.write('err_before\\n')\n"
        "sys.stderr.flush()\n"
        "time.sleep(600)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired) as exc_info:
        sh([sys.executable, "-c", script], cwd=str(tmp_path), timeout=10, group=True)
    exc = exc_info.value
    assert exc.stdout is not None, "TimeoutExpired.stdout must be set"
    assert "before_timeout" in exc.stdout
    assert exc.stderr is not None, "TimeoutExpired.stderr must be set"
    assert "err_before" in exc.stderr


def test_group_kills_grandchild_on_timeout(tmp_path):
    """Child + grandchild sleeping 60 s are both gone after the timeout."""
    pid_file = tmp_path / "gc.pid"
    grandchild_args = repr([sys.executable, "-c", "import time; time.sleep(60)"])
    script = (
        "import subprocess, time\n"
        f"p = subprocess.Popen({grandchild_args})\n"
        f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(600)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        sh([sys.executable, "-c", script], cwd=tmp_path, timeout=10, group=True)
    # Brief pause so the OS can finish reaping the killed processes.
    time.sleep(0.5)
    assert pid_file.exists(), "child script did not record the grandchild PID before the timeout"
    gc_pid = int(pid_file.read_text().strip())
    assert not _pid_alive(gc_pid), f"grandchild PID {gc_pid} was not killed after timeout"


@pytest.mark.skipif(not os.path.isdir("/proc"), reason="needs /proc")
def test_req273_gate_on_linux(tmp_path):
    marker = tmp_path / "done"
    script = (
        "import os, time\n"
        "b = bytearray(200 * 1024 * 1024)\n"
        "for i in range(0, len(b), 4096): b[i] = 1\n"
        f"open({str(tmp_path / 'ready')!r}, 'w').close()\n"
        f"while not os.path.exists({str(marker)!r}): time.sleep(0.05)\n"
    )
    ready = tmp_path / "ready"

    def release():
        while not ready.exists():
            time.sleep(0.05)
        for run in list(util._groups.values()):  # a sample while the child holds the memory
            run.sample()
        marker.touch()

    import threading

    t = threading.Thread(target=release, daemon=True)
    t.start()
    r = sh([sys.executable, "-c", script], cwd=str(tmp_path), group=True)
    t.join(timeout=5)
    assert r.peak_rss_mb >= 150  # type: ignore[attr-defined]
    busy = "x = 0\nfor i in range(3_000_000): x += i * i\n"
    r = sh([sys.executable, "-c", busy], cwd=str(tmp_path), group=True)
    assert r.cpu_s > 0  # type: ignore[attr-defined]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_req273_registry_is_empty_after_every_exit(tmp_path):
    sh([sys.executable, "-c", "pass"], cwd=str(tmp_path), group=True)
    assert util._groups == {}
    with pytest.raises(subprocess.TimeoutExpired) as ei:
        sh([sys.executable, "-c", "import time; time.sleep(60)"], cwd=str(tmp_path),
           group=True, timeout=0.5)  # fmt: skip
    assert ei.value.cpu_s is None  # type: ignore[attr-defined]
    assert util._groups == {}

    def interrupt(*a, **k):
        raise KeyboardInterrupt

    orig = util._reap
    util._reap = interrupt  # type: ignore[assignment]
    try:
        with pytest.raises(KeyboardInterrupt):
            sh([sys.executable, "-c", "import time; time.sleep(60)"], cwd=str(tmp_path),
               group=True)  # fmt: skip
    finally:
        util._reap = orig
    assert util._groups == {}
