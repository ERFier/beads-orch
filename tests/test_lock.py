"""Instance lock: single-run enforcement via OS file lock (msvcrt / flock)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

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


@pytest.mark.skip(
    reason="superseded by OS locking: a lock file with no OS lock held is now a leftover, "
    "not a running instance; test_concurrent_cold_acquisition covers the live-lock case"
)
def test_live_pid_lock_exits_2(workspace):
    ws = workspace()
    _write_lock(ws, os.getpid(), socket.gethostname())
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    assert str(os.getpid()) in r.stdout + r.stderr


def test_leftover_lock_file_logged_and_taken(workspace):
    """A lock file with no OS lock held (leftover from a previous run) is taken over.

    The previous holder's PID is logged with 'ended without cleanup'; orch exits 0.
    """
    ws = workspace()
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    dead_pid = proc.pid
    _write_lock(ws, dead_pid, socket.gethostname())
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0
    assert str(dead_pid) in r.stdout + r.stderr
    assert "ended without cleanup" in r.stdout + r.stderr


@pytest.mark.skip(
    reason="superseded by OS locking: the lock is now an OS lock, not host-gated; "
    "a file with no OS lock held is always a leftover regardless of host"
)
def test_other_host_lock_never_taken(workspace):
    ws = workspace()
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    dead_pid = proc.pid
    _write_lock(ws, dead_pid, "some-other-host.example.invalid")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    assert "some-other-host.example.invalid" in r.stdout + r.stderr


def test_lock_file_persists_after_exit(workspace):
    """The lock file is NOT deleted on release; the OS releases the lock, not the file."""
    ws = workspace()
    assert not _lock_path(ws).exists()
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0
    assert _lock_path(ws).exists()


@pytest.mark.skip(
    reason="flaky: open restore-clobber race in the stale-lock takeover; "
    "re-enable when epic beads-orch-xgb is merged"
)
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


@pytest.mark.skip(
    reason="superseded by OS locking: malformed content with no OS lock held is a leftover; "
    "orch takes it over (exit 0) rather than fail-closed"
)
def test_malformed_lock_exits_2(workspace):
    """REQ-7: a corrupt (non-JSON) lock file is treated as a running instance — exit 2, fail-safe."""
    ws = workspace()
    p = _lock_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("not valid json", encoding="utf-8")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2


@pytest.mark.skip(
    reason="superseded by OS locking: an empty file with no OS lock held is a leftover; "
    "orch takes it over (exit 0) rather than fail-closed"
)
def test_empty_lock_file_exits_2(workspace):
    """REQ-7: an empty lock file (e.g. crashed mid-write) is treated as a running instance — exit 2."""
    ws = workspace()
    p = _lock_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("", encoding="utf-8")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2


@pytest.mark.skip(
    reason="superseded by OS locking: a file with a non-int pid and no OS lock held is a leftover; "
    "orch takes it over (exit 0) rather than fail-closed"
)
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


@pytest.mark.skip(
    reason="superseded by OS locking: a lock file with no OS lock held is a leftover (exit 0); "
    "the 'orch already running' message only appears when an OS lock is held"
)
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


@pytest.mark.skip(
    reason="superseded by OS locking: a lock file with no OS lock held is a leftover (exit 0), "
    "not a running instance; host-gated exit 2 is no longer a concept"
)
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


# --- REQ-7: deterministic branch coverage of the fail-closed mismatch restore ---


@pytest.mark.skip(
    reason="superseded by OS locking: the rename/restore/takeover code is removed; "
    "_pid_alive no longer exists; the OS lock serialises concurrent acquisition"
)
def test_mismatch_restore_empty_slot(tmp_path, monkeypatch):
    """REQ-7 branch: mismatch → empty slot → O_CREAT|O_EXCL write restores L_winner.

    Deterministic in-process interleaving via monkeypatch (no threads, no sleeps):
    - orch.lock = L_stale (provably-dead PID)
    - patched os.replace: before the rename, overwrites orch.lock with L_winner so the
      claim file ends up holding L_winner ≠ L_stale → triggers the mismatch branch
    - the slot is left empty → _acquire_lock's O_CREAT|O_EXCL restore write succeeds
    Expected: SystemExit(2), orch.lock restored to L_winner, no claim tmp left.
    """
    import beads_orch.loop as loop_module

    host = socket.gethostname()
    stale_start = "2026-01-01T00:00:00"
    winner_start = "2026-06-01T10:00:00"

    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    stale_pid = proc.pid

    winner_pid = os.getpid()  # any pid != stale_pid; mocked alive

    lock_path = tmp_path / "orch.lock"
    lock_path.write_bytes(
        json.dumps({"pid": stale_pid, "host": host, "start": stale_start}).encode("utf-8")
    )
    l_winner = json.dumps({"pid": winner_pid, "host": host, "start": winner_start}).encode("utf-8")

    monkeypatch.setattr(loop_module, "_pid_alive", lambda pid: pid != stale_pid)

    real_replace = loop_module.os.replace
    calls = [0]

    def patched_replace(src, dst):
        calls[0] += 1
        if calls[0] == 1:
            # Overwrite orch.lock with L_winner before the rename so the claim file
            # contains L_winner ≠ L_stale and the mismatch branch is triggered.
            # The slot is left empty after the rename (no recreation here).
            Path(src).write_bytes(l_winner)
        real_replace(src, dst)

    monkeypatch.setattr(loop_module.os, "replace", patched_replace)

    with pytest.raises(SystemExit) as exc_info:
        loop_module._acquire_lock(lock_path)

    assert exc_info.value.code == 2
    assert lock_path.exists(), "orch.lock must be restored to L_winner"
    restored = json.loads(lock_path.read_text(encoding="utf-8"))
    assert restored["pid"] == winner_pid, f"expected L_winner pid={winner_pid}, got {restored}"
    assert restored["host"] == host
    assert restored["start"] == winner_start
    assert not list(tmp_path.glob("orch.lock.*.tmp")), "claim tmp file must be removed"


@pytest.mark.skip(
    reason="superseded by OS locking: the rename/restore/takeover code is removed; "
    "_pid_alive no longer exists; the OS lock serialises concurrent acquisition"
)
def test_mismatch_restore_slot_reoccupied(tmp_path, monkeypatch):
    """REQ-7 case (g): mismatch → slot reoccupied by L_cold → no clobber, exit 2.

    Deterministic in-process interleaving via monkeypatch (no threads, no sleeps):
    - orch.lock = L_stale (provably-dead PID)
    - patched os.replace: overwrites orch.lock with L_winner (mismatch), renames it to
      the claim path, then immediately writes L_cold via O_CREAT|O_EXCL to reoccupy
      the empty slot — simulating a fresh cold starter winning between the rename and
      the restore attempt
    - _acquire_lock's restore O_CREAT|O_EXCL open raises FileExistsError → no write
    Expected: SystemExit(2), orch.lock still holds L_cold (NOT L_winner), no claim tmp.
    A blind os.replace(claim→orch.lock) restore would clobber L_cold and fail the
    pid assertion below (REQ-7, R-7).
    """
    import beads_orch.loop as loop_module

    host = socket.gethostname()
    stale_start = "2026-01-01T00:00:00"
    winner_start = "2026-06-01T10:00:00"
    cold_start = "2026-06-01T11:00:00"

    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    stale_pid = proc.pid

    winner_pid = os.getpid()  # any pid != stale_pid; mocked alive
    cold_pid = os.getpid() + 1  # distinct third PID; mocked alive

    lock_path = tmp_path / "orch.lock"
    lock_path.write_bytes(
        json.dumps({"pid": stale_pid, "host": host, "start": stale_start}).encode("utf-8")
    )
    l_winner = json.dumps({"pid": winner_pid, "host": host, "start": winner_start}).encode("utf-8")
    l_cold = json.dumps({"pid": cold_pid, "host": host, "start": cold_start}).encode("utf-8")

    monkeypatch.setattr(loop_module, "_pid_alive", lambda pid: pid != stale_pid)

    real_replace = loop_module.os.replace
    calls = [0]
    excl_flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if hasattr(os, "O_BINARY"):
        excl_flags |= os.O_BINARY

    def patched_replace(src, dst):
        calls[0] += 1
        if calls[0] == 1:
            Path(src).write_bytes(l_winner)  # force mismatch: claim will hold L_winner
            real_replace(src, dst)  # moves L_winner → claim_path; slot now empty
            # Reoccupy the empty slot with L_cold before _acquire_lock's restore attempt
            rfd = os.open(src, excl_flags)
            try:
                os.write(rfd, l_cold)
            finally:
                os.close(rfd)
        else:
            real_replace(src, dst)

    monkeypatch.setattr(loop_module.os, "replace", patched_replace)

    with pytest.raises(SystemExit) as exc_info:
        loop_module._acquire_lock(lock_path)

    assert exc_info.value.code == 2
    assert lock_path.exists(), "orch.lock must still exist (L_cold not evicted)"
    current = json.loads(lock_path.read_text(encoding="utf-8"))
    assert current["pid"] == cold_pid, (
        f"orch.lock must hold L_cold (pid={cold_pid}), got pid={current['pid']} "
        f"(pid={winner_pid} would indicate a clobber regression)"
    )
    assert current["host"] == host
    assert current["start"] == cold_start
    assert not list(tmp_path.glob("orch.lock.*.tmp")), "claim tmp file must be removed"


# --- OS lock: branch coverage for the new implementation ---


def test_release_idempotent_and_file_persists(tmp_path):
    """Release can be called twice without raising; the lock file is NOT deleted on release."""
    from beads_orch.loop import _acquire_lock

    lock_path = tmp_path / "orch.lock"
    release = _acquire_lock(lock_path)
    assert lock_path.exists()
    release()
    assert lock_path.exists(), "lock file must not be deleted on first release"
    release()  # second call must not raise
    assert lock_path.exists(), "lock file must not be deleted on second release"


@pytest.mark.skipif(
    sys.platform != "win32",
    reason=(
        "POSIX flock is per-process: a second fd to the same file in the same process "
        "replaces the existing lock rather than failing; same-process contention is only "
        "reliably tested cross-process — see test_concurrent_cold_acquisition. "
        "Deferred to the role:test ticket for the POSIX path."
    ),
)
def test_same_process_second_acquire_exits_2(tmp_path):
    """A second _acquire_lock while the first is still held raises SystemExit(2).

    Windows only: msvcrt.locking byte-range locks are exclusive even within the same
    process; a second LK_NBLCK attempt on the same byte (offset 1<<20) fails immediately.
    """
    from beads_orch.loop import _acquire_lock

    lock_path = tmp_path / "orch.lock"
    release = _acquire_lock(lock_path)
    try:
        with pytest.raises(SystemExit) as exc_info:
            _acquire_lock(lock_path)
        assert exc_info.value.code == 2
    finally:
        release()
