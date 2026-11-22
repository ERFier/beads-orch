"""Logging and subprocess helpers."""

from __future__ import annotations

import codecs
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import unicodedata
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from . import secrets

SCRUBBED_VARS = (
    "ORCH_CONFIG",
    "VIRTUAL_ENV",
    "PYTHONHOME",
    "PYTHONPATH",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CERT_PATH",
    "DOCKER_TLS_VERIFY",
    "CONTAINER_HOST",
    "CONTAINER_CONNECTION",
    "CONTAINER_SSHKEY",
)


def parse_time(v: object) -> datetime | None:
    """A stored UTC timestamp ('...Z' or '...+00:00') as an aware datetime; None if not one."""
    if not isinstance(v, str):
        return None
    try:
        t = datetime.fromisoformat(v.strip())
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def utc_z(t: datetime | None = None) -> str:
    """`YYYY-MM-DDTHH:MM:SSZ` of t (default now) in UTC."""
    return (t or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


_log_lock = threading.Lock()
_console_fd: list[int | None] = [None]


def open_console_log(path: Path) -> None:
    """Mirror every console line into this file of orch's own (never raises)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    except OSError:
        return
    old, _console_fd[0] = _console_fd[0], fd
    if old is not None:
        os.close(old)


def console_write(line: str) -> None:
    """Write one finished line with os.write to the console log file and to stdout.

    Safe in a signal handler: it bypasses the buffered stdout. A reader that went away
    (EPIPE) only silences the console (console_gone); the log file keeps the line.
    """
    data = line.encode("utf-8", "replace")
    fd = _console_fd[0]
    if fd is not None:
        try:
            os.write(fd, data)
        except OSError:
            pass
    try:
        os.write(1, data)
    except OSError:
        console_gone()


def console_gone() -> None:
    """The console reader is gone: point stdout and stderr at the null device."""
    try:
        null = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(null, 1)
            os.dup2(null, 2)
        finally:
            os.close(null)
    except OSError:
        pass


class _GuardedStream:
    """Wrap a text stream so that a vanished reader never raises into the loop."""

    def __init__(self, stream) -> None:
        self._stream = stream

    def write(self, text):
        try:
            return self._stream.write(text)
        except BrokenPipeError:
            console_gone()
            return len(text)

    def flush(self) -> None:
        try:
            self._stream.flush()
        except BrokenPipeError:
            console_gone()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def guard_console() -> None:
    """Install the guard on stdout and stderr (used by commands that change state)."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if not isinstance(stream, _GuardedStream):
            setattr(sys, name, _GuardedStream(stream))


def log(msg: str) -> None:
    with _log_lock:  # lines of different threads never interleave
        line = f"[orch {time.strftime('%H:%M:%S')}] {msg}\n"
        fd = _console_fd[0]
        if fd is not None:
            try:
                os.write(fd, line.encode("utf-8", "replace"))
            except OSError:
                pass
        try:
            sys.stdout.write(line)
            sys.stdout.flush()
        except BrokenPipeError:
            console_gone()


def resolve(cmd: list[str]) -> list[str]:
    """Replace a bare program name with its full PATH-resolved path.

    If cmd[0] already contains a path separator it is returned unchanged.
    Raises FileNotFoundError when the name is not found on PATH.
    """
    name = cmd[0]
    if os.sep in name or (os.altsep and os.altsep in name):
        return cmd
    p = shutil.which(name)
    if p is None:
        raise FileNotFoundError(f"{name} not found on PATH")
    return [p, *cmd[1:]]


def program_path(prog: str) -> str | None:
    try:
        path = resolve([prog])[0]
    except FileNotFoundError:
        return None
    if os.path.dirname(prog) and not (Path(path).is_file() and os.access(path, os.X_OK)):
        return None
    return path


def child_env(base=None):
    """Return a copy of base (default os.environ) without the secret variables (REQ-205 d)."""
    env = dict(os.environ if base is None else base)
    for k in secrets.child_env_drop(env):
        env.pop(k, None)
    return env


def _kill_tree(p: subprocess.Popen) -> None:
    """Kill p's process group/tree: SIGTERM then SIGKILL after 5 s on POSIX, taskkill on Windows."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(p.pid)],
            capture_output=True,
            env=child_env(),
        )
    else:
        import signal

        try:
            pgid = os.getpgid(p.pid)
        except ProcessLookupError:
            return
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass


SAMPLE_INTERVAL_S = 2.0


class _Run:
    """A registered running process group: its leader and the peak RSS seen so far (bytes)."""

    def __init__(self, p: subprocess.Popen, proc_root: Path) -> None:
        self.p = p
        self.proc_root = proc_root
        self.peak: int | None = None
        self.thread_id = threading.get_ident()
        self.latest: int | None = None

    def sample(self) -> None:
        # Under the lock _reap reaps under: a reaped leader frees its pgid for reuse, and a
        # scan of a reused pgid would count an unrelated process group.
        with _groups_lock:
            if _groups.get(self.p.pid) is not self:
                return
            rss = group_rss(self.p.pid, self.proc_root)
            self.latest = rss
            if rss is not None and (self.peak is None or rss > self.peak):
                self.peak = rss


_groups: dict[int, _Run] = {}
_groups_lock = threading.Lock()
_sampler: threading.Thread | None = None


def current_rss_mb(thread_id: int) -> float | None:
    """Latest RSS sum of groups registered by this thread; None without samples."""
    with _groups_lock:
        samples = [run.latest for run in _groups.values() if run.thread_id == thread_id]
    if not samples or any(sample is None for sample in samples):
        return None
    return sum(sample for sample in samples if sample is not None) / 1048576


def group_rss(pgid: int, proc_root: Path = Path("/proc")) -> int | None:
    """Sum of the resident set sizes (bytes) of all processes in group pgid; None without /proc.

    Unreadable or vanished entries are skipped.
    """
    scan = group_scan(pgid, proc_root)
    return None if scan is None else scan[0]


def current_group_cpu(thread_id: int | None = None) -> dict[int, float] | None:
    """CPU seconds per live pid of the group this thread registered last; None without one."""
    tid = threading.get_ident() if thread_id is None else thread_id
    with _groups_lock:
        runs = [run for run in _groups.values() if run.thread_id == tid]
        if not runs:
            return None
        scan = group_scan(runs[-1].p.pid, runs[-1].proc_root)
    return None if scan is None else scan[1]


def group_scan(pgid: int, proc_root: Path = Path("/proc")) -> tuple[int, dict[int, float]] | None:
    """RSS bytes of group pgid and the CPU seconds of each of its live pids; None without /proc.

    CPU is utime + stime + cutime + cstime of /proc/<pid>/stat over SC_CLK_TCK.
    """
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return None
    try:
        page = os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError, AttributeError):
        page = 4096
    try:
        tick = float(os.sysconf("SC_CLK_TCK"))
    except (ValueError, OSError, AttributeError):
        tick = 100.0
    total = 0
    cpu: dict[int, float] = {}
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text(errors="replace").rpartition(")")[2].split()
            if int(fields[2]) != pgid:
                continue
            rss = int((entry / "statm").read_text().split()[1]) * page
            after = (entry / "stat").read_text(errors="replace").rpartition(")")[2].split()
            if int(after[2]) != pgid:
                continue
            total += rss
        except (OSError, ValueError, IndexError):
            continue
        try:
            cpu[int(entry.name)] = sum(int(x) for x in fields[11:15]) / tick
        except ValueError:
            cpu[int(entry.name)] = 0.0
    return total, cpu


def _sample_loop() -> None:
    while True:
        time.sleep(SAMPLE_INTERVAL_S)
        with _groups_lock:
            runs = list(_groups.values())
        for run in runs:
            run.sample()


def register(p: subprocess.Popen, proc_root: Path = Path("/proc")) -> _Run:
    """Register p's process group, sample it once and start the sampler thread if needed."""
    global _sampler
    run = _Run(p, proc_root)
    with _groups_lock:
        _groups[p.pid] = run
        if _sampler is None or not _sampler.is_alive():
            _sampler = threading.Thread(target=_sample_loop, daemon=True, name="rss-sampler")
            _sampler.start()
    run.sample()
    return run


def unregister(run: _Run) -> None:
    with _groups_lock:
        if _groups.get(run.p.pid) is run:
            del _groups[run.p.pid]


def kill_registered() -> int:
    """Kill every registered process group under the registry lock; return how many."""
    with _groups_lock:
        runs = list(_groups.values())
        for run in runs:
            _kill_tree(run.p)
    return len(runs)


_abort = threading.Event()


def abort_registered() -> int:
    """Second interrupt: kill every registered group; running `sh` calls raise KeyboardInterrupt.

    Each worker thread then runs its own interrupt path (restore the ticket, end leftovers).
    """
    _abort.set()
    return kill_registered()


def clear_abort() -> None:
    _abort.clear()


def _reap(run: _Run) -> float | None:
    """Poll the leader; once it ended, reap it, set returncode and unregister.

    Returns the CPU seconds (user + system, leader and its waited-for descendants), or -1.0
    while the leader still runs. None on Windows (reaped by Popen.wait there).
    """
    p = run.p
    if sys.platform == "win32":
        try:
            p.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            return -1.0
        unregister(run)
        return None
    waitid = getattr(os, "waitid", None)
    if waitid is not None:
        try:
            if waitid(os.P_PID, p.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                run.sample()  # last look before the leader is reaped
        except ChildProcessError:
            pass
    with _groups_lock:
        try:
            pid, status, usage = os.wait4(p.pid, os.WNOHANG)
        except ChildProcessError:
            pid, status, usage = p.pid, 0, None
        if pid == 0:
            return -1.0
        if usage is not None:
            p.returncode = os.waitstatus_to_exitcode(status)
        elif p.returncode is None:
            p.returncode = 0
        if _groups.get(p.pid) is run:
            del _groups[p.pid]
    return None if usage is None else usage.ru_utime + usage.ru_stime


def find_marked(
    run_id: str,
    proc_root: Path = Path("/proc"),
    uid: int | None = None,
    self_pid: int | None = None,
) -> list[int]:
    """PIDs of own processes whose environment holds exactly ORCH_RUN_ID=<run_id> (REQ-22).

    Selection is by the environment marker only, never by command line. Processes of other
    users and orch itself are skipped, as is every entry that vanishes or denies access.
    """
    uid = os.getuid() if uid is None else uid
    self_pid = os.getpid() if self_pid is None else self_pid
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return []
    found = []
    for entry in entries:
        if not entry.name.isdigit() or int(entry.name) == self_pid:
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
        except OSError:
            continue
        if _has_marker(entry, run_id):
            found.append(int(entry.name))
    return found


def _has_marker(entry: Path, run_id: str) -> bool:
    try:
        environ = (entry / "environ").read_bytes()
    except OSError:
        return False
    return b"ORCH_RUN_ID=" + run_id.encode() in environ.split(b"\0")


_UNSAFE = ("Cc", "Cf", "Zl", "Zp")


def cmdline_of(pid: int, proc_root: Path = Path("/proc")) -> str:
    """First 200 characters of a process's command line for logs; "" when unreadable."""
    try:
        raw = (proc_root / str(pid) / "cmdline").read_bytes()
    except OSError:
        return ""
    text = raw.decode("utf-8", errors="replace")[:200].replace("\0", " ")
    return "".join("?" if unicodedata.category(c) in _UNSAFE else c for c in text).strip()


def _signal(target: int, sig: int, group: bool = False) -> None:
    try:
        (os.killpg if group else os.kill)(target, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _group_alive(pgid: int) -> bool:
    """True while a process group of ours with this id exists (a live group pins its id)."""
    try:
        os.killpg(pgid, 0)
    except OSError:  # ProcessLookupError: empty; PermissionError: reused by someone else's
        return False
    return True


def end_leftovers(
    p: subprocess.Popen, run_id: str, label: str, proc_root: Path = Path("/proc")
) -> list[tuple[int, str]]:
    """End what an agent run left behind; return [(pid, cmdline)] of the marked processes ended.

    Kills p's process group/tree (SIGTERM, then SIGKILL after 5 s). On Linux it also ends every
    own process carrying the run's ORCH_RUN_ID marker the same way, re-checking the marker
    before each signal. macOS and Windows only get the group/tree kill. The group is signalled
    only while it still exists, so a reaped leader's reused PID is never hit.
    """
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, env=child_env()
        )
        return []
    import signal

    group = _group_alive(p.pid)
    if group:
        _signal(p.pid, signal.SIGTERM, group=True)
    ended: list[tuple[int, str]] = []
    targets = []
    if sys.platform.startswith("linux") and proc_root.exists():
        for pid in find_marked(run_id, proc_root):
            entry = proc_root / str(pid)
            if _has_marker(entry, run_id):
                ended.append((pid, cmdline_of(pid, proc_root)))
                targets.append(entry)
                _signal(pid, signal.SIGTERM)
    if group or targets:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and (
            _group_alive(p.pid) or any(_has_marker(e, run_id) for e in targets)
        ):
            time.sleep(0.05)
        for entry in targets:
            if _has_marker(entry, run_id):
                _signal(int(entry.name), signal.SIGKILL)
        if _group_alive(p.pid):
            _signal(p.pid, signal.SIGKILL, group=True)
    for pid, cmd in ended:
        log(f"{label}: ended leftover process {pid}: {cmd}")
    return ended


class OutputCount:
    """Bytes a gate has written to stdout and stderr so far (read by the hang watch)."""

    def __init__(self) -> None:
        self.n = 0


def _drain(stream, buf: list, count: OutputCount | None = None) -> None:
    """Read *stream* into *buf* as bytes arrive until EOF or pipe error.

    Decodes like TextIOWrapper (incremental UTF-8, errors replaced, universal newlines), so the
    text is the same as with `stream.read()`; each chunk adds its size to *count* at once.
    """
    raw = getattr(stream, "buffer", None)
    decoder = io.IncrementalNewlineDecoder(
        codecs.getincrementaldecoder("utf-8")(errors="replace"), translate=True
    )
    try:
        while True:
            if raw is None:
                chunk = stream.read(4096)
                size = len(chunk)
                text = chunk
            else:
                chunk = raw.read1(65536)
                size = len(chunk)
                text = decoder.decode(chunk, final=not chunk)
            if count is not None:
                count.n += size
            if text:
                buf.append(text)
            if not chunk:
                break
    except OSError:
        pass


def own_group() -> dict:
    """Popen kwargs that start a child in its own process group (Windows) or session (POSIX).

    The console interrupt (Ctrl+C, Ctrl+Break) then reaches only orch, whose handler decides
    how to stop; a bd or git call that happens to run at that moment is not killed with it.
    """
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _norm(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def scrub_env(env: dict[str, str], bin_dir: Path) -> dict[str, str]:
    """Return a copy of env without orch's Python environment (ADR-0007 Decision 3).

    Removes SCRUBBED_VARS (including the container engine variables, ADR-0083 Decision 5.1, next
    to ADR-0007), drops PATH entries that resolve to the running interpreter's scripts
    directory or to the virtualenv's bin/Scripts directory, and prepends bin_dir.
    """
    out = {k: v for k, v in env.items() if k not in SCRUBBED_VARS}
    drop = {_norm(sysconfig.get_path("scripts"))}
    venv = env.get("VIRTUAL_ENV")
    if venv:
        drop.add(_norm(os.path.join(venv, "Scripts" if sys.platform == "win32" else "bin")))
    entries = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
    kept = [e for e in entries if not e or _norm(e) not in drop]
    out["PATH"] = os.pathsep.join([str(bin_dir), *kept])
    return out


def _peak_mb(run: _Run) -> int | None:
    return None if run.peak is None else round(run.peak / 1048576)


# fmt: off
def _decode(b: bytes | str | None) -> str:
    """UTF-8 text of captured output, undecodable bytes replaced, line endings untouched."""
    if b is None:
        return ""
    return b if isinstance(b, str) else b.decode("utf-8", errors="replace")


# `scrub=` stays on the `def sh(` line: tests/test_req_agent_env.py finds scrub= call sites by text.
class GateHung(subprocess.TimeoutExpired):
    """A gate stopped by a watch because it showed no activity (ADR-0108)."""

    def __init__(self, cmd, timeout, idle_s: int, after_s: int) -> None:
        super().__init__(cmd, timeout)
        self.idle_s = idle_s
        self.after_s = after_s


def atomic_write(path: Path, data: str | bytes, *, mode: int | None = None) -> None:
    """Write `path` atomically: a temp file in its directory, fsync, then `os.replace`.

    A reader never sees a partial file; on any error the temp file is removed and the error
    raised. The parent directory is not created. `mode` sets the permissions (else 0o600).
    """
    raw = data.encode("utf-8") if isinstance(data, str) else data
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    if os.name != "nt":
        try:
            dfd = os.open(path.parent, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(dfd)
        except OSError:
            pass
        finally:
            os.close(dfd)


def sh(cmd, cwd, check=True, timeout=None, extra_env=None, group=False, scrub=None,
       run_id=None, label="", unset=(), nice=None, binary=False, watch=None, input=None,
       count=None):
# fmt: on
    """Run cmd and capture its output.

    scrub: Path of <data_dir>/bin for agent runs (ADR-0007 Decision 3); only agents.run_agent
    passes it.
    run_id, label: (group=True) end the run's leftover processes after the child ended and
    attach them as `leftovers` to the result or to a raised TimeoutExpired.
    unset: environment keys removed from the child environment after extra_env is applied.
    binary: (group=False) stdout and stderr stay bytes, undecoded.
    count: (group=True) an OutputCount that grows with every chunk the child writes.
    input: (binary=True, group=False) bytes written to the child's stdin.
    nice: (group=True, POSIX) priority of the child's process group, set right after the start
    (ADR-0045 D7); a failure is logged and the run continues.
    watch: (group=True) called on the first wake-up at least 1 s after the last call and once
    after the leader ended. A TimeoutExpired (GateHung) from it ends the run like the deadline;
    any other exception is logged once and disables the watch (ADR-0108).
    """
    if input is not None and not (binary and not group):
        raise ValueError("sh: input= needs binary=True and group=False")
    cmd = resolve(cmd)
    env = os.environ.copy()
    if scrub is not None:
        env = scrub_env(env, scrub)
    env.update(extra_env or {})
    env = child_env(env)
    for key in unset:
        env.pop(key, None)
    if binary and not group:
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            capture_output=True,
            check=check,
            timeout=timeout,
            input=input,
            **own_group(),
        )
    if not group:
        # Decode by hand: text mode would translate a \r in a file name to \n (universal newlines).
        try:
            raw = subprocess.run(
                cmd,
                cwd=cwd,
                env=env,
                capture_output=True,
                check=check,
                timeout=timeout,
                **own_group(),
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            e.stdout = _decode(e.stdout)
            e.stderr = _decode(e.stderr)
            raise
        return subprocess.CompletedProcess(
            raw.args, raw.returncode, _decode(raw.stdout), _decode(raw.stderr)
        )
    popen_kwargs = {
        "cwd": cwd,
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "encoding": "utf-8",
        "errors": "replace",
        **own_group(),
    }
    p = subprocess.Popen(cmd, **popen_kwargs)
    run = register(p)
    cpu: float | None = None
    if nice and sys.platform != "win32" and hasattr(os, "setpriority"):
        try:
            os.setpriority(os.PRIO_PGRP, p.pid, nice)
        except OSError as e:
            log(f"priority not lowered for {label or cmd[0]}: {e}")

    out_buf: list[str] = []
    err_buf: list[str] = []
    out_t = threading.Thread(target=_drain, args=(p.stdout, out_buf, count), daemon=True)
    err_t = threading.Thread(target=_drain, args=(p.stderr, err_buf, count), daemon=True)
    out_t.start()
    err_t.start()

    deadline = None if timeout is None else time.monotonic() + timeout
    watching = watch
    last_watch = time.monotonic()

    def _watch() -> None:
        nonlocal watching
        if watching is None:
            return
        try:
            watching()
        except subprocess.TimeoutExpired:
            raise
        except Exception as e:  # noqa: BLE001 - a measurement never changes a result
            log(f"watch of {label or cmd[0]} disabled: {type(e).__name__}")
            watching = None

    try:
        while True:
            if deadline is None:
                slice_t = 0.1
            else:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                slice_t = min(0.1, remaining)
            cpu = _reap(run)
            if _abort.is_set():
                raise KeyboardInterrupt
            if cpu != -1.0:
                break
            cpu = None
            if watching is not None and time.monotonic() - last_watch >= 1.0:
                last_watch = time.monotonic()
                _watch()
            time.sleep(slice_t)
        _watch()
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        _kill_tree(p)
        unregister(run)
        leftovers = end_leftovers(p, run_id, label) if run_id else []
        out_t.join(timeout=5)
        err_t.join(timeout=5)
        stdout = "".join(out_buf)
        stderr = "".join(err_buf)
        if isinstance(exc, subprocess.TimeoutExpired):
            exc.stdout = stdout  # type: ignore[assignment]
            exc.stderr = stderr  # type: ignore[assignment]
            exc.leftovers = leftovers  # type: ignore[attr-defined]
            exc.peak_rss_mb = _peak_mb(run)  # type: ignore[attr-defined]
            exc.cpu_s = None  # type: ignore[attr-defined]
        raise

    leftovers = end_leftovers(p, run_id, label) if run_id else []
    out_t.join(timeout=5)
    err_t.join(timeout=5)
    if out_t.is_alive() or err_t.is_alive():
        _kill_tree(p)
        stdout = "".join(out_buf)
        stderr = "".join(err_buf)
        timed_out = subprocess.TimeoutExpired(cmd, timeout)
        timed_out.stdout = stdout  # type: ignore[assignment]
        timed_out.stderr = stderr  # type: ignore[assignment]
        timed_out.leftovers = leftovers  # type: ignore[attr-defined]
        timed_out.peak_rss_mb = _peak_mb(run)  # type: ignore[attr-defined]
        timed_out.cpu_s = None  # type: ignore[attr-defined]
        raise timed_out

    stdout = "".join(out_buf)
    stderr = "".join(err_buf)
    result = subprocess.CompletedProcess(cmd, p.returncode, stdout, stderr)
    result.leftovers = leftovers  # type: ignore[attr-defined]
    result.peak_rss_mb = _peak_mb(run)  # type: ignore[attr-defined]
    result.cpu_s = None if cpu is None else round(cpu, 1)  # type: ignore[attr-defined]
    if check and p.returncode:
        raise subprocess.CalledProcessError(p.returncode, cmd, stdout, stderr)
    return result


TEMP_VARS = ("TMPDIR", "TEMP", "TMP")
# Keep terminal-width-sensitive child output stable regardless of the operator's pane size
# (beads-orch-lu9q).
TERM_ENV = {"COLUMNS": "200", "LINES": "50"}
_live_runs: set[str] = set()
_live_lock = threading.Lock()


RUN_LABELS = ("gate", "agent", "files", "index")
RUN_DIR_RE = re.compile(r"(gate|agent|files|index)-([0-9]{1,10})-[0-9a-f]{16}")


def make_run_temp(root: Path, label: str) -> Path | None:
    """Create a fresh per-run directory `<root>/<label>-<pid>-<hex>` with a `tmp` child.

    The run's child gets `<dir>/tmp` as TMPDIR, TEMP and TMP (`temp_env`); orch's own files of
    the run go next to it. The directory counts as in use until `remove_run_temp`; the pid lets
    another orch process's sweep skip it (ADR-0042). None, logged, when it cannot be created:
    the run then inherits orch's temp dir.
    """
    if label not in RUN_LABELS:
        raise ValueError(f"unknown run temp label: {label!r}")
    try:
        root.mkdir(parents=True, exist_ok=True)
        d = root / f"{label}-{os.getpid()}-{uuid.uuid4().hex[:16]}"
        d.mkdir(mode=0o700)
        (d / "tmp").mkdir(mode=0o700)
    except OSError as e:
        log(f"per-run temp dir not created under {root}: {e}")
        return None
    with _live_lock:
        _live_runs.add(str(d))
    return d


def temp_env(d: Path | None) -> dict[str, str]:
    """TMPDIR, TEMP and TMP pointing at the run's `tmp` directory; {} for None."""
    return {} if d is None else dict.fromkeys(TEMP_VARS, str(d / "tmp"))


def remove_run_temp(d: Path | None) -> None:
    """Remove a per-run directory; a failed removal is logged, never raised."""
    if d is None:
        return
    try:
        remove_tree(d)
    finally:
        with _live_lock:
            _live_runs.discard(str(d))


@contextmanager
def run_temp(root: Path, label: str) -> Iterator[Path | None]:
    """`make_run_temp` for the block, removed in a finally (also after a timeout or interrupt)."""
    d = make_run_temp(root, label)
    try:
        yield d
    finally:
        remove_run_temp(d)


def _make_writable(path: Path) -> None:
    """Give the owner write access below `path` so a read-only tree can be removed."""
    for top, dirs, files in os.walk(path):
        for name in dirs + files:
            p = os.path.join(top, name)
            try:
                if not os.path.islink(p):
                    os.chmod(p, os.lstat(p).st_mode | stat.S_IWUSR | stat.S_IRUSR | stat.S_IXUSR)
            except OSError:
                pass


def remove_tree(path: Path) -> bool:
    """Remove `path` (directory, file or link, never followed); True when it is gone.

    A read-only tree (git objects, Windows) gets one retry after `_make_writable`. A failure is
    logged, never raised.
    """
    for retry in (False, True):
        try:
            if path.is_symlink() or not path.is_dir():
                path.unlink(missing_ok=True)
            else:
                shutil.rmtree(path)
            return True
        except FileNotFoundError:
            return True
        except OSError as e:
            if retry or path.is_symlink():
                # Never chmod or walk through a link: that would touch its target.
                log(f"temp dir not removed: {path}: {e}")
                return False
            try:
                os.chmod(path, stat.S_IRWXU)
            except OSError:
                pass
            _make_writable(path)
    return False


def pid_alive(pid: int) -> bool:
    """True while a process with this id exists; never signals it (POSIX and Windows).

    An id out of the platform's range (OverflowError, ValueError) counts as no process.
    """
    if pid <= 0:
        return False
    try:
        return _pid_alive(pid)
    except (OverflowError, ValueError):
        return False


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class Sweep(NamedTuple):
    """What `sweep_run_temps` did with the entries of the root."""

    removed: int  # stale run dirs removed
    failed: int  # stale run dirs whose removal failed (logged)
    busy: int  # run dirs of another live orch process, kept
    foreign: list[str]  # entries not named like a run dir, kept untouched


def sweep_run_temps(root: Path) -> Sweep:
    """Remove the stale run dirs of `root` (ADR-0042 Decision 4).

    Only entries named `<label>-<pid>-<hex>` (`RUN_DIR_RE`) are candidates. One is stale when
    no run of this process uses it and its pid is this process (an exec'd orch keeps its pid
    but has no runs) or no live process. Everything else is kept and reported. Only `root`
    itself is read, never the system temp dir; a missing root sweeps nothing.
    """
    try:
        entries = sorted(os.scandir(root), key=lambda e: e.name)
    except OSError:
        return Sweep(0, 0, 0, [])
    removed = failed = busy = 0
    foreign: list[str] = []
    me = os.getpid()
    for entry in entries:
        m = RUN_DIR_RE.fullmatch(entry.name)
        if m is None:
            foreign.append(entry.name)
            continue
        path = Path(entry.path)
        with _live_lock:
            if str(path) in _live_runs:
                continue
        pid = int(m.group(2))
        if pid != me and pid_alive(pid):
            busy += 1
            continue
        if remove_tree(path):
            removed += 1
        else:
            failed += 1
    return Sweep(removed, failed, busy, foreign)


def temp_usage(root: Path, limit: int = 200_000) -> tuple[int, int, bool]:
    """(entries of `root`, bytes below it, complete); stops counting after `limit` files."""
    try:
        entries = list(os.scandir(root))
    except OSError:
        return 0, 0, True
    size = seen = 0
    for top, dirs, files in os.walk(root):
        for name in dirs + files:
            seen += 1
            if seen > limit:
                return len(entries), size, False
            try:
                size += os.lstat(os.path.join(top, name)).st_size
            except OSError:
                pass
    return len(entries), size, True


def git(*args, cwd, check=True, timeout=None, binary=False, input=None):
    """Run git; `binary=True` keeps stdout and stderr as undecoded bytes, `input` is stdin bytes."""
    return sh(["git", *args], cwd=cwd, check=check, timeout=timeout, binary=binary, input=input)


def direct_url_editable(text):
    """True when a PEP 610 ``direct_url.json`` says ``dir_info.editable is True``; never raises."""
    try:
        data = json.loads(text)
        return isinstance(data, dict) and (
            isinstance(data.get("dir_info"), dict) and data["dir_info"].get("editable") is True
        )
    except Exception:  # noqa: BLE001 - contract: never raises, incl. RecursionError
        return False


def bug_batch_of(key: str) -> str | None:
    """The batch name of a `<db>:bug-batch/<name>` record key, else None (ADR-0097)."""
    parts = key.split(":", 1)[-1].split("/")
    if len(parts) == 2 and parts[0] == "bug-batch" and parts[1]:
        return parts[1]
    return None


def replan_of(key: str) -> str | None:
    """The replanned ticket id of a `<db>:replan/<ticket>` record key, else None (ADR-0105)."""
    parts = key.split(":", 1)[-1].split("/")
    if len(parts) == 2 and parts[0] == "replan" and parts[1]:
        return parts[1]
    return None


def change_name_of(key: str) -> str:
    """The change name of a record key or folder: its last path part; `bugs-<name>` for a batch,
    `replan-<ticket>` for a replan record."""
    batch = bug_batch_of(key)
    if batch:
        return f"bugs-{batch}"
    replanned = replan_of(key)
    if replanned:
        return f"replan-{replanned}"
    return key.split(":", 1)[-1].split("/")[-1]
