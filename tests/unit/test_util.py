"""Unit tests for util.resolve() and its integration with util.sh."""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from beads_orch.platform import util

# ---------------------------------------------------------------------------
# resolve() — bare name present on PATH
# ---------------------------------------------------------------------------


def test_resolve_bare_name_found_on_path():
    # Use an executable we know is present (python itself).
    python_path = shutil.which("python") or shutil.which("python3")
    if python_path is None:
        pytest.skip("no python/python3 found on PATH")
    resolved = util.resolve(["python", "--version"])
    assert resolved[0] == python_path
    assert resolved[1:] == ["--version"]


# ---------------------------------------------------------------------------
# resolve() — cmd[0] already contains a path separator
# ---------------------------------------------------------------------------


def test_resolve_path_separator_kept_unchanged():
    cmd = [os.path.join("some", "dir", "mytool"), "arg1"]
    assert util.resolve(cmd) is cmd or util.resolve(cmd) == cmd


def test_resolve_absolute_path_kept_unchanged():
    cmd = [os.path.abspath("mytool"), "arg"]
    result = util.resolve(cmd)
    assert result[0] == cmd[0]


# ---------------------------------------------------------------------------
# resolve() — missing program raises FileNotFoundError
# ---------------------------------------------------------------------------


def test_resolve_missing_raises_file_not_found():
    missing = "orch_no_such_program_xyz_abc_123"
    with pytest.raises(FileNotFoundError, match=missing):
        util.resolve([missing, "--help"])


# ---------------------------------------------------------------------------
# Windows only: .cmd shim resolved by bare name
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# sh() integration: resolve is called before subprocess.run
# ---------------------------------------------------------------------------


def test_sh_missing_program_raises_file_not_found(tmp_path):
    missing = "orch_no_such_program_xyz_abc_123"
    with pytest.raises(FileNotFoundError, match=missing):
        util.sh([missing], cwd=str(tmp_path))


# ---------------------------------------------------------------------------
# resolve() — altsep (forward slash) treated as a path separator (REQ-5)
# ---------------------------------------------------------------------------


def test_resolve_forward_slash_kept_unchanged():
    """A forward-slash in cmd[0] is always treated as a separator (REQ-5, os.altsep branch)."""
    cmd = ["some/dir/mytool", "arg"]
    result = util.resolve(cmd)
    assert result[0] == cmd[0]


# ---------------------------------------------------------------------------
# Static security check: shell=True must not appear in production code (REQ-5)
# ---------------------------------------------------------------------------


def test_no_shell_true_in_production_source():
    """Every subprocess call in beads_orch must use an argument list, never shell=True (REQ-5)."""
    src = pathlib.Path(__file__).parents[2] / "src" / "beads_orch"
    violations = []
    for py in sorted(src.rglob("*.py")):
        for lineno, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.lstrip()
            if "shell=True" in line and not stripped.startswith("#"):
                violations.append(f"{py.relative_to(src.parent.parent)}:{lineno}: {line.rstrip()}")
    assert not violations, "shell=True found in production code:\n" + "\n".join(violations)


def test_sh_starts_children_in_their_own_process_group(monkeypatch, tmp_path):
    """bd and git calls must not share orch's console group, or Ctrl+C kills them mid-call."""
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    util.sh(["git", "status"], cwd=tmp_path)
    if sys.platform == "win32":
        assert seen.get("creationflags", 0) & subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        assert seen.get("start_new_session") is True


def _venv_sub() -> str:
    return "Scripts" if sys.platform == "win32" else "bin"


def test_scrub_env_removes_vars_and_orch_paths(tmp_path):
    import sysconfig

    sep = os.pathsep
    venv = str(tmp_path / ".venv")
    scripts = sysconfig.get_path("scripts")
    env = {
        "VIRTUAL_ENV": venv,
        "PATH": sep.join([os.path.join(venv, _venv_sub()), scripts, "/usr/bin", "/opt/x"]),
        "ORCH_CONFIG": "c",
        "PYTHONPATH": "p",
        "PYTHONHOME": "h",
        "FOO": "1",
    }
    before = dict(env)
    out = util.scrub_env(env, pathlib.Path("/d/bin"))
    for name in util.SCRUBBED_VARS:
        assert name not in out
    assert out["PATH"] == sep.join([str(pathlib.Path("/d/bin")), "/usr/bin", "/opt/x"])
    assert out["FOO"] == "1"
    assert env == before


def test_scrub_env_without_venv_keeps_other_entries_in_order():
    sep = os.pathsep
    env = {"PATH": sep.join(["/a", "/b", "/c"])}
    out = util.scrub_env(env, pathlib.Path("/d/bin"))
    assert out["PATH"] == sep.join([str(pathlib.Path("/d/bin")), "/a", "/b", "/c"])


def test_scrub_env_drops_symlink_to_scripts_dir(tmp_path):
    import sysconfig

    link = tmp_path / "link"
    try:
        link.symlink_to(sysconfig.get_path("scripts"), target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    env = {"PATH": os.pathsep.join(["/a", str(link), "/b"])}
    out = util.scrub_env(env, tmp_path / "bin")
    assert out["PATH"] == os.pathsep.join([str(tmp_path / "bin"), "/a", "/b"])


def test_scrub_env_empty_entries_and_missing_path(tmp_path):
    sep = os.pathsep
    out = util.scrub_env({"PATH": sep.join(["/a", "", "/b"])}, tmp_path)
    assert out["PATH"] == sep.join([str(tmp_path), "/a", "", "/b"])
    assert util.scrub_env({}, tmp_path)["PATH"] == str(tmp_path)


# ------------------------------------------------------------------ leftover scan (REQ-22)


def _proc_entry(root, pid, environ=None, cmdline=b""):
    d = root / str(pid)
    d.mkdir()
    if environ is not None:
        (d / "environ").write_bytes(environ)
    (d / "cmdline").write_bytes(cmdline)
    return d


def test_find_marked_returns_only_the_exact_own_match(tmp_path):
    uid = os.getuid() if hasattr(os, "getuid") else 0
    run = "11111111-aaaa"
    mark = f"ORCH_RUN_ID={run}".encode()
    _proc_entry(tmp_path, 100, mark + b"\0X=1\0")  # the exact match
    _proc_entry(tmp_path, 101)  # vanished: no environ
    denied = _proc_entry(tmp_path, 102, mark + b"\0")
    _proc_entry(tmp_path, 103, mark + b"x\0")  # longer id
    _proc_entry(tmp_path, 104, b"X=ORCH_RUN_ID=" + run.encode() + b"\0")  # not at entry start
    _proc_entry(tmp_path, 105, mark + b"\0")  # foreign owner (uid passed below)
    _proc_entry(tmp_path, 106, mark + b"\0")  # orch itself
    (tmp_path / "self").mkdir()  # non-numeric name
    (tmp_path / "stray").write_text("x")
    denied_env = denied / "environ"
    denied_env.chmod(0)
    try:
        if os.access(denied_env, os.R_OK):
            denied_env.chmod(0o644)  # running as root: access cannot be denied
        real_stat = pathlib.Path.stat

        def fake_stat(self, *a, **kw):
            st = real_stat(self, *a, **kw)
            if self.name == "105":
                return os.stat_result((st.st_mode, st.st_ino, st.st_dev, 1, uid + 1, 0, 0, 0, 0, 0))
            return st

        mp = pytest.MonkeyPatch()
        mp.setattr(pathlib.Path, "stat", fake_stat)
        try:
            found = util.find_marked(run, tmp_path, uid=uid, self_pid=106)
        finally:
            mp.undo()
    finally:
        denied_env.chmod(0o644)
    # 102 is readable (and matches) only when the chmod could not deny access
    assert sorted(found) in ([100], [100, 102])
    if os.geteuid() != 0:
        assert found == [100]


def test_find_marked_missing_root_and_unreadable_stat(tmp_path):
    assert util.find_marked("x", tmp_path / "nope") == []
    (tmp_path / "7").symlink_to(tmp_path / "gone")  # stat on a dangling link fails
    assert util.find_marked("x", tmp_path) == []


def test_cmdline_of_cleans_and_truncates(tmp_path):
    _proc_entry(tmp_path, 5, b"", b"sleep\x00600\x00bad\x07\x1bchar\x00")
    assert util.cmdline_of(5, tmp_path) == "sleep 600 bad??char"
    _proc_entry(tmp_path, 6, b"", b"a" * 500)
    assert util.cmdline_of(6, tmp_path) == "a" * 200
    assert util.cmdline_of(7, tmp_path) == ""


def test_git_passes_timeout_through(monkeypatch, tmp_path):
    seen = {}

    def fake_sh(cmd, cwd, check=True, timeout=None, **kw):
        seen.update(cmd=cmd, cwd=cwd, check=check, timeout=timeout)

    monkeypatch.setattr(util, "sh", fake_sh)
    util.git("status", cwd=tmp_path, check=False, timeout=7)
    assert seen == {"cmd": ["git", "status"], "cwd": tmp_path, "check": False, "timeout": 7}
    util.git("status", cwd=tmp_path)
    assert seen["timeout"] is None and seen["check"] is True


# ---------------------------------------------------------------------------
# direct_url_editable() — PEP 610 parsing, never raises
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '{"dir_info": {"editable": true}}',
    ],
)
def test_direct_url_editable_true(text):
    assert util.direct_url_editable(text) is True


@pytest.mark.parametrize(
    "text",
    [
        '{"dir_info": {"editable": false}}',
        '{"dir_info": {}}',
        "[" * 65536,
        "null",
        "[]",
        '{"dir_info": 1}',
        '{"dir_info": {"editable": "true"}}',
        "",
        "\x00",
    ],
)
def test_req120_d_direct_url_editable_false_and_never_raises(text):
    assert util.direct_url_editable(text) is False


def test_sh_unset_removes_keys_after_extra_env(monkeypatch, tmp_path):
    seen = {}

    class FakePopen:
        returncode = 0
        stdout = stderr = None
        pid = 4194300  # no such child: the reaper treats it as already gone

        def __init__(self, cmd, **kw):
            seen.update(kw)

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr(util, "_drain", lambda stream, buf: None)
    monkeypatch.setattr(util, "end_leftovers", lambda *a: [])
    monkeypatch.setenv("KEEP_ME", "1")
    monkeypatch.setenv("DROP_ME", "1")
    util.sh(
        ["git", "status"],
        cwd=tmp_path,
        group=True,
        extra_env={"DROP_TOO": "1"},
        unset=("DROP_ME", "DROP_TOO", "ABSENT"),
    )
    env = seen["env"]
    assert env["KEEP_ME"] == "1"
    assert not {"DROP_ME", "DROP_TOO", "ABSENT"} & set(env)


# ---------------------------------------------------------------------------
# program_path()
# ---------------------------------------------------------------------------


def test_program_path_bare_name_on_path(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/opt/bin/" + name)
    assert util.program_path("tool") == "/opt/bin/tool"


def test_program_path_bare_name_missing(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert util.program_path("tool") is None


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_program_path_explicit_path_requires_executable_file(tmp_path):
    f = tmp_path / "prog"
    f.write_text("#!/bin/sh\n")
    f.chmod(0o644)
    assert util.program_path(str(f)) is None
    f.chmod(0o755)
    assert util.program_path(str(f)) == str(f)
    assert util.program_path(str(tmp_path / "absent")) is None


def test_doctor_resolve_program_returns_program_path(monkeypatch):
    from beads_orch.app import doctor

    monkeypatch.setattr(shutil, "which", lambda name: "/opt/bin/" + name)
    assert doctor.resolve_program("tool") == util.program_path("tool") == "/opt/bin/tool"
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert doctor.resolve_program("tool") is None


# ---------------------------------------------------------------------------
# sh(nice=) — priority of the child's process group (ADR-0045 D7)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")
@pytest.mark.parametrize(
    ("kw", "calls"),
    [
        ({"group": True, "nice": 10}, 1),
        ({"group": True, "nice": None}, 0),
        ({"group": False, "nice": 10}, 0),
    ],
)
def test_req261_priority_cannot_be_set(monkeypatch, capsys, tmp_path, kw, calls):
    seen = []

    def deny(*args):
        seen.append(args)
        raise OSError("denied")

    class FakePopen:
        returncode = 0
        pid = 4242
        stdout = stderr = None

        def __init__(self, cmd, **kw):
            pass

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(os, "setpriority", deny)
    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    monkeypatch.setattr(util, "_drain", lambda stream, buf: None)
    monkeypatch.setattr(util, "end_leftovers", lambda *a: [])
    r = util.sh(["git", "status"], cwd=tmp_path, label="t-1", **kw)
    assert r.returncode == 0 and len(seen) == calls
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "priority not lowered" in ln]
    assert len(lines) == calls
    if calls:
        assert seen[0][1:] == (4242, 10)
        assert "priority not lowered for t-1: denied" in lines[0]


class _NicePopen:
    """Popen stand-in: records the pid and whether the child already ended."""

    pid = 4242
    returncode = 0
    stdout = stderr = None
    ended = False

    def __init__(self, cmd, **kw):
        pass

    def wait(self, timeout=None):
        type(self).ended = True
        return 0


def _nice_calls(monkeypatch, **kw):
    """Run `util.sh` with a recording `os.setpriority`; return (calls, ended_at_call)."""
    calls, ended = [], []
    _NicePopen.ended = False
    monkeypatch.setattr(
        os,
        "setpriority",
        lambda *a: (calls.append(a), ended.append(_NicePopen.ended)),
        raising=False,
    )
    monkeypatch.setattr(subprocess, "Popen", _NicePopen)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    monkeypatch.setattr(util, "_drain", lambda stream, buf: None)
    monkeypatch.setattr(util, "end_leftovers", lambda *a: [])
    util.sh(["git", "status"], cwd=pathlib.Path("."), label="t-1", **kw)
    return calls, ended


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")
def test_req261_setpriority_targets_the_new_group(monkeypatch):
    calls, ended = _nice_calls(monkeypatch, group=True, nice=10)
    assert calls == [(os.PRIO_PGRP, _NicePopen.pid, 10)]
    assert ended == [False]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")
@pytest.mark.parametrize(
    "kw",
    [
        {"group": True, "nice": 0},
        {"group": True},
    ],
)
def test_req261_setpriority_is_not_called_without_a_lowering_group(monkeypatch, kw):
    assert _nice_calls(monkeypatch, **kw)[0] == []


def test_req261_setpriority_never_called_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(util, "own_group", lambda: {})
    monkeypatch.setattr(util, "resolve", lambda cmd: cmd)
    assert _nice_calls(monkeypatch, group=True, nice=10)[0] == []


def test_req260_agent_env_has_no_worker_count(monkeypatch, tmp_path):
    """`run_agent` under a gate_workers=2, nice=10 profile: nice yes, ORCH_GATE_WORKERS never."""
    from types import SimpleNamespace

    from beads_orch.app import agents
    from beads_orch.platform import config, schedule

    class Strat:
        name = "spy"
        sessions = False

        def env(self):
            return {}

        def command(self, cmd, prompt, session, resume):
            return list(cmd)

    cfg = SimpleNamespace(
        logs=tmp_path / "logs",
        general={},
        data=tmp_path,
        path=tmp_path / "orch.toml",
        tools={"t": {"cmd": ["agent"]}},
        tmp_root=tmp_path / "tmp",
        orch_cmd="orch",
    )
    monkeypatch.setattr("beads_orch.app.agents.C", cfg)
    monkeypatch.setattr("beads_orch.adapters.agents.C", cfg)
    monkeypatch.setattr(config, "C", cfg)
    monkeypatch.setitem(agents.hooks.STRATEGIES, "spy", Strat())
    monkeypatch.setattr(agents, "tool_strategy", lambda tool: "spy")
    monkeypatch.setattr(agents, "issue", lambda db, tid: {})
    monkeypatch.setattr(agents, "guarded_state", lambda *a: ("s", "s", frozenset(), ""))
    monkeypatch.setattr(agents, "restore_ticket", lambda *a: None)
    monkeypatch.setattr("beads_orch.adapters.agents._starting", lambda *a: "starting")
    monkeypatch.setattr("beads_orch.app.agents._starting", lambda *a: "starting")
    monkeypatch.setattr("beads_orch.adapters.agents.install_fingerprint", lambda: "fp")
    monkeypatch.setattr("beads_orch.app.agents.install_fingerprint", lambda: "fp")
    monkeypatch.setattr(agents, "bd_env", lambda db: {})
    monkeypatch.setattr(agents, "_classify_run", lambda *a: ("done", None, None))
    monkeypatch.setattr("beads_orch.adapters.agents._journal_run", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.agents._journal_run", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.agents.log", lambda m: None)
    monkeypatch.setattr("beads_orch.adapters.agents.log", lambda m: None)
    monkeypatch.setattr(schedule, "current", lambda: schedule.Active(gate_workers=2, nice=10))
    seen = []
    done = subprocess.CompletedProcess(["a"], 0, "", "")
    done.leftovers = []
    monkeypatch.setattr(agents, "sh", lambda cmd, **kw: (seen.append(kw), done)[1])
    agents.run_agent("db", "t", "go", tmp_path, "db-1")
    assert seen and all(kw["nice"] == 10 for kw in seen)
    assert all("ORCH_GATE_WORKERS" not in kw["extra_env"] for kw in seen)


def test_req267_current_rss_by_registering_thread(monkeypatch, tmp_path):
    import threading
    from types import SimpleNamespace

    # Keep register's sampler idle: this test drives samples directly, without processes.
    monkeypatch.setattr(util, "_sampler", SimpleNamespace(is_alive=lambda: True))
    latest = {101: 4 * 1048576, 102: 2 * 1048576}
    monkeypatch.setattr(util, "group_rss", lambda pid, root: latest[pid])
    registered = []

    def register():
        for pid in latest:
            registered.append(util.register(SimpleNamespace(pid=pid), tmp_path))

    t = threading.Thread(target=register)
    t.start()
    t.join(timeout=5)
    assert not t.is_alive()
    try:
        assert len(registered) == 2
        assert util.current_rss_mb(t.ident) == 6
        assert util.current_rss_mb(threading.get_ident()) is None
        latest[101] = 1048576
        registered[0].sample()
        assert util.current_rss_mb(t.ident) == 3  # latest, not peak
        latest[101] = None
        registered[0].sample()
        assert util.current_rss_mb(t.ident) is None
    finally:
        for run in registered:
            util.unregister(run)
    assert util.current_rss_mb(t.ident) is None


# --- watch (ADR-0108) ---


def _clock(monkeypatch):
    """A fake clock that `time.sleep` advances, so no test waits on the wall clock."""
    now = [1000.0]
    monkeypatch.setattr(util.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(util.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    return now


def _fake_run(monkeypatch, ticks):
    """A leader that runs for `ticks` polls, then ends with 0; returns the kill calls."""
    left = [ticks]

    class FakePopen:
        returncode = None
        stdout = stderr = None
        pid = 4194300  # no such child

        def __init__(self, cmd, **kw):
            pass

    def reap(_run):
        left[0] -= 1
        if left[0] <= 0:
            util.unregister(_run)  # as the real _reap does: no registry leak into other tests
            return 0.0
        return -1.0

    def drain(stream, buf, count=None):
        buf.append("out")

    killed: list[object] = []
    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr(util, "_reap", reap)
    monkeypatch.setattr(util, "_drain", drain)
    monkeypatch.setattr(util, "_kill_tree", lambda p: killed.append(p))
    monkeypatch.setattr(util, "end_leftovers", lambda *a: [])
    return killed


def _sh(watch, **kw):
    return util.sh(["/bin/x"], None, check=False, group=True, watch=watch, **kw)


def test_watch_is_called_about_once_per_second(monkeypatch):
    now = _clock(monkeypatch)
    _fake_run(monkeypatch, 55)  # about 5.4 s of 0.1 s polls
    calls: list[float] = []
    _sh(lambda: calls.append(now[0]))
    assert 5 <= len(calls) <= 7
    assert all(b - a >= 0.99 for a, b in zip(calls[:-1], calls[1:-1], strict=False))


def test_watch_raising_gatehung_kills_the_group_and_keeps_output(monkeypatch):
    _clock(monkeypatch)
    killed = _fake_run(monkeypatch, 1000)

    def watch():
        raise util.GateHung(["/bin/x"], None, 600, 30)

    with pytest.raises(util.GateHung) as info:
        _sh(watch)
    assert killed and (info.value.idle_s, info.value.after_s) == (600, 30)
    assert info.value.stdout == "out"


def test_watch_raising_another_error_does_not_change_the_result(monkeypatch):
    now = _clock(monkeypatch)
    _fake_run(monkeypatch, 40)
    calls: list[float] = []

    def watch():
        calls.append(now[0])
        raise ValueError("boom")

    r = _sh(watch)
    assert (
        r.returncode is None and r.stdout == "out" and len(calls) == 1
    )  # disabled after the first failure


def test_group_scan_sums_cpu_of_the_group(tmp_path, monkeypatch):
    monkeypatch.setattr(util.os, "sysconf", lambda name: 100 if name == "SC_CLK_TCK" else 4096)

    def proc(pid, pgid, ticks):
        d = tmp_path / str(pid)
        d.mkdir()
        # state, ppid, pgrp, session, tty, tpgid, flags, minflt, cminflt, majflt, cmajflt, ut, st, ...
        fields = f"S 1 {pgid} 1 0 0 0 0 0 0 0 {ticks[0]} {ticks[1]} {ticks[2]} {ticks[3]} 20"
        (d / "stat").write_text(f"{pid} (a b) {fields}\n")
        (d / "statm").write_text("10 5 0 0 0 0 0\n")

    proc(10, 10, (100, 50, 25, 25))
    proc(11, 10, (10, 0, 0, 0))
    proc(12, 99, (999, 0, 0, 0))
    (tmp_path / "self").mkdir()
    assert util.group_scan(10, tmp_path) == (2 * 5 * 4096, {10: 2.0, 11: 0.1})
    assert util.group_rss(10, tmp_path) == 2 * 5 * 4096
    assert util.group_scan(10, tmp_path / "missing") is None


def test_group_scan_skips_a_process_that_leaves_the_group_between_reads(tmp_path, monkeypatch):
    monkeypatch.setattr(util.os, "sysconf", lambda name: 100 if name == "SC_CLK_TCK" else 4096)
    d = tmp_path / "20"
    d.mkdir()
    stat = d / "stat"
    stat.write_text("20 (a) S 1 10 1 0 0 0 0 0 0 0 1 1 0 0 20\n")
    (d / "statm").write_text("10 5 0 0 0 0 0\n")
    real = pathlib.Path.read_text

    def read_text(self, *a, **kw):
        out = real(self, *a, **kw)
        if self.name == "statm":  # the child calls setsid() right after statm is read
            stat.write_text("20 (a) S 1 20 20 0 0 0 0 0 0 0 1 1 0 0 20\n")
        return out

    monkeypatch.setattr(pathlib.Path, "read_text", read_text)
    assert util.group_scan(10, tmp_path) == (0, {})


def _reused_pgid_root(tmp_path, pgid):
    """A fake /proc where an unrelated 100-page process leads group `pgid`."""
    d = tmp_path / str(pgid)
    d.mkdir()
    (d / "stat").write_text(f"{pgid} (new) S 1 {pgid} 1 0 0 0 0 0 0 0 1 1 0 0 20\n")
    (d / "statm").write_text("100 100 0 0 0 0 0\n")
    return tmp_path


def test_sample_ignores_a_run_that_was_reaped_and_whose_pgid_was_reused(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(util, "_sampler", SimpleNamespace(is_alive=lambda: True))
    monkeypatch.setattr(util.os, "sysconf", lambda name: 100 if name == "SC_CLK_TCK" else 4096)
    run = util.register(SimpleNamespace(pid=4242), tmp_path)  # empty root: nothing in group
    assert (run.latest, run.peak) == (0, 0)
    util.unregister(run)  # as _reap does after wait4: the pgid is free
    _reused_pgid_root(tmp_path, 4242)
    run.sample()
    assert (run.latest, run.peak) == (0, 0)


def test_sampler_loop_skips_a_run_unregistered_after_the_list_copy(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(util, "_sampler", SimpleNamespace(is_alive=lambda: True))
    monkeypatch.setattr(util.os, "sysconf", lambda name: 100 if name == "SC_CLK_TCK" else 4096)
    run = util.register(SimpleNamespace(pid=4243), tmp_path)
    _reused_pgid_root(tmp_path, 4243)

    calls = []
    real_sample = util._Run.sample

    def sample(self):
        util.unregister(self)  # the reap lands between the list copy and the sample
        real_sample(self)
        calls.append(self)
        raise SystemExit

    monkeypatch.setattr(util._Run, "sample", sample)
    monkeypatch.setattr(util.time, "sleep", lambda _s: None)
    with pytest.raises(SystemExit):
        util._sample_loop()
    assert calls == [run]
    assert (run.latest, run.peak) == (0, 0)


def test_sh_input_reaches_stdin_only_in_binary_mode(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(util.subprocess, "run", fake_run)
    util.git("cat-file", "--batch", cwd=tmp_path, binary=True, input=b"abc\n")
    assert seen["input"] == b"abc\n"
    with pytest.raises(ValueError, match="input= needs binary=True"):
        util.git("cat-file", "--batch", cwd=tmp_path, input=b"abc\n")


@pytest.mark.req("REQ-539")
def test_req539_drain_counts_output_before_eof():
    import io
    import threading
    import time

    r, w = os.pipe()
    stream = io.TextIOWrapper(os.fdopen(r, "rb"), encoding="utf-8", errors="replace")
    count = util.OutputCount()
    buf: list[str] = []
    t = threading.Thread(target=util._drain, args=(stream, buf, count), daemon=True)
    t.start()
    try:
        os.write(w, b"hi\n")  # the writer stays open and silent
        deadline = time.monotonic() + 10
        while count.n == 0 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert count.n == 3 and t.is_alive()
        assert "".join(buf) == "hi\n"
    finally:
        os.close(w)
        t.join(5)
        stream.close()
