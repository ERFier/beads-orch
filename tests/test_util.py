"""Unit tests for util.resolve() and its integration with util.sh."""

from __future__ import annotations

import os
import pathlib
import shutil
import stat
import subprocess
import sys

import pytest

from beads_orch import util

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


@pytest.mark.skipif(sys.platform != "win32", reason="PATHEXT/.cmd shims are Windows-only")
def test_resolve_cmd_shim_on_windows(tmp_path):
    # Create a minimal .cmd file in a temp directory.
    shim = tmp_path / "orch_test_shim.cmd"
    shim.write_text("@echo off\n")

    # Prepend tmp_path to PATH so shutil.which finds it.
    original_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(tmp_path) + os.pathsep + original_path
    try:
        resolved = util.resolve(["orch_test_shim"])
        assert resolved[0].lower().endswith("orch_test_shim.cmd")
    finally:
        os.environ["PATH"] = original_path


# ---------------------------------------------------------------------------
# sh() integration: resolve is called before subprocess.run
# ---------------------------------------------------------------------------


def test_sh_resolves_bare_name(tmp_path):
    # Create a tiny executable script in a temp dir.
    if sys.platform == "win32":
        script = tmp_path / "orch_echo_test.cmd"
        script.write_text("@echo off\necho hello\n")
        bare = "orch_echo_test"
    else:
        script = tmp_path / "orch_echo_test"
        script.write_text("#!/bin/sh\necho hello\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        bare = "orch_echo_test"

    original_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(tmp_path) + os.pathsep + original_path
    try:
        result = util.sh([bare], cwd=str(tmp_path))
        assert result.returncode == 0
    finally:
        os.environ["PATH"] = original_path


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
    src = pathlib.Path(__file__).parent.parent / "src" / "beads_orch"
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


def test_sh_scrub_changes_child_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "venv"))
    monkeypatch.setenv("ORCH_CONFIG", "c")
    cmd = [sys.executable, "-c", "import os,json;print(json.dumps(dict(os.environ)))"]
    import json

    plain = json.loads(util.sh(cmd, cwd=tmp_path).stdout)
    assert plain["VIRTUAL_ENV"] and plain["ORCH_CONFIG"] == "c"
    scrubbed = json.loads(
        util.sh(cmd, cwd=tmp_path, scrub=tmp_path / "bin", extra_env={"ORCH_DB": "x"}).stdout
    )
    assert "VIRTUAL_ENV" not in scrubbed and "ORCH_CONFIG" not in scrubbed
    assert scrubbed["ORCH_DB"] == "x"
    assert scrubbed["PATH"].startswith(str(tmp_path / "bin"))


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


@pytest.mark.skipif(sys.platform == "win32", reason="process groups and /proc are POSIX only")
def test_end_leftovers_without_proc_only_kills_the_group(tmp_path):
    p = subprocess.Popen(["sleep", "600"], start_new_session=True)
    assert util.end_leftovers(p, "no-such-run", "t-1", tmp_path / "missing") == []
    assert p.wait(timeout=10) != 0
    assert util.end_leftovers(p, "no-such-run", "t-1", tmp_path) == []  # group already gone


def test_sh_without_run_id_has_no_leftover_scan(tmp_path):
    r = util.sh([sys.executable, "-c", "pass"], cwd=tmp_path, group=True)
    assert r.leftovers == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc is Linux only")
def test_sh_reports_leftovers_on_timeout_and_exit(tmp_path):
    spawn = (
        "import subprocess,sys;"
        "subprocess.Popen(['sleep','600'],start_new_session=True,"
        "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)"
    )
    r = util.sh(
        [sys.executable, "-c", spawn],
        cwd=tmp_path,
        group=True,
        extra_env={"ORCH_RUN_ID": "r-1"},
        run_id="r-1",
        label="t-1",
    )
    assert [c for _, c in r.leftovers] == ["sleep 600"]
    with pytest.raises(subprocess.TimeoutExpired) as ei:
        util.sh(
            [sys.executable, "-c", spawn + ";import time;time.sleep(60)"],
            cwd=tmp_path,
            group=True,
            timeout=1,
            extra_env={"ORCH_RUN_ID": "r-2"},
            run_id="r-2",
            label="t-1",
        )
    assert [c for _, c in ei.value.leftovers] == ["sleep 600"]


def test_git_passes_timeout_through(monkeypatch, tmp_path):
    seen = {}

    def fake_sh(cmd, cwd, check=True, timeout=None, **kw):
        seen.update(cmd=cmd, cwd=cwd, check=check, timeout=timeout)

    monkeypatch.setattr(util, "sh", fake_sh)
    util.git("status", cwd=tmp_path, check=False, timeout=7)
    assert seen == {"cmd": ["git", "status"], "cwd": tmp_path, "check": False, "timeout": 7}
    util.git("status", cwd=tmp_path)
    assert seen["timeout"] is None and seen["check"] is True
