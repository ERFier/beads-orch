"""Unit tests for util.sh with group=True: process-group isolation and tree kill on timeout."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from beads_orch.platform import util
from beads_orch.platform.util import sh

pytestmark = [pytest.mark.serial, pytest.mark.component("foundation")]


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
        sh([sys.executable, "-c", script], cwd=str(tmp_path), timeout=3, group=True)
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
        sh([sys.executable, "-c", script], cwd=tmp_path, timeout=3, group=True)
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
    # entries another test of this worker left behind (a FakePopen that never unregisters)
    # are not this test's concern: it proves that its own runs leave nothing
    stale = dict(util._groups)
    sh([sys.executable, "-c", "pass"], cwd=str(tmp_path), group=True)
    assert util._groups == stale
    with pytest.raises(subprocess.TimeoutExpired) as ei:
        sh([sys.executable, "-c", "import time; time.sleep(60)"], cwd=str(tmp_path),
           group=True, timeout=0.5)  # fmt: skip
    assert ei.value.cpu_s is None  # type: ignore[attr-defined]
    assert util._groups == stale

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
    assert util._groups == stale


def _fake_proc(root, pid, pgrp, rss_pages, *, statm=True, stat=None):
    d = root / str(pid)
    d.mkdir()
    (d / "stat").write_text(stat if stat is not None else f"{pid} (x y) S 1 {pgrp} {pgrp} 0\n")
    if statm:
        (d / "statm").write_text(f"100 {rss_pages} 5 0 0 0 0\n")


def test_req273_sampler_skips_unreadable_vanished_and_garbage(tmp_path):
    page = os.sysconf("SC_PAGE_SIZE")
    root = tmp_path / "proc"
    root.mkdir()
    _fake_proc(root, 10, 10, 3)
    _fake_proc(root, 11, 10, 4)
    _fake_proc(root, 12, 10, 100, statm=False)  # unreadable statm
    _fake_proc(root, 13, 10, 100, stat="garbage")  # garbage stat line
    (root / "14").mkdir()  # vanished: no stat file
    (root / "self").mkdir()  # not a pid
    _fake_proc(root, 15, 99, 100)  # another group
    assert util.group_rss(10, root) == 7 * page
    assert util.group_rss(10, tmp_path / "missing") is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_req273_pd2_child_leaving_the_group_is_not_counted(tmp_path):
    # Every step waits on a file written by the step before it, never on elapsed time:
    # child left the group and holds its allocation -> ready; the test sampled the registered group
    # -> sampled; then the parent exits and the child is released (marker).
    ready, sampled, marker = tmp_path / "ready", tmp_path / "sampled", tmp_path / "go"
    # sh() registers the group right after Popen, and a sample taken between the child's
    # setsid and its exec still sees the fork image of this (xdist) worker. That image is the
    # floor of any peak, so the escaped allocation and the limit are sized relative to it.
    own_mb = int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1048576
    escaped_mb, limit_mb = own_mb + 200, own_mb + 100
    # a wait that expires is a failure: it records "timeout" and exits non-zero
    wait = (
        "def wait(p):\n"
        "    t0 = time.monotonic()\n"
        "    while not os.path.exists(p):\n"
        "        if time.monotonic() - t0 > 60:\n"
        "            return False\n"
        "        time.sleep(0.02)\n"
        "    return True\n"
    )
    child = (
        "import os, time\n" + wait + "os.setsid()\n"
        f"b = bytearray({escaped_mb} * 1024 * 1024)\n"
        "for i in range(0, len(b), 4096): b[i] = 1\n"
        f"open({str(ready)!r} + '.tmp', 'w').write(str(os.getpid()))\n"
        f"os.rename({str(ready)!r} + '.tmp', {str(ready)!r})\n"
        f"ok = wait({str(marker)!r})\n"
        f"open({str(tmp_path / 'child.status')!r}, 'w').write('ok' if ok else 'timeout')\n"
        "raise SystemExit(0 if ok else 3)\n"
    )
    parent = (
        "import subprocess, sys, os, time\n"
        + wait
        + f"subprocess.Popen([sys.executable, '-c', {child!r}])\n"
        f"ok = wait({str(sampled)!r})\n"
        f"open({str(tmp_path / 'parent.status')!r}, 'w').write('ok' if ok else 'timeout')\n"
        "raise SystemExit(0 if ok else 4)\n"
    )
    seen: dict = {}
    before = set(util._groups)

    def release():
        try:
            # both signals: the child holds its memory (ready) AND sh() registered this
            # test's group (Popen returns before register()); a timeout is a failure
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                with util._groups_lock:
                    runs = [v for k, v in util._groups.items() if k not in before]
                if ready.exists() and runs:
                    break
                time.sleep(0.02)
            else:
                seen["error"] = f"not ready: child={ready.exists()} registered={len(runs)}"
                return
            child_pid = int(ready.read_text())
            for run in runs:
                run.sample()
            # parent and escaped child must still be alive after the sample, i.e. the
            # sample saw a live escaped allocation, not an empty group
            seen["child_alive"] = _pid_alive(child_pid) and not (tmp_path / "child.status").exists()
            seen["parent_alive"] = not (tmp_path / "parent.status").exists()
            seen["groups"] = len(runs)
            seen["latest"] = [run.latest for run in runs]
        except BaseException as e:  # noqa: BLE001 - reported to the main thread
            seen["error"] = repr(e)
        finally:
            sampled.touch()  # the parent may exit now; the sample is already taken
            marker.touch()

    t = threading.Thread(target=release, daemon=True)
    t.start()
    try:
        r = sh([sys.executable, "-c", parent], cwd=str(tmp_path), group=True, check=False)
    finally:
        marker.touch()
        t.join(timeout=90)
    assert not t.is_alive()
    assert "error" not in seen, seen["error"]
    assert seen["child_alive"], "escaped child was gone before/at the sample"
    assert seen["parent_alive"], "parent exited before the sample"
    # the parent must not wait for the child (a reaped child's peak would count in the
    # group's rusage), so the child reports its own outcome; wait for it, bounded
    t0 = time.monotonic()
    while not (tmp_path / "child.status").exists() and time.monotonic() - t0 < 90:
        time.sleep(0.02)
    assert (tmp_path / "child.status").exists(), "escaped child never finished"
    assert (tmp_path / "child.status").read_text() == "ok"
    assert (tmp_path / "parent.status").read_text() == "ok"
    assert r.returncode == 0  # a wait expiry in either process exits non-zero
    assert seen["groups"] == 1  # the sample really covered the registered group
    assert all(x is not None and x < limit_mb * 1048576 for x in seen["latest"])
    assert r.peak_rss_mb is not None  # type: ignore[attr-defined]
    assert r.peak_rss_mb < limit_mb  # type: ignore[attr-defined]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_req273_pd6_kill_registered_only_touches_live_entries(tmp_path):
    stale = dict(util._groups)  # leftovers of other tests in this worker (fake pids): not ours
    with util._groups_lock:
        util._groups.clear()
    try:
        _pd6(tmp_path)
    finally:
        with util._groups_lock:
            util._groups.update(stale)


def _pd6(tmp_path):
    assert util.kill_registered() == 0
    r = sh([sys.executable, "-c", "pass"], cwd=str(tmp_path), group=True)
    assert r.returncode == 0
    assert util.kill_registered() == 0  # reaped entry is gone: nothing killed

    started = tmp_path / "started"
    out: dict = {}

    def run():
        out["r"] = sh(
            [sys.executable, "-c",
             f"import time; open({str(started)!r}, 'w').close(); time.sleep(60)"],
            cwd=str(tmp_path), group=True, check=False)  # fmt: skip

    def registered() -> bool:
        with util._groups_lock:
            return any(g.thread_id == t.ident for g in util._groups.values())

    t = threading.Thread(target=run, daemon=True)
    t.start()
    try:
        # Both signals: the child started AND the worker registered its group (register runs
        # after Popen returns, so "started" alone can precede it).
        deadline = time.monotonic() + 10
        while not (started.exists() and registered()) and time.monotonic() < deadline:
            time.sleep(0.01)
        if not (started.exists() and registered()):
            pytest.fail(f"readiness timeout: started={started.exists()}, registered={registered()}")
        assert util.kill_registered() == 1
    finally:
        with util._groups_lock:
            pgids = [g.p.pid for g in util._groups.values() if g.thread_id == t.ident]
        for pgid in pgids:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pgid, signal.SIGKILL)
        t.join(timeout=30)
    assert not t.is_alive()
    assert out["r"].returncode != 0
    assert out["r"].cpu_s is None
    assert util._groups == {}
    assert util.kill_registered() == 0
