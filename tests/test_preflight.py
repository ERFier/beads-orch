"""Preflight checks: program resolution and shell working-directory fidelity."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import preflight

pytestmark = pytest.mark.e2e

_SRC = str(Path(__file__).parent.parent / "src")


def _orch(ws, *args, extra_env=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + os.pathsep + env.get("PYTHONPATH", "")
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.root / "sys",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def test_missing_tool_program_exits_2(workspace):
    """orch run exits 2 before dispatching when a role's tool program is missing."""
    extra = """
[tools.missing-tool]
cmd = ["orch-no-such-program-xyz-abc"]
coauthor = "Test <test@example.invalid>"

[roles.missing-role]
level = "repo"
kind = "work"
tool = "missing-tool"
prompt = "worker.md"
"""
    ws = workspace(extra_roles=extra)
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    assert "orch-no-such-program-xyz-abc" in combined
    assert "missing-role" in combined


def _make_fake_bash(bin_dir: Path) -> None:
    """Install a fake `bash` that cd's to $HOME before running its command.

    This exercises the actual cwd-detection mechanism: the probe creates a marker
    file in a temp dir, runs bash with cwd=tempdir, and our fake bash changes to
    $HOME first so 'test -f .orch-preflight' fails (file not in $HOME).

    Creates a platform-appropriate script: .cmd on Windows, executable shell script on POSIX.
    """
    if sys.platform == "win32":
        fake = bin_dir / "bash.cmd"
        # cd to %USERPROFILE% (equivalent of $HOME); probe file won't be there.
        fake.write_text("@echo off\ncd /d %USERPROFILE%\nexit /b 1\n")
    else:
        fake = bin_dir / "bash"
        # cd to $HOME, then exec the real shell with the same args so the
        # probe's 'test -f .orch-preflight' runs in $HOME, not the given cwd.
        fake.write_text('#!/bin/sh\ncd "$HOME"\nexec /bin/sh "$@"\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def test_shell_ignores_cwd_exits_2(workspace, tmp_path):
    """orch run exits 2 when bash cd's to $HOME before running, naming the shell and probe dir."""
    ws = workspace()

    fake_bin = tmp_path / "fake-bash-bin"
    fake_bin.mkdir()
    _make_fake_bash(fake_bin)

    patched_path = str(fake_bin) + os.pathsep + os.environ.get("PATH", "")
    r = _orch(ws, "run", "--once", extra_env={"PATH": patched_path})
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    # Must name the shell and report where it started (the probe directory).
    assert "bash" in combined.lower()
    assert "ignores working directory" in combined


def test_normal_workspace_logs_bash_once(workspace):
    """Normal workspace run completes and logs the resolved bash path exactly once."""
    ws = workspace()
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0
    combined = r.stdout + r.stderr
    bash_log_lines = [
        line for line in combined.splitlines() if "preflight" in line and "bash" in line
    ]
    assert len(bash_log_lines) == 1


def test_multiple_missing_programs_all_reported(workspace):
    """orch run reports every missing tool program, not just the first one found."""
    extra = """
[tools.missing-alpha]
cmd = ["orch-no-such-alpha-xyz"]
coauthor = "Test <test@example.invalid>"

[tools.missing-beta]
cmd = ["orch-no-such-beta-xyz"]
coauthor = "Test <test@example.invalid>"

[roles.missing-role-alpha]
level = "repo"
kind = "work"
tool = "missing-alpha"
prompt = "worker.md"

[roles.missing-role-beta]
level = "repo"
kind = "work"
tool = "missing-beta"
prompt = "worker.md"
"""
    ws = workspace(extra_roles=extra)
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    # Preflight must collect all failures and print them all, not stop at the first.
    assert "orch-no-such-alpha-xyz" in combined
    assert "orch-no-such-beta-xyz" in combined


def test_openspec_archive_missing_program_exits_2(workspace):
    """orch run exits 2 when the first word of openspec_archive does not resolve."""
    extra = """
[repos.extra-archive]
path = "csaf-toolkit"
base_branch = "develop"
openspec_archive = "orch-no-such-openspec-program-xyz archive {name}"
"""
    ws = workspace(extra_roles=extra)
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    assert "orch-no-such-openspec-program-xyz" in combined


@pytest.mark.skipif(sys.platform != "win32", reason="cmd/bat shims only exist on Windows")
def test_cmd_shim_on_agent_tool_warns(workspace, tmp_path):
    """A .cmd agent tool triggers a preflight warning on Windows; the run is not aborted."""
    shim_bin = tmp_path / "cmd-shim-bin"
    shim_bin.mkdir()
    (shim_bin / "xcmdtool.cmd").write_text("@echo off\nexit /b 0\n")

    extra = """
[tools.cmd-tool]
cmd = ["xcmdtool"]
coauthor = "Test <test@example.invalid>"

[roles.cmd-role]
level = "repo"
kind = "work"
tool = "cmd-tool"
prompt = "worker.md"
"""
    ws = workspace(extra_roles=extra)
    patched_path = str(shim_bin) + os.pathsep + os.environ.get("PATH", "")
    r = _orch(ws, "run", "--once", extra_env={"PATH": patched_path})
    combined = r.stdout + r.stderr
    assert r.returncode == 0, f"preflight aborted on .cmd tool (should warn, not fail):\n{combined}"
    assert ".cmd" in combined.lower(), f"expected .cmd mention in preflight output:\n{combined}"
    assert "cmd.exe" in combined or "batch" in combined, (
        f"expected cmd.exe/batch-argument reason in preflight output:\n{combined}"
    )


@pytest.mark.skipif(sys.platform != "win32", reason="cmd/bat shims only exist on Windows")
def test_bat_shim_on_agent_tool_warns(workspace, tmp_path):
    """A .bat agent tool also triggers the preflight warning on Windows (not just .cmd)."""
    shim_bin = tmp_path / "bat-shim-bin"
    shim_bin.mkdir()
    (shim_bin / "xbattool.bat").write_text("@echo off\nexit /b 0\n")

    extra = """
[tools.bat-tool]
cmd = ["xbattool"]
coauthor = "Test <test@example.invalid>"

[roles.bat-role]
level = "repo"
kind = "work"
tool = "bat-tool"
prompt = "worker.md"
"""
    ws = workspace(extra_roles=extra)
    patched_path = str(shim_bin) + os.pathsep + os.environ.get("PATH", "")
    r = _orch(ws, "run", "--once", extra_env={"PATH": patched_path})
    combined = r.stdout + r.stderr
    assert r.returncode == 0, f"preflight aborted on .bat tool (should warn, not fail):\n{combined}"
    assert ".bat" in combined.lower(), f"expected .bat mention in preflight output:\n{combined}"
    assert "cmd.exe" in combined or "batch" in combined, (
        f"expected cmd.exe/batch-argument reason in preflight output:\n{combined}"
    )


def _set_gate_shell(ws, argv):
    toml = ws.root / "sys" / "orch.toml"
    line = "gate_shell = [" + ", ".join(f'"{a}"' for a in argv) + "]"
    toml.write_text(toml.read_text().replace("[general]\n", "[general]\n" + line + "\n", 1))


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX paths")
def test_missing_gate_shell_path_exits_2(workspace, tmp_path):
    ws = workspace()
    missing = str(tmp_path / "missing-shell")
    _set_gate_shell(ws, [missing, "-lc"])
    for args in (("run", "--once"), ("approve", "X")):
        r = _orch(ws, *args)
        assert r.returncode == 2
        assert f"gate shell {missing}: not found" in r.stdout + r.stderr


def test_gate_shell_bare_name_not_on_path_exits_2(workspace):
    ws = workspace()
    _set_gate_shell(ws, ["orch-no-such-shell-xyz", "-lc"])
    r = _orch(ws, "run", "--once")
    assert r.returncode == 2
    assert "gate shell orch-no-such-shell-xyz: not found" in r.stdout + r.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks and POSIX PATH")
def test_gate_shell_path_is_probed_and_logged_without_bash_on_path(workspace, tmp_path):
    ws = workspace()
    mybash = tmp_path / "mybash"
    mybash.symlink_to(shutil.which("bash"))
    _set_gate_shell(ws, [str(mybash), "-lc"])
    # PATH without any bash: only git, bd and the fakes.
    only = tmp_path / "only-bin"
    only.mkdir()
    (only / "git").symlink_to(shutil.which("git"))
    bd = shutil.which("bd")
    dirs = [str(tmp_path / "bin"), str(only)]
    if bd and Path(bd).parent != tmp_path / "bin":
        (only / "bd").symlink_to(bd)
    r = _orch(ws, "run", "--once", extra_env={"PATH": os.pathsep.join(dirs)})
    combined = r.stdout + r.stderr
    assert r.returncode == 0, combined
    assert f"preflight: gate shell is {mybash}" in combined


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bits")
def test_resolve_gate_shell_rejects_directory_and_non_executable(tmp_path):
    plain = tmp_path / "plain"
    plain.write_text("x")
    plain.chmod(0o644)
    assert preflight.resolve_gate_shell([str(tmp_path), "-lc"]) is None
    assert preflight.resolve_gate_shell([str(plain), "-lc"]) is None
    plain.chmod(0o755)
    assert preflight.resolve_gate_shell([str(plain), "-lc"]) == str(plain)


def test_check_gate_shell_probes_with_configured_arguments(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(preflight.subprocess, "run", fake_run)
    cfg = SimpleNamespace(gate_shell=["bash", "--norc", "-c"])
    assert preflight._check_gate_shell(cfg) == []
    resolved = preflight.resolve_gate_shell(["bash"])
    assert calls == [[resolved, "--norc", "-c", "test -f .orch-preflight"]]


def _tool_cfg(roles, tools):
    return SimpleNamespace(
        roles=roles,
        tools={name: {"cmd": [prog]} for name, prog in tools.items()},
        repos={},
        gate_shell=["bash", "-lc"],
    )


def test_every_listed_tool_is_checked_and_labelled(monkeypatch, capsys):
    monkeypatch.setattr(preflight, "_check_gate_shell", lambda cfg: [])
    missing = "orch-no-such-codex-xyz"
    cfg = _tool_cfg(
        {"dev": {"tools": ["t-claude", "t-codex"]}},
        {"t-claude": sys.executable, "t-codex": missing},
    )
    with pytest.raises(SystemExit) as exc:
        preflight.check(cfg)
    assert exc.value.code == 2
    out = capsys.readouterr().out
    assert f"{missing}: not found on PATH (tool:t-codex, role:dev)" in out
    assert "t-claude" not in out


def test_tool_listed_by_two_roles_is_resolved_once(monkeypatch):
    monkeypatch.setattr(preflight, "_check_gate_shell", lambda cfg: [])
    seen = []

    def spy(prog):
        seen.append(prog)
        return prog

    monkeypatch.setattr(preflight, "_resolve_one", spy)
    cfg = _tool_cfg(
        {"first": {"tools": ["shared"]}, "second": {"tools": ["other", "shared"]}},
        {"shared": "prog-shared", "other": "prog-other"},
    )
    preflight.check(cfg)
    assert seen == ["bd", "git", "prog-shared", "prog-other"]


def test_first_role_labels_shared_tool(monkeypatch, capsys):
    monkeypatch.setattr(preflight, "_check_gate_shell", lambda cfg: [])
    monkeypatch.setattr(preflight, "_resolve_one", lambda p: None if p == "prog-x" else p)
    cfg = _tool_cfg(
        {"first": {"tools": ["x"]}, "second": {"tool": "x"}},
        {"x": "prog-x"},
    )
    with pytest.raises(SystemExit):
        preflight.check(cfg)
    assert "prog-x: not found on PATH (tool:x, role:first)" in capsys.readouterr().out


def test_single_tool_role_unchanged_and_agentless_role_skipped(monkeypatch):
    monkeypatch.setattr(preflight, "_check_gate_shell", lambda cfg: [])
    seen = []
    monkeypatch.setattr(preflight, "_resolve_one", lambda p: seen.append(p) or p)
    cfg = _tool_cfg({"dev": {"tool": "x"}, "merge": {"kind": "merge"}}, {"x": "prog-x"})
    preflight.check(cfg)
    assert seen == ["bd", "git", "prog-x"]


@pytest.mark.skipif(sys.platform != "win32", reason="cmd/bat shims only exist on Windows")
def test_cmd_shim_on_second_listed_tool_warns(monkeypatch, capsys):
    monkeypatch.setattr(preflight, "_check_gate_shell", lambda cfg: [])
    monkeypatch.setattr(
        preflight, "_resolve_one", lambda p: "C:\\bin\\x.cmd" if p == "xsecond" else p
    )
    cfg = _tool_cfg({"dev": {"tools": ["t-one", "t-two"]}}, {"t-one": "xfirst", "t-two": "xsecond"})
    preflight.check(cfg)
    out = capsys.readouterr()
    assert "tool:t-two, role:dev" in out.out + out.err
    assert ".cmd" in (out.out + out.err)
