"""REQ-22: ending the processes an agent run leaves behind (util.end_leftovers, run_agent)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app.agents import run_agent
from beads_orch.platform import util
from beads_orch.platform.config import C
from beads_orch.platform.util import cmdline_of, end_leftovers, find_marked

pytestmark = pytest.mark.component("git")

WINDOWS = sys.platform == "win32"
LINUX = sys.platform.startswith("linux")
SLEEP = [sys.executable, "-c", "import time; time.sleep(600)"]
NO_PROC = SimpleNamespace(pid=2**22 + 123)  # a Popen stand-in whose group does not exist


# ------------------------------------------------------------------ helpers


def _alive(pid: int) -> bool:
    if WINDOWS:
        r = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return f'"{pid}"' in (r.stdout or "")
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
            return f.read().rsplit(") ", 1)[1][0] != "Z"  # a zombie is dead
    except FileNotFoundError:
        return False
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _wait_gone(pid: int, timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


def _ticket(ws, hook: Path) -> str:
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Leftovers",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
        "-d",
        f"FAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]


def _run_hooked(ws, tmp_path, body: str, monkeypatch) -> tuple[str, str]:
    """Run one agent whose hook starts a process and records its PID; return (pid, orch output)."""
    pidfile = tmp_path / "pid.txt"
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import subprocess, sys\n"
        + body.format(pidfile=str(pidfile))
        + f"open({str(pidfile)!r}, 'w').write(str(proc.pid))\n",
        encoding="utf-8",
    )
    _ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    return pidfile.read_text(), out


# ------------------------------------------------------------------ (a)-(c) end to end


@pytest.mark.skipif(not LINUX, reason="detached processes are found through /proc")
def test_req22_a_detached_process_ended(workspace, tmp_path, monkeypatch):
    ws = workspace()
    body = (
        "proc = subprocess.Popen(['setsid', 'sleep', '600'], stdin=subprocess.DEVNULL,\n"
        "    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
    )
    pid, out = _run_hooked(ws, tmp_path, body, monkeypatch)
    try:
        assert _wait_gone(int(pid)), "the detached sleep survived the run"
        assert f"ended leftover process {pid}: sleep 600" in out
    finally:
        if _alive(int(pid)):
            os.kill(int(pid), 9)


def test_req22_b_same_group_process_ended(workspace, tmp_path, monkeypatch):
    ws = workspace()
    body = f"proc = subprocess.Popen({SLEEP!r}, stdin=subprocess.DEVNULL)\n"
    pid, _ = _run_hooked(ws, tmp_path, body, monkeypatch)
    try:
        assert _wait_gone(int(pid)), "the sleep in the agent's group survived the run"
    finally:
        if _alive(int(pid)):
            os.kill(int(pid), 9)


def test_req22_c_unrelated_processes_survive(workspace, tmp_path, monkeypatch):
    ws = workspace()
    plain_env = {k: v for k, v in os.environ.items() if k != "ORCH_RUN_ID"}
    other_env = plain_env | {"ORCH_RUN_ID": str(uuid.uuid4())}
    plain = subprocess.Popen(SLEEP, env=plain_env)
    lookalike = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(600)", "-m", "beads_orch", "run"],
        env=other_env,
    )
    try:
        body = f"proc = subprocess.Popen({SLEEP!r}, stdin=subprocess.DEVNULL)\n"
        pid, _ = _run_hooked(ws, tmp_path, body, monkeypatch)
        assert _wait_gone(int(pid))
        assert plain.poll() is None, "a process started outside the run was killed"
        assert lookalike.poll() is None, "a process with another run id was killed"
    finally:
        for p in (plain, lookalike):
            p.kill()
            p.wait()


# ------------------------------------------------------------------ fake /proc root


def _entry(root: Path, pid: int, environ: bytes | None, cmdline: bytes = b"x\0") -> Path:
    d = root / str(pid)
    d.mkdir(parents=True)
    if environ is not None:
        (d / "environ").write_bytes(environ)
    (d / "cmdline").write_bytes(cmdline)
    return d


def _env(run_id: str, *extra: str) -> bytes:
    return b"\0".join(s.encode() for s in ("PATH=/bin", f"ORCH_RUN_ID={run_id}", *extra)) + b"\0"


def _patch_stat_uid(monkeypatch, foreign: set[str], uid: int = 4242424) -> None:
    real = Path.stat

    def stat(self, *a, **k):
        st = real(self, *a, **k)
        if self.name in foreign:
            fields = list(st)
            fields[4] = uid
            return os.stat_result(fields)
        return st

    monkeypatch.setattr(Path, "stat", stat)


@pytest.mark.skipif(WINDOWS, reason="uses os.getuid")
def test_req22_d_scanner_matches_only_exact_own_marker(tmp_path, monkeypatch):
    root = tmp_path / "proc"
    rid = str(uuid.uuid4())
    _entry(root, 100, _env(rid))  # the one real match
    _entry(root, 101, None)  # vanished: no environ file
    _entry(root, 102, _env(rid))  # environ denies access
    _entry(root, 103, _env(rid + "x"))  # longer id
    _entry(root, 104, _env(rid[:-1]))  # shorter id
    _entry(root, 105, _env(rid))  # foreign uid
    _entry(root, os.getpid(), _env(rid))  # orch itself
    _entry(root, 106, b"X_ORCH_RUN_ID=" + rid.encode() + b"\0")  # substring of another name
    _entry(root, 107, b"A=ORCH_RUN_ID=" + rid.encode() + b"\0")  # marker inside a value
    _entry(root, 108, b"", cmdline=f"python -m beads_orch run ORCH_RUN_ID={rid}\0".encode())
    (root / "self").mkdir()  # non-numeric entries are ignored
    (root / "notes").write_text("x")
    _patch_stat_uid(monkeypatch, {"105"})
    real = Path.read_bytes

    def read_bytes(self):
        if self.parent.name == "102" and self.name == "environ":
            raise PermissionError(13, "denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert find_marked(rid, root) == [100]


def test_req22_d_missing_proc_root_yields_nothing(tmp_path):
    assert find_marked("x", tmp_path / "nope") == []


@pytest.mark.skipif(WINDOWS, reason="uses os.getuid")
def test_req22_d_scanner_default_uid_is_own(tmp_path):
    root = tmp_path / "proc"
    _entry(root, 100, _env("r1"))
    assert find_marked("r1", root) == [100]
    assert find_marked("r1", root, uid=os.getuid() + 1) == []


# ------------------------------------------------------------------ end_leftovers over a fake root


class _Kills:
    """Stub for os.kill: records signals; SIGTERM optionally ends or alters the entry."""

    def __init__(self, root: Path, on_term=None):
        self.root, self.calls, self.on_term = root, [], on_term
        self.real = os.kill

    def __call__(self, pid, sig):
        if pid not in {int(p.name) for p in self.root.iterdir() if p.name.isdigit()}:
            return self.real(pid, sig)  # the group probe etc. stays real
        self.calls.append((pid, sig))
        if sig == 15 and self.on_term:
            self.on_term(self.root / str(pid))


@pytest.fixture
def fast_clock(monkeypatch):
    """Make the 5 s grace period instant."""
    ticks = iter(range(0, 10**6))
    monkeypatch.setattr(
        util,
        "time",
        SimpleNamespace(
            monotonic=lambda: next(ticks), sleep=lambda s: None, strftime=time.strftime
        ),
    )


def _die(entry: Path) -> None:
    (entry / "environ").unlink()


@pytest.mark.skipif(not LINUX, reason="the /proc scan is Linux only")
def test_req22_never_signals_itself_or_others(tmp_path, monkeypatch, fast_clock):
    root = tmp_path / "proc"
    _entry(root, 100, _env("r1"))
    _entry(root, os.getpid(), _env("r1"))
    _entry(root, 101, _env("other"))
    kills = _Kills(root, _die)
    monkeypatch.setattr(os, "kill", kills)
    ended = end_leftovers(NO_PROC, "r1", "t-1", proc_root=root)
    assert [pid for pid, _ in ended] == [100]
    assert kills.calls == [(100, 15)]


@pytest.mark.skipif(not LINUX, reason="the /proc scan is Linux only")
def test_req22_sigkill_after_sigterm_when_marker_stays(tmp_path, monkeypatch, fast_clock):
    root = tmp_path / "proc"
    _entry(root, 100, _env("r1"))
    kills = _Kills(root)
    monkeypatch.setattr(os, "kill", kills)
    end_leftovers(NO_PROC, "r1", "t-1", proc_root=root)
    assert kills.calls == [(100, 15), (100, 9)]


@pytest.mark.skipif(not LINUX, reason="the /proc scan is Linux only")
def test_req22_marker_rechecked_before_sigkill(tmp_path, monkeypatch, fast_clock):
    root = tmp_path / "proc"
    _entry(root, 100, _env("r1"))

    def reused(entry: Path) -> None:  # the PID now belongs to a process of another run
        (entry / "environ").write_bytes(_env("someone-else"))

    kills = _Kills(root, reused)
    monkeypatch.setattr(os, "kill", kills)
    end_leftovers(NO_PROC, "r1", "t-1", proc_root=root)
    assert kills.calls == [(100, 15)]


@pytest.mark.skipif(not LINUX, reason="the /proc scan is Linux only")
def test_req22_log_names_ticket_pid_and_sanitised_cmdline(tmp_path, monkeypatch, capsys):
    root = tmp_path / "proc"
    _entry(root, 100, _env("r1", "TOKEN=s3cret"), cmdline=b"sleep\0\x1b[31m600\0")
    monkeypatch.setattr(os, "kill", _Kills(root, _die))
    ended = end_leftovers(NO_PROC, "r1", "t-9", proc_root=root)
    out = capsys.readouterr().out
    assert ended == [(100, "sleep ?[31m600")]
    assert "t-9: ended leftover process 100: sleep ?[31m600" in out
    assert "\x1b" not in out and "\0" not in out
    assert "s3cret" not in out and "TOKEN" not in out and "ORCH_RUN_ID" not in out
    assert "s3cret" not in repr(ended)


def test_req22_cmdline_cut_at_200_characters(tmp_path):
    root = tmp_path / "proc"
    _entry(root, 100, None, cmdline=b"a\0" * 300)
    text = cmdline_of(100, root)
    assert len(text) <= 200 and text.startswith("a a")
    assert cmdline_of(999, root) == ""


@pytest.mark.skipif(not LINUX, reason="the /proc scan is Linux only")
def test_req22_summary_lists_20_and_counts_the_rest(workspace, tmp_path, monkeypatch, fast_clock):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    root = tmp_path / "proc"
    root.mkdir()
    seen = {}

    def fake_sh(cmd, **kw):
        rid = kw["run_id"]
        seen["env_id"] = kw["extra_env"]["ORCH_RUN_ID"]
        seen["id"] = rid
        for n in range(25):
            _entry(root, 1000 + n, _env(rid), cmdline=f"worker-{n}\0".encode())
        monkeypatch.setattr(os, "kill", _Kills(root, _die))
        ended = end_leftovers(NO_PROC, rid, kw["label"], proc_root=root)
        return SimpleNamespace(returncode=0, stdout="", stderr="", leftovers=ended)

    monkeypatch.setattr("beads_orch.app.agents.sh", fake_sh)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    ok, res, meta = run_agent("csaf-toolkit", "fake", "prompt", cwd, "t-1")
    assert seen["id"] == seen["env_id"]
    assert str(uuid.UUID(seen["id"])) == seen["id"]
    text = meta["leftovers"]
    assert text.startswith("Ended 25 leftover process(es)")
    assert text.count("worker-") == 20
    assert text.endswith("; and 5 more")
    # /proc order is not pid order, so only the count of listed entries is fixed
    listed = {int(n) for n in re.findall(r"worker-(\d+)", text)}
    assert len(listed) == 20 and listed <= set(range(25))


def test_req22_each_run_gets_a_fresh_run_id(workspace, tmp_path, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    ids = []

    def fake_sh(cmd, **kw):
        ids.append(kw["run_id"])
        (kw["cwd"] / ".orch-result.json").write_text('{"status": "done"}')  # no free rerun
        return SimpleNamespace(returncode=0, stdout="", stderr="", leftovers=[])

    monkeypatch.setattr("beads_orch.app.agents.sh", fake_sh)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    for _ in range(2):
        _, _, meta = run_agent("csaf-toolkit", "fake", "prompt", cwd, "t-1")
        assert "leftovers" not in meta
    assert len(set(ids)) == 2
    assert all(str(uuid.UUID(i)) == i for i in ids)
