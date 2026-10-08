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

# Shared hold-script: acquires the lock, signals stdout, waits for stdin "release".
# Used by test_concurrent_stale_takeover and test_concurrent_cold_acquisition.
#
# Stdout is redirected to stderr during _acquire_lock so that log() calls
# (which use print() → sys.stdout) do not pollute the pipe the parent reads
# for the "acquired" / "rejected:N" markers.
_HOLD_SCRIPT = """
import sys
from pathlib import Path
from beads_orch.loop import _acquire_lock

_orig_stdout = sys.stdout
sys.stdout = sys.stderr
try:
    release = _acquire_lock(Path(sys.argv[1]))
    sys.stdout = _orig_stdout
    sys.stdout.write("acquired\\n")
    sys.stdout.flush()
    sys.stdin.readline()
    release()
    sys.exit(0)
except SystemExit as e:
    sys.stdout = _orig_stdout
    sys.stdout.write("rejected:" + str(e.code) + "\\n")
    sys.stdout.flush()
    sys.exit(e.code if isinstance(e.code, int) else 2)
"""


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
    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + os.pathsep + env.get("PYTHONPATH", "")
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", _HOLD_SCRIPT, str(lock_path)],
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
    # REQ-7 case (e): the loser MUST exit 2, not merely fail to acquire.
    rejected = [r for r in results if r != "acquired"]
    assert rejected == ["rejected:2"], f"Loser must report rejected:2, got results: {results}"
    exit_codes = [p.returncode for p in procs]
    assert sorted(exit_codes) == [0, 2], f"Expected exit codes 0 and 2, got {exit_codes}"


def test_concurrent_cold_acquisition(tmp_path):
    """Exactly one winner when two processes race to create a fresh lock on a free data dir.

    No lock file exists at start. The first process to O_CREAT|O_EXCL-open the
    file wins; the other finds the file already present, reads a live lock, and
    exits 2.  REQ-7 case (e): free data dir, two concurrent cold acquisitions ->
    exactly one wins and the other exits 2.
    """
    lock_path = tmp_path / "orch.lock"
    # No lock file written — this is the cold / free-data-dir case.

    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + os.pathsep + env.get("PYTHONPATH", "")
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", _HOLD_SCRIPT, str(lock_path)],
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
    # REQ-7 case (e): the loser MUST exit 2, not merely fail to acquire.
    rejected = [r for r in results if r != "acquired"]
    assert rejected == ["rejected:2"], f"Loser must report rejected:2, got results: {results}"
    exit_codes = [p.returncode for p in procs]
    assert sorted(exit_codes) == [0, 2], f"Expected exit codes 0 and 2, got {exit_codes}"


# --- REQ-7 edge cases: malformed input, field validation, and output content ---


def test_lock_file_records_pid_host_start(tmp_path):
    """REQ-7: the created lock MUST record pid (int), host (this hostname), start (ISO datetime str)."""
    import re

    lock_path = tmp_path / "orch.lock"
    # Subprocess acquires the lock, emits JSON with the lock contents and its own
    # PID so we can verify all three required fields, then waits for a release signal.
    read_and_hold = """
import json, os, sys
from pathlib import Path
from beads_orch.loop import _acquire_lock

lock_path = Path(sys.argv[1])
release = _acquire_lock(lock_path)
try:
    content = lock_path.read_text(encoding="utf-8")
    sys.stdout.write(json.dumps({"lock": json.loads(content), "our_pid": os.getpid()}) + "\\n")
    sys.stdout.flush()
    sys.stdin.readline()
finally:
    release()
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [sys.executable, "-c", read_and_hold, str(lock_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        env=env,
    )
    line = proc.stdout.readline().strip()
    proc.stdin.write("release\n")
    proc.stdin.close()
    proc.wait()

    report = json.loads(line)
    data = report["lock"]
    assert isinstance(data["pid"], int)
    assert data["pid"] == report["our_pid"]
    assert data["host"] == socket.gethostname()
    assert isinstance(data["start"], str)
    assert re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$", data["start"])


def test_malformed_lock_exits_2(workspace):
    """REQ-7: a corrupt (non-JSON) lock file is treated as a running instance — exit 2, fail-safe."""
    ws = workspace()
    p = _lock_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("not valid json", encoding="utf-8")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2


def test_empty_lock_file_exits_2(workspace):
    """REQ-7: an empty lock file (e.g. crashed mid-write) is treated as a running instance — exit 2."""
    ws = workspace()
    p = _lock_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("", encoding="utf-8")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2


def test_lock_with_string_pid_exits_2(workspace):
    """REQ-7: a lock whose pid field is not an int exits 2 unconditionally (guards non-int pid check)."""
    ws = workspace()
    p = _lock_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(
            {"pid": "not-a-number", "host": socket.gethostname(), "start": "2026-01-01T00:00:00"}
        ),
        encoding="utf-8",
    )
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2


def test_live_pid_lock_output_names_host_and_start(workspace):
    """REQ-7: exit-2 output MUST name PID, host name AND start time (all three required fields)."""
    ws = workspace()
    start = "2026-01-01T00:00:00"
    _write_lock(ws, os.getpid(), socket.gethostname(), start)
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    assert str(os.getpid()) in combined
    assert socket.gethostname() in combined
    assert start in combined


def test_other_host_lock_output_names_host_and_start(workspace):
    """REQ-7: the cross-host exit-2 output MUST name the foreign host name AND start time."""
    ws = workspace()
    foreign_host = "some-other-host.example.invalid"
    start = "2025-12-31T23:59:59"
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    dead_pid = proc.pid
    _write_lock(ws, dead_pid, foreign_host, start)
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    assert foreign_host in combined
    assert start in combined
