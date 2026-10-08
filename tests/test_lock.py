"""Instance lock: single-run enforcement and stale-lock takeover."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

# Force the subprocess to use this worktree's source tree, not the editable
# install that may point to a different worktree.
_SRC = str(Path(__file__).parent.parent / "src")


def _orch(ws, *args):
    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.root / "sys",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def _lock_path(ws) -> Path:
    # Use the resolved path so it matches C.data inside the subprocess.
    return (ws.root / "sys").resolve() / ".orchestra" / "orch.lock"


def _write_lock(ws, pid, host, start="2026-01-01T00:00:00"):
    p = _lock_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"pid": pid, "host": host, "start": start}), encoding="utf-8")


def test_live_pid_lock_exits_2(workspace):
    ws = workspace()
    _write_lock(ws, os.getpid(), socket.gethostname())
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    assert str(os.getpid()) in r.stdout + r.stderr


def test_dead_pid_lock_taken_over(workspace):
    ws = workspace()
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    dead_pid = proc.pid
    _write_lock(ws, dead_pid, socket.gethostname())
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0
    assert str(dead_pid) in r.stdout + r.stderr
    assert "stale" in r.stdout + r.stderr


def test_other_host_lock_never_taken(workspace):
    ws = workspace()
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    dead_pid = proc.pid
    _write_lock(ws, dead_pid, "some-other-host.example.invalid")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    assert "some-other-host.example.invalid" in r.stdout + r.stderr


def test_lock_removed_on_exit(workspace):
    ws = workspace()
    assert not _lock_path(ws).exists()
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0
    assert not _lock_path(ws).exists()


def test_concurrent_stale_takeover(tmp_path):
    """Exactly one winner when two processes race to take over the same stale lock.

    Each process has a distinct PID → distinct claim_path.  The atomic os.replace
    serialises the race: only the process that renames the stale lock proceeds;
    the loser finds the source gone (FileNotFoundError) and loops to discover the
    winner's live lock, then exits 2.
    """
    lock_path = tmp_path / "orch.lock"
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    dead_pid = proc.pid
    lock_path.write_text(
        json.dumps({"pid": dead_pid, "host": socket.gethostname(), "start": "2026-01-01T00:00:00"}),
        encoding="utf-8",
    )

    # Each subprocess acquires the lock, writes its outcome to stdout, then waits
    # for a "release" line on stdin before exiting.  This keeps the winner alive
    # so the loser definitely sees a live lock rather than an empty slot.
    hold_script = """
import sys
from pathlib import Path
from beads_orch.loop import _acquire_lock

try:
    release = _acquire_lock(Path(sys.argv[1]))
    sys.stdout.write("acquired\\n")
    sys.stdout.flush()
    sys.stdin.readline()
    release()
    sys.exit(0)
except SystemExit as e:
    sys.stdout.write("rejected:" + str(e.code) + "\\n")
    sys.stdout.flush()
    sys.exit(e.code if isinstance(e.code, int) else 2)
"""

    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + os.pathsep + env.get("PYTHONPATH", "")
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", hold_script, str(lock_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=env,
        )
        for _ in range(2)
    ]

    results = [p.stdout.readline().strip() for p in procs]

    for p in procs:
        p.stdin.write("release\n")
        p.stdin.close()
    for p in procs:
        p.wait()

    acquired_count = sum(1 for r in results if r == "acquired")
    assert acquired_count == 1, f"Expected exactly 1 winner, got results: {results}"
