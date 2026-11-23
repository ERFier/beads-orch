"""Instance lock: single-run enforcement via OS file lock (msvcrt / flock)."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import (
    ORCH_DEADLINE,
    ORCH_RUN_DEADLINE,
    PROC_DEADLINE,
    run_with_deadline,
)

# Force the subprocess to use this worktree's source tree, not the editable
# install that may point to a different worktree.
_SRC = str(Path(__file__).parents[2] / "src")

pytestmark = [pytest.mark.serial, pytest.mark.component("dispatch")]


def _env_with_src():
    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _orch(ws, *args, timeout=None):
    if timeout is None:
        timeout = ORCH_RUN_DEADLINE if args[:1] == ("run",) else ORCH_DEADLINE
    return run_with_deadline(
        [sys.executable, "-m", "beads_orch", *args],
        timeout=timeout,
        what=f"orch {args}",
        cwd=ws.root / "sys",
        env=_env_with_src(),
    )


def _lock_path(ws) -> Path:
    # Use the resolved path so it matches C.data inside the subprocess.
    return (ws.root / "sys").resolve() / ".orchestra" / "orch.lock"


def _write_lock(ws, pid, host, start="2026-01-01T00:00:00"):
    p = _lock_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"pid": pid, "host": host, "start": start}), encoding="utf-8")


# Holder script: acquires the OS lock via _acquire_lock, reports "acquired" on stdout,
# holds the lock until the parent closes stdin, then releases and exits 0.
# sys.stdout is redirected to sys.stderr during _acquire_lock so log() calls don't
# pollute the pipe the parent reads for the "acquired" signal.
_HOLDER_SCRIPT = """\
import os, sys
from pathlib import Path

_orig_stdout = sys.stdout
sys.stdout = sys.stderr
from beads_orch.app.loop.recovery import _acquire_lock

lock_path = Path(sys.argv[1])
release = _acquire_lock(lock_path)
sys.stdout = _orig_stdout
# Include os.getpid() so the parent can verify the PID that the lock file records.
# On Windows, proc.pid (Popen.pid) may differ from os.getpid() when the venv
# python.exe creates an intermediate process before running the interpreter.
sys.stdout.write(f"acquired {os.getpid()}\\n")
sys.stdout.flush()
sys.stdin.read()
release()
sys.exit(0)
"""

# Bare OS-lock holder: opens the file, acquires the OS lock byte, then reports
# "acquired" without writing any JSON content.  Used to test the "holder has not
# written its details yet" scenario — a second start should report "unknown".
_BARE_LOCK_SCRIPT = """\
import os, sys

LOCK_OFFSET = 1 << 20
lock_path = sys.argv[1]

flags = os.O_RDWR | os.O_CREAT
if hasattr(os, "O_BINARY"):
    flags |= os.O_BINARY
fd = os.open(lock_path, flags, 0o644)

if sys.platform == "win32":
    import msvcrt
    os.lseek(fd, LOCK_OFFSET, 0)
    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
else:
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

sys.stdout.write("acquired\\n")
sys.stdout.flush()
sys.stdin.read()

if sys.platform == "win32":
    import msvcrt as _m
    try:
        os.lseek(fd, LOCK_OFFSET, 0)
        _m.locking(fd, _m.LK_UNLCK, 1)
    except OSError:
        pass
try:
    os.close(fd)
except OSError:
    pass
sys.exit(0)
"""

# Racer script: tries _acquire_lock and immediately writes "0" (acquired) or "2"
# (refused) on stdout; the winner blocks on stdin and releases only once the parent
# closes it (after reading every racer's line), so the result does not depend on how
# long the other racers take to start.
# sys.stdout is redirected to sys.stderr during _acquire_lock so log() messages
# don't pollute the single-character result the parent reads.
_RACER_SCRIPT = """\
import sys, time
from pathlib import Path

_orig_stdout = sys.stdout
sys.stdout = sys.stderr
from beads_orch.app.loop.recovery import _acquire_lock

lock_path = Path(sys.argv[1])
try:
    release = _acquire_lock(lock_path)
    sys.stdout = _orig_stdout
    sys.stdout.write("0\\n")
    sys.stdout.flush()
    sys.stdin.readline()
    release()
    sys.exit(0)
except SystemExit as e:
    sys.stdout = _orig_stdout
    code = e.code if isinstance(e.code, int) else 2
    sys.stdout.write(str(code) + "\\n")
    sys.stdout.flush()
    sys.exit(code)
except Exception:
    sys.stdout = _orig_stdout
    sys.stdout.write("1\\n")
    sys.stdout.flush()
    sys.exit(1)
"""


# --- REQ-7 case (a): second start names the holder ---


def test_second_start_names_holder(workspace):
    """REQ-7 case (a): second start while OS lock is held exits 2 naming PID, host and start."""
    ws = workspace()
    lock_path = _lock_path(ws)
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    proc = subprocess.Popen(
        [sys.executable, "-c", _HOLDER_SCRIPT, str(lock_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=_env_with_src(),
    )
    try:
        line = proc.stdout.readline().strip()
        assert line.startswith("acquired "), f"holder did not acquire: {line!r}"
        # Parse the PID the holder wrote to the lock file (os.getpid() inside the
        # script, which may differ from proc.pid on Windows when the venv python.exe
        # creates an intermediate launcher process before running the interpreter).
        holder_pid = line.split()[1]

        r = _orch(ws, "run", "--once", timeout=PROC_DEADLINE)
        combined = r.stdout + r.stderr

        assert r.returncode == 2
        assert holder_pid in combined
        assert socket.gethostname() in combined
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=PROC_DEADLINE)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


# --- REQ-7 case (b): lock held but file empty → "unknown" ---


def test_held_empty_file_reports_unknown(workspace):
    """REQ-7 case (b): OS lock held on an empty file → second start reports the holder as 'unknown'."""
    ws = workspace()
    lock_path = _lock_path(ws)
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    proc = subprocess.Popen(
        [sys.executable, "-c", _BARE_LOCK_SCRIPT, str(lock_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        line = proc.stdout.readline().strip()
        assert line == "acquired", f"bare holder did not acquire: {line!r}"

        r = _orch(ws, "run", "--once", timeout=PROC_DEADLINE)
        combined = r.stdout + r.stderr

        assert r.returncode == 2
        assert "unknown" in combined
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=PROC_DEADLINE)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


# --- REQ-7 case (c): killed holder → next start acquires without intervention ---


def test_killed_holder_next_start_succeeds(workspace):
    """REQ-7 case (c): killing the holder releases the OS lock; the next start acquires it."""
    ws = workspace()
    lock_path = _lock_path(ws)
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    proc = subprocess.Popen(
        [sys.executable, "-c", _HOLDER_SCRIPT, str(lock_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=_env_with_src(),
    )
    line = proc.stdout.readline().strip()
    assert line.startswith("acquired "), f"holder did not acquire: {line!r}"

    # Kill without any cleanup — the OS releases the file lock on process death.
    proc.kill()
    proc.wait(timeout=PROC_DEADLINE)
    proc.stdin.close()

    r = _orch(ws, "run", "--once")
    assert r.returncode == 0


# --- REQ-7 case (d): leftover files (no OS lock held) never block a start ---


def test_leftover_files_never_block(workspace):
    """REQ-7 case (d): empty, garbled and old-format leftover files never block a start.

    Spec scenarios: Empty file and Leftover from a crash.  When the leftover names a
    previous PID, orch logs that the previous run ended without cleanup.
    """
    ws = workspace()
    lock_path = _lock_path(ws)
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    # Empty leftover: file exists but is empty and not locked.
    lock_path.write_text("", encoding="utf-8")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0, f"empty leftover blocked start: {r.stdout + r.stderr}"

    # Garbled leftover: non-JSON content, not locked.
    lock_path.write_text("not valid json", encoding="utf-8")
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0, f"garbled leftover blocked start: {r.stdout + r.stderr}"

    # Old-format leftover: valid JSON naming a dead PID, not locked.
    dummy = subprocess.Popen([sys.executable, "-c", ""])
    dummy.wait(timeout=PROC_DEADLINE)
    dead_pid = dummy.pid
    _write_lock(ws, dead_pid, socket.gethostname())
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0, f"old-format leftover blocked start: {r.stdout + r.stderr}"
    assert "ended without cleanup" in r.stdout + r.stderr


# --- REQ-7 case (e): exactly one winner among four concurrent cold starts ---


def test_four_concurrent_cold_starts(tmp_path):
    """REQ-7 case (e): 4 concurrent cold starts × 20 rounds → exactly one exit-0 per round.

    Each racer reports its outcome on stdout and exits once the parent has read all four results.
    Every subprocess call is bounded by a hard timeout so the test cannot hang.
    """
    lock_path = tmp_path / "orch.lock"
    env = _env_with_src()

    for round_num in range(20):
        procs = [
            subprocess.Popen(
                [sys.executable, "-c", _RACER_SCRIPT, str(lock_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                env=env,
            )
            for _ in range(4)
        ]

        # Each racer writes exactly one line before blocking or exiting.
        results = []
        for p in procs:
            line = p.stdout.readline().strip()
            results.append(int(line) if line.isdigit() else -1)

        # Every racer has reported: let the winner release the lock and exit.
        for p in procs:
            try:
                p.stdin.close()
            except OSError:
                pass  # a loser may already have exited

        for p in procs:
            try:
                p.wait(timeout=PROC_DEADLINE)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                pytest.fail(f"round {round_num}: racer did not exit within timeout")

        winners = sum(1 for r in results if r == 0)
        assert winners == 1, (
            f"round {round_num}: expected exactly 1 winner, got {winners} from {results}"
        )
        assert all(r == 2 for r in results if r != 0), (
            f"round {round_num}: losers must exit 2, got {results}"
        )


# --- REQ-7 case (f): lock file kept and lockable after a normal exit ---


def test_lock_file_kept_and_lockable_after_exit(workspace):
    """REQ-7 case (f): after orch run --once returns the lock file exists and its lock is free."""
    ws = workspace()
    lock_path = _lock_path(ws)

    assert not lock_path.exists()
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0
    assert lock_path.exists(), "lock file must not be deleted on normal exit"

    # Lock is free: a second run must also succeed.
    r2 = _orch(ws, "run", "--once")
    assert r2.returncode == 0


def test_lock_clean_exit_no_ended_without_cleanup(workspace):
    """After a clean exit the holder record is cleared, so the next start logs no warning."""
    ws = workspace()
    lock_path = _lock_path(ws)

    r = _orch(ws, "run", "--once")
    assert r.returncode == 0
    assert lock_path.exists()
    assert lock_path.read_text(encoding="utf-8") == ""

    r2 = _orch(ws, "run", "--once")
    assert r2.returncode == 0
    assert "ended without cleanup" not in r2.stdout + r2.stderr


# --- Lock file content validation ---


def test_lock_file_records_pid_host_start(tmp_path):
    """Lock file records pid (int), host (this hostname) and start (ISO datetime string)."""
    lock_path = tmp_path / "orch.lock"
    script = """\
import json, os, sys, time
from pathlib import Path

_orig_stdout = sys.stdout
sys.stdout = sys.stderr
from beads_orch.app.loop.recovery import _acquire_lock

lock_path = Path(sys.argv[1])
release = _acquire_lock(lock_path)
sys.stdout = _orig_stdout
content = lock_path.read_text(encoding="utf-8")
sys.stdout.write(json.dumps({"lock": json.loads(content), "our_pid": os.getpid()}) + "\\n")
sys.stdout.flush()
time.sleep(0.1)
release()
"""
    r = subprocess.run(
        [sys.executable, "-c", script, str(lock_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_env_with_src(),
        timeout=PROC_DEADLINE,
    )
    assert r.returncode == 0
    report = json.loads(r.stdout.strip())
    data = report["lock"]
    assert isinstance(data["pid"], int)
    assert data["pid"] == report["our_pid"]
    assert data["host"] == socket.gethostname()
    assert isinstance(data["start"], str)
    assert re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$", data["start"])


# --- In-process unit tests ---


def test_release_idempotent_and_file_persists(tmp_path):
    """Release can be called twice without raising; the lock file is never deleted."""
    from beads_orch.app.loop.recovery import _acquire_lock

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
        "reliably tested cross-process — see test_four_concurrent_cold_starts. "
        "Deferred to the role:test ticket for the POSIX path."
    ),
)
def test_same_process_second_acquire_exits_2(tmp_path):
    """Windows only: a second _acquire_lock while the first is still held raises SystemExit(2).

    msvcrt.locking byte-range locks are exclusive even within the same process; a second
    LK_NBLCK attempt on the same byte (offset 1<<20) fails immediately.
    """
    from beads_orch.app.loop.recovery import _acquire_lock

    lock_path = tmp_path / "orch.lock"
    release = _acquire_lock(lock_path)
    try:
        with pytest.raises(SystemExit) as exc_info:
            _acquire_lock(lock_path)
        assert exc_info.value.code == 2
    finally:
        release()
