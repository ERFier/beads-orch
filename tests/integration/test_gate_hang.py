"""REQ-539: a real idle process group is ended by the hang watch."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import pytest

from beads_orch.adapters import gatephases
from beads_orch.app import gate as gates
from beads_orch.platform import util

pytestmark = [
    pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="needs /proc"),
    pytest.mark.component("gate"),
]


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


@pytest.mark.req("REQ-539")
def test_req539_hung_rerun_fails_the_gate_and_frees_a_pending_install(tmp_path, monkeypatch):
    """A flaky gate whose rerun sleeps is stopped at its bound, reported as such (not as an idle
    hang), counted as a failed gate; the install step waiting for it then proceeds (210c)."""
    import threading

    from beads_orch.app import pool
    from beads_orch.app.pipeline import run as pipeline
    from beads_orch.platform import progress
    from beads_orch.platform.config import C

    def git(*a):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@e", *a],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    (tmp_path / "a.txt").write_text("a\n")
    git("add", "a.txt")
    git("commit", "-qm", "init")
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "tools", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {"gate_rerun": "sleep 30"}}, raising=False)
    monkeypatch.setattr(C, "gate_hang_idle_s", 600, raising=False)  # the CPU rule stays far off
    monkeypatch.setattr(C, "gate_hang_factor", 1.0, raising=False)
    monkeypatch.setattr(gatephases, "RERUN_BOUND_FLOOR_S", 1)
    monkeypatch.setattr(progress, "estimate", lambda *a, **k: 0.5)
    running = threading.Event()
    running.set()
    monkeypatch.setattr(pool, "agent_jobs_running", lambda: 1 if running.is_set() else 0)
    result: list = []

    def gate() -> None:
        try:
            result.append(
                gates.run_gate("db", {"id": "t-1", "description": "TEST: exit 1"}, str(tmp_path))
            )
        finally:
            running.clear()

    worker = threading.Thread(target=gate)
    worker.start()
    entry: dict = {"installed": False, "steps": ["command:install"], "index": 0}
    assert pipeline._agent_hold_wait("db", entry, lambda: False) is True  # waits for the gate
    worker.join(30)
    assert not worker.is_alive()
    ok, why, kind = result[0]
    assert (ok, kind) == (False, "code")
    assert "rerun still running after" in why and "past its bound" in why
    assert "no CPU for" not in why
    assert pipeline._agent_hold_wait("db", entry, lambda: False) is False  # install proceeds


@pytest.mark.req("REQ-539")
def test_req539_sh_stops_a_silent_gate_with_a_heartbeat_child(tmp_path):
    mark = tmp_path / "pid"
    script = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', "
        "'import time\\nwhile True:\\n    time.sleep(0.05)'])\n"
        f"open({str(mark)!r}, 'w').write(str(child.pid))\n"
        "print('start', flush=True)\n"
        "time.sleep(60)\n"
    )
    count = util.OutputCount()
    started = time.monotonic()

    def scan():  # the whole tree grows 10 % of one CPU: above the 1 % rule, below 25 %
        return {1: (time.monotonic() - started) * 0.1}

    hang = gatephases.HangWatch(2, 1.0, None, started, scan, progress=lambda: count.n)
    with pytest.raises(util.GateHung) as e:
        util.sh(
            [sys.executable, "-c", script],
            tmp_path,
            timeout=40,
            group=True,
            watch=hang.check,
            count=count,
        )
    assert e.value.idle_s >= 2
    assert hang.idle_max_s == 0  # the 1 % rule alone never saw an idle stretch
    assert time.monotonic() - started < 30
    assert "start" in str(e.value.stdout)
    pid = int(mark.read_text())
    for _ in range(100):
        if not _alive(pid):
            break
        time.sleep(0.1)
    else:
        pytest.fail("the heartbeat child survived")


@pytest.mark.req("REQ-539")
def test_req539_gate_path_stops_a_silent_gate_and_wires_progress(tmp_path, monkeypatch):
    """Through run_gate: a gate that prints once then blocks, with 10 % tree CPU, is reported as
    a hang by the no-output rule; a gate that keeps printing under the same CPU is not."""
    from beads_orch.platform import progress
    from beads_orch.platform.config import C

    def git(*a):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@e", *a],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    (tmp_path / "a.txt").write_text("a\n")
    git("add", "a.txt")
    git("commit", "-qm", "init")
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "tools", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr(C, "gate_hang_idle_s", 2, raising=False)
    monkeypatch.setattr(C, "gate_hang_factor", 1.0, raising=False)
    monkeypatch.setattr(progress, "estimate", lambda *a, **k: 0.5)
    started = time.monotonic()
    monkeypatch.setattr(util, "current_group_cpu", lambda: {1: (time.monotonic() - started) * 0.1})

    def run(cmd: str):
        t = {"id": "t-1", "description": f"TEST: {cmd}"}
        return gates.run_gate("db", t, str(tmp_path))

    ok, why, _kind = run("echo start; sleep 60")
    assert ok is False
    assert "no CPU for" in why, why  # the hang report, not a plain failure
    assert time.monotonic() - started < 40

    ok, why, _kind = run("for i in 1 2 3 4 5; do echo line $i; sleep 1; done")
    assert ok is True, why
