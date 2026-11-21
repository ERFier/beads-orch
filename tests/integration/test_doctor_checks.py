"""The git doctor check against the real git and stand-in `git` scripts (ADR-0023 D4)."""

from __future__ import annotations

import dataclasses
import json
import os
import shlex
import shutil
import stat

import pytest

from beads_orch.app import doctor
from beads_orch.app.doctor import make_context
from beads_orch.platform import schedule
from beads_orch.platform.config import C
from beads_orch.platform.util import git

pytestmark = pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell scripts")


def _git_check():
    return doctor._git(make_context(None))


def _fake_git(tmp_path, monkeypatch, body):
    script = tmp_path / "git"
    script.write_text("#!/bin/sh\n" + body + "\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(tmp_path))


def test_git_ok_with_real_git():
    (r,) = _git_check()
    assert r.status == "ok" and r.message.startswith("git ")


def test_git_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    (r,) = _git_check()
    assert (r.status, r.message) == ("fail", "git not found on PATH")


def test_git_version_not_recognised(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo hello")
    (r,) = _git_check()
    assert (r.status, r.message) == ("warn", "git version not recognised")


def test_git_nonzero_exit_fails(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "exit 3")
    (r,) = _git_check()
    assert r.status == "fail"


def test_git_version_from_stderr(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo 'git version 2.31.0' >&2")
    (r,) = _git_check()
    assert (r.status, r.message) == ("ok", "git 2.31.0")


def test_git_output_beyond_version_is_never_shown(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo SECRET-MARK 2.40.0")
    (line,) = doctor.run(make_context(None), only=["git"])
    assert "git 2.40.0" in line.message
    assert "SECRET-MARK" not in f"{line.message} {line.hint}"


def test_git_timeout_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "PROBE_TIMEOUT", 1)
    _fake_git(tmp_path, monkeypatch, "exec sleep 30")
    monkeypatch.setenv("PATH", f"{tmp_path}:/bin:/usr/bin")
    (r,) = _git_check()
    assert (r.status, r.message) == ("warn", "git --version timed out")


def test_req120_e_huge_version_output_only_the_version_is_used(tmp_path, monkeypatch):
    _fake_git(
        tmp_path,
        monkeypatch,
        "echo 'git version 2.40.0'\n/usr/bin/head -c 1048576 /dev/zero | /usr/bin/tr '\\0' 'x'",
    )
    (r,) = _git_check()
    assert (r.status, r.message) == ("ok", "git 2.40.0")
    assert "xxxx" not in f"{r.message} {r.hint}"


def test_req120_e_version_beyond_the_first_64_kib_is_not_read(tmp_path, monkeypatch):
    _fake_git(
        tmp_path,
        monkeypatch,
        "/usr/bin/head -c 70000 /dev/zero | /usr/bin/tr '\\0' 'x'\necho\necho 'git version 2.40.0'",
    )
    (r,) = _git_check()
    assert r.message == "git version not recognised"


def _ctx(workspace):
    ws = workspace()
    C.load(ws.sys / "orch.toml")
    return ws, make_context(C)


def _repo_lines(ctx):
    return [x for x in doctor.run(ctx, only=["repo"])]


def test_repo_ok_for_every_repo(workspace):
    ws, ctx = _ctx(workspace)
    lines = _repo_lines(ctx)
    assert [x.label for x in lines] == [f"repo:{d}" for d in ctx.repos]
    for x in lines:
        assert x.status == "ok"
        db = x.label.split(":", 1)[1]
        assert x.message == f"{doctor.repo_path(db)} on {doctor.base_of(db)}"


def test_repo_missing_base_branch(workspace):
    ws, ctx = _ctx(workspace)
    C.repos["csaf-toolkit"]["base_branch"] = "nope"
    (x,) = [x for x in _repo_lines(ctx) if x.label == "repo:csaf-toolkit"]
    path = doctor.repo_path("csaf-toolkit")
    assert x.status == "fail"
    assert x.message == f"base branch 'nope' not found in {path}"
    assert "csaf-toolkit" in x.hint


def test_repo_path_missing_and_not_a_work_tree(workspace, tmp_path):
    ws, ctx = _ctx(workspace)
    C.repos["csaf-toolkit"]["path"] = "gone"
    plain = ws.root / "plain"
    plain.mkdir()
    C.repos["csaf-pipeline"]["path"] = "plain"
    by = {x.label: x for x in _repo_lines(ctx)}
    assert by["repo:csaf-toolkit"].status == "fail"
    assert by["repo:csaf-toolkit"].message.endswith("gone does not exist")
    assert by["repo:csaf-pipeline"].message == f"{plain.resolve()} is not a git work tree"


def test_repo_timeout_fails(workspace, monkeypatch):
    ws, ctx = _ctx(workspace)

    def slow(*a, **k):
        raise doctor.subprocess.TimeoutExpired("git", 10)

    monkeypatch.setattr(doctor, "git", slow)
    by = {x.label: x for x in _repo_lines(ctx)}
    assert all(x.status == "fail" and "timed out in" in x.message for x in by.values())


def test_repos_unchanged_by_the_checks(workspace):
    ws, ctx = _ctx(workspace)

    def snap():
        return {
            d: (
                git("status", "--porcelain", cwd=doctor.repo_path(d)).stdout,
                (doctor.repo_path(d) / ".git" / "HEAD").read_text(),
            )
            for d in ctx.repos
        }

    before = snap()
    _repo_lines(ctx)
    assert snap() == before


def test_req123_a_roots_ok_and_creates_nothing(workspace):
    ws, ctx = _ctx(workspace)
    assert not C.wt_root.exists() and not C.snap.exists()
    lines = doctor.run(ctx, only=["roots"])
    assert [x.status for x in lines] == ["ok", "ok"]
    assert lines[0].message == f"worktree root {C.wt_root}"
    assert lines[1].message == f"snapshot root {C.snap}"
    assert not C.wt_root.exists() and not C.snap.exists()


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="needs permission checks",
)
def test_roots_not_writable(workspace):
    ws, ctx = _ctx(workspace)
    locked = ws.root / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        C.wt_root = locked / "wt"
        C.snap = locked / "snap"
        lines = doctor.run(ctx, only=["roots"])
    finally:
        locked.chmod(0o700)
    assert [x.status for x in lines] == ["fail", "fail"]
    assert lines[0].message == f"worktree root {C.wt_root} is not writable"
    assert "worktree_root" in lines[0].hint
    assert "snapshot_root" in lines[1].hint


def test_roots_file_ancestor_is_not_writable(workspace):
    ws, ctx = _ctx(workspace)
    f = ws.root / "afile"
    f.write_text("x")
    C.wt_root = f / "wt"
    lines = doctor.run(ctx, only=["roots"])
    assert lines[0].status == "fail"


def test_checks_registered_in_table_order():
    names = [c.name for c in doctor.checks()]
    assert names.index("gate-shell") < names.index("roots") < names.index("repo")
    assert names.index("machine-settings") == names.index("temp") + 1


def _script(directory, name, body):
    directory.mkdir(exist_ok=True)
    p = directory / name
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


def _lines(ctx, name):
    return doctor.run(ctx, only=[name])


def test_req415_current_bd_ok_with_the_fake(workspace):
    ws, ctx = _ctx(workspace)
    before = {p: p.read_bytes() for p in ws.root.rglob("db.json")}
    (x,) = _lines(ctx, "bd")
    assert (x.status, x.message) == ("ok", "bd 1.3.1 (Dolt-based)")
    assert {p: p.read_bytes() for p in ws.root.rglob("db.json")} == before
    assert not list(ws.root.rglob("db.lock"))
    assert not (ws.sys / ".orchestra" / "state.json").exists()


def test_req415_old_bd_fails_doctor_but_dispatches_with_local_state(
    workspace, tmp_path, monkeypatch
):
    ws, ctx = _ctx(workspace)
    db = "csaf-toolkit"
    tid = ws.bd(db, "create", "Old bd", "-l", "role:impl-simple", "-d", "TEST: true")["id"]
    fake = shutil.which("bd")
    assert fake is not None
    _script(
        tmp_path / "old",
        "bd",
        'if [ "$1" = update ] && [ "$2" = --help ]; then echo "--claim"; exit 0; fi\n'
        'for arg in "$@"; do\n'
        '  if [ "$arg" = --set-metadata ]; then echo "unknown flag: --set-metadata" >&2; '
        "exit 1; fi\n"
        "done\n"
        f'exec {shlex.quote(fake)} "$@"',
    )
    monkeypatch.setenv("PATH", f"{tmp_path / 'old'}{os.pathsep}{os.environ['PATH']}")
    before = {p: p.read_bytes() for p in ws.root.rglob("db.json")}
    # The old bd lists neither update metadata flag: one fail line per missing flag.
    assert [(x.status, x.message, x.hint) for x in _lines(ctx, "bd")] == [
        (
            "fail",
            "bd lacks --set-metadata; orch cannot set gate commands",
            "install bd 1.3.1 or later",
        ),
        (
            "fail",
            "bd lacks --unset-metadata; orch cannot set gate commands",
            "install bd 1.3.1 or later",
        ),
    ]
    assert {p: p.read_bytes() for p in ws.root.rglob("db.json")} == before
    assert not (ws.sys / ".orchestra" / "state.json").exists()
    out = ws.orch("run", "--once")
    assert out.count(f"state: bd in {db} has no --set-metadata; shared state stays local") == 1
    issue = ws.issues(db)[tid]
    assert "ready-to-merge" in issue["labels"]
    assert "orch" not in issue.get("metadata", {})
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text())
    assert state["tickets"][f"{db}:{tid}"]["branch"].startswith(f"feature/{tid}-")


def test_req120_g_bd_version_runs_without_beads_dir(workspace, tmp_path, monkeypatch):
    ws, ctx = _ctx(workspace)
    monkeypatch.setenv("BEADS_DIR", "/nonexistent")
    _script(
        tmp_path / "b",
        "bd",
        'test -z "$BEADS_DIR" || exit 1; case "$1" in version) echo "bd version 1.2.0";; '
        "*) echo --metadata --set-metadata --unset-metadata --claim;; esac",
    )
    monkeypatch.setenv("PATH", f"{tmp_path / 'b'}{os.pathsep}{os.environ['PATH']}")
    (x,) = _lines(ctx, "bd")
    assert x.message == "bd 1.2.0 (Dolt-based)"


def test_req420_current_bd(workspace):
    ws, ctx = _ctx(workspace)
    (x,) = _lines(ctx, "bd")
    assert x.status == "ok"


def test_req420_old_bd(workspace, monkeypatch):
    ws, ctx = _ctx(workspace)
    monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
    lines = _lines(ctx, "bd")
    assert {x.status for x in lines} == {"fail"}
    assert "bd lacks --set-metadata; orch cannot set gate commands" in [x.message for x in lines]
    assert {x.hint for x in lines} == {"install bd 1.3.1 or later"}


def test_req420_bd_without_metadata_fails(workspace, monkeypatch):
    import sys

    from beads_orch.platform.util import sh

    ws = workspace()
    monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
    result = sh(
        [sys.executable, "-m", "beads_orch", "doctor", "--only", "bd"], cwd=ws.sys, check=False
    )
    assert result.returncode == 1
    assert "fail" in result.stdout and "orch cannot set gate commands" in result.stdout


def test_bd_predates_dolt(workspace, tmp_path, monkeypatch):
    ws, ctx = _ctx(workspace)
    _script(tmp_path / "b", "bd", "echo bd version 0.9.0")
    monkeypatch.setenv("PATH", f"{tmp_path / 'b'}{os.pathsep}{os.environ['PATH']}")
    (x,) = _lines(ctx, "bd")
    assert (x.status, x.message) == ("warn", "bd 0.9.0 predates the Dolt backend")


@pytest.mark.parametrize("body", ["echo hello", "echo 1.2.3; exit 1"])
def test_bd_version_not_recognised(workspace, tmp_path, monkeypatch, body):
    ws, ctx = _ctx(workspace)
    _script(tmp_path / "b", "bd", body)
    monkeypatch.setenv("PATH", f"{tmp_path / 'b'}{os.pathsep}{os.environ['PATH']}")
    (x,) = _lines(ctx, "bd")
    assert (x.status, x.message) == ("warn", "bd version not recognised")


def test_bd_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    (r,) = doctor._bd(make_context(None))
    assert r.status == "fail" and "Dolt-based" in r.hint


def test_beads_db_readable_per_repo(workspace):
    ws, ctx = _ctx(workspace)
    lines = _lines(ctx, "beads-db")
    assert [x.label for x in lines] == [f"beads-db:{d}" for d in ctx.repos]
    assert all((x.status, x.message) == ("ok", "readable") for x in lines)


def test_beads_db_failure(workspace, monkeypatch):
    ws, ctx = _ctx(workspace)
    monkeypatch.setenv("FAKE_BD_FAIL", "list")
    lines = _lines(ctx, "beads-db")
    for x in lines:
        path = doctor.repo_path(x.label.split(":", 1)[1])
        assert x.status == "fail" and x.message == f"bd list failed in {path}"
        hint = f"run bd init or bd bootstrap in {path}, or check its .beads directory"
        assert x.hint == hint[:200]


@pytest.mark.parametrize(
    ("data", "status"),
    [([], "ok"), ({"issues": []}, "ok"), ({"issues": 1}, "fail"), ("x", "fail"), (None, "fail")],
)
def test_beads_db_json_shapes(workspace, monkeypatch, data, status):
    ws, ctx = _ctx(workspace)
    monkeypatch.setattr("beads_orch.adapters.beads.bd.bd", lambda *a, **k: data)
    assert {x.status for x in _lines(ctx, "beads-db")} == {status}


def test_beads_db_bad_json_timeout_and_oserror(workspace, monkeypatch):
    ws, ctx = _ctx(workspace)

    def bad(*a, **k):
        raise doctor.json.JSONDecodeError("x", "", 0)

    monkeypatch.setattr("beads_orch.adapters.beads.bd.bd", bad)
    assert {x.message for x in _lines(ctx, "beads-db")} == {"bd list returned no JSON"}

    def slow(*a, **k):
        raise doctor.subprocess.TimeoutExpired("bd", 1)

    monkeypatch.setattr("beads_orch.adapters.beads.bd.bd", slow)
    assert all("timed out" in x.message for x in _lines(ctx, "beads-db"))

    def gone(*a, **k):
        raise FileNotFoundError("bd")

    monkeypatch.setattr("beads_orch.adapters.beads.bd.bd", gone)
    assert all(x.message == "bd not found on PATH" for x in _lines(ctx, "beads-db"))


def _openspec_ctx(workspace, tmp_path, monkeypatch, command, body=None):
    ws, ctx = _ctx(workspace)
    C.repos["csaf-toolkit"]["openspec_validate"] = command
    if body is not None:
        _script(tmp_path / "os", "openspec", body)
    _script(tmp_path / "os", "npx", "exit 0")
    monkeypatch.setenv("PATH", f"{tmp_path / 'os'}{os.pathsep}{os.environ['PATH']}")
    return ctx


def test_openspec_version(workspace, tmp_path, monkeypatch):
    ctx = _openspec_ctx(workspace, tmp_path, monkeypatch, "openspec validate --all", "echo 1.2.0")
    (x,) = _lines(ctx, "openspec")
    assert (x.status, x.message) == ("ok", "openspec 1.2.0")


def test_openspec_no_version_warns(workspace, tmp_path, monkeypatch):
    ctx = _openspec_ctx(workspace, tmp_path, monkeypatch, "openspec validate --all", "exit 0")
    (x,) = _lines(ctx, "openspec")
    assert x.status == "warn"


def test_openspec_missing_fails(workspace, tmp_path, monkeypatch):
    ctx = _openspec_ctx(workspace, tmp_path, monkeypatch, "openspec validate --all")
    monkeypatch.setattr(doctor, "resolve_program", lambda prog: None)
    (x,) = _lines(ctx, "openspec")
    assert (x.status, x.message) == ("fail", "openspec not found on PATH")


def test_openspec_vanishing_program_fails(workspace, tmp_path, monkeypatch):
    ctx = _openspec_ctx(workspace, tmp_path, monkeypatch, "openspec validate", "echo 1.0.0")
    monkeypatch.setattr(doctor, "_probe", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    (x,) = _lines(ctx, "openspec")
    assert x.status == "fail"


def test_openspec_other_word_is_not_probed(workspace, tmp_path, monkeypatch):
    ctx = _openspec_ctx(workspace, tmp_path, monkeypatch, "npx openspec validate")
    (x,) = _lines(ctx, "openspec")
    assert (x.status, x.message) == ("ok", "npx resolves; version not probed")


def test_openspec_other_word_missing(workspace, tmp_path, monkeypatch):
    ctx = _openspec_ctx(workspace, tmp_path, monkeypatch, "pnpx openspec validate")
    monkeypatch.setattr(doctor, "resolve_program", lambda prog: None)
    (x,) = _lines(ctx, "openspec")
    assert x.status == "fail" and x.message == "pnpx not found on PATH"


def test_openspec_no_repo_uses_it(workspace):
    ws, ctx = _ctx(workspace)
    assert _lines(ctx, "openspec") == []


def _tool_ctx(workspace, tmp_path, monkeypatch, tools):
    """tools: {name: (cmd, agent or None)}; scripts live in tmp_path/t."""
    ws, ctx = _ctx(workspace)
    for name, (cmd, agent) in tools.items():
        C.tools[name] = {"cmd": cmd, **({"agent": agent} if agent else {})}
    monkeypatch.setenv("PATH", f"{tmp_path / 't'}{os.pathsep}{os.environ['PATH']}")
    return dataclasses.replace(ctx, tools=tuple(tools))


def test_tool_missing_program(workspace, tmp_path, monkeypatch):
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"x": (["no-such-prog-x", "-p"], None)})
    (x,) = _lines(ctx, "tool")
    assert x.label == "tool:x"
    assert (x.status, x.message) == ("fail", "no-such-prog-x not found on PATH")
    assert x.hint == "install no-such-prog-x or add its directory to PATH"


def test_req120_f_generic_tool_is_never_run(workspace, tmp_path, monkeypatch):
    marker = tmp_path / "marker"
    p = _script(tmp_path / "t", "gen", f"touch {marker}")
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"g": (["gen"], None)})
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("ok", f"{p}; not probed")
    assert not marker.exists()


def test_tool_claude_help_without_auth(workspace, tmp_path, monkeypatch):
    _script(
        tmp_path / "t",
        "claude",
        'if [ "$1" = --version ]; then echo "2.1.3 (Claude Code)"; exit 0; fi\n'
        'echo "Commands:"; echo "  mcp   x"; echo "reauth is not  auth"',
    )
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"c": (["claude"], None)})
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("warn", "claude 2.1.3, login status unknown")


def test_tool_claude_not_logged_in_and_logged_in(workspace, tmp_path, monkeypatch):
    log = tmp_path / "calls"
    _script(
        tmp_path / "t",
        "claude",
        f'echo "$@" >> {log}\n'
        'case "$1" in --version) echo 2.1.3;; --help) echo "  auth  Manage";;\n'
        f"auth) exit $(cat {tmp_path}/rc);; esac",
    )
    (tmp_path / "rc").write_text("1")
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"c": (["claude"], None)})
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("fail", "claude 2.1.3, not logged in")
    assert x.hint == "run `claude auth login`"
    (tmp_path / "rc").write_text("0")
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message, x.hint) == ("ok", "claude 2.1.3, logged in", "")
    assert "auth status" in log.read_text()


def test_tool_claude_env_and_timeout(workspace, tmp_path, monkeypatch):
    _script(
        tmp_path / "t",
        "claude",
        'case "$1" in --version) echo 2.1.3;; --help) echo "  auth  x";;\n'
        'auth) test "$CLAUDE_CODE_DISABLE_BACKGROUND_TASKS" = 1 && exec sleep 30;; esac',
    )
    monkeypatch.setattr(doctor, "PROBE_TIMEOUT", 1)
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"c": (["claude"], None)})
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("warn", "claude 2.1.3, login status unknown (timed out)")


def test_tool_codex(workspace, tmp_path, monkeypatch):
    _script(
        tmp_path / "t",
        "codex",
        f'case "$1" in --version) echo "codex-cli 0.46.0";; login) exit $(cat {tmp_path}/rc);; esac',
    )
    (tmp_path / "rc").write_text("1")
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"x": (["codex"], None)})
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("fail", "codex 0.46.0, not logged in")
    assert x.hint == "run `codex login`"
    (tmp_path / "rc").write_text("0")
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("ok", "codex 0.46.0, logged in")


def test_tool_version_not_recognised_and_oserror(workspace, tmp_path, monkeypatch):
    _script(tmp_path / "t", "codex", "case $1 in login) exit 0;; esac")
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"x": (["codex"], None)})
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("warn", "version not recognised, logged in")
    monkeypatch.setattr(doctor, "_probe", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("warn", "version not recognised, login status unknown")


def test_tool_login_hint_default_and_timeout_of_help(workspace, tmp_path, monkeypatch):
    s = doctor.STRATEGIES["codex"]
    monkeypatch.setattr(s, "login_hint", None)
    _script(tmp_path / "t", "codex", "case $1 in --version) echo 1.0.0;; login) exit 2;; esac")
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"x": (["codex"], None)})
    (x,) = _lines(ctx, "tool")
    assert x.hint == "log in to codex"
    monkeypatch.setattr(s, "login_help_word", "login")
    monkeypatch.setattr(doctor, "PROBE_TIMEOUT", 1)
    _script(tmp_path / "t", "codex", "case $1 in --version) echo 1.0.0;; *) exec sleep 30;; esac")
    (x,) = _lines(ctx, "tool")
    assert x.message == "codex 1.0.0, login status unknown"


def test_tool_without_version_or_login_argv(workspace, tmp_path, monkeypatch):
    s = doctor.STRATEGIES["codex"]
    monkeypatch.setattr(s, "version_argv", None)
    monkeypatch.setattr(s, "login_argv", None)
    p = _script(tmp_path / "t", "codex", "exit 0")
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"x": (["codex"], None)})
    (x,) = _lines(ctx, "tool")
    assert (x.status, x.message) == ("ok", f"{p}; not probed")


def test_req120_f_wsl_never_receives_auth(workspace, tmp_path, monkeypatch):
    log = tmp_path / "wsl.log"
    _script(tmp_path / "t", "wsl", f'echo "$@" >> {log}; echo "  auth"')
    ctx = _tool_ctx(workspace, tmp_path, monkeypatch, {"w": (["wsl", "claude"], "claude-code")})
    (x,) = _lines(ctx, "tool")
    assert x.message.endswith("; not probed")
    assert not log.exists()


def test_req120_e_probe_output_is_never_shown(workspace, tmp_path, monkeypatch):
    noise = (
        "echo SECRET-MARK; printf '\\033]52;c;eA==\\007'; echo 'logged in as a@b.c';"
        " echo SECRET-MARK >&2; echo 'logged in as a@b.c' >&2"
    )
    _script(
        tmp_path / "t",
        "claude",
        f'{noise}\ncase "$1" in --version) echo 2.1.3;; --help) echo "  auth  x";; auth) exit 1;; esac',
    )
    _script(tmp_path / "t", "codex", f"{noise}\ncase $1 in --version) echo 0.1.0;; esac")
    _script(
        tmp_path / "t",
        "bd",
        f'{noise}\ncase "$1" in version) echo "bd version 1.3.1";; list) echo "[]";; esac',
    )
    ctx = _tool_ctx(
        workspace, tmp_path, monkeypatch, {"c": (["claude"], None), "x": (["codex"], None)}
    )
    lines = _lines(ctx, "tool") + _lines(ctx, "bd") + _lines(ctx, "beads-db")
    text = " ".join(f"{x.message} {x.hint}" for x in lines)
    for secret in ("SECRET-MARK", "\x1b", "52;c", "a@b.c", "logged in as"):
        assert secret not in text


def test_req120_g_bd_is_only_called_with_list(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws, ctx = _ctx(workspace)
    for name in ("bd", "openspec", "beads-db", "tool"):
        _lines(ctx, name)
    calls = [json.loads(x)["argv"] for x in log.read_text().splitlines()]
    assert calls and all(c[0] == "list" for c in calls)


def _machine_lines(ctx):
    return list(doctor.run(ctx, only=["machine-settings"]))


def test_req262_doctor_invalid_file(workspace, monkeypatch, tmp_path):
    ws, ctx = _ctx(workspace)
    path = tmp_path / "machine.toml"
    path.write_text(
        '[schedule.windows.a]\ndays = ["mon"]\nfrom = "08:00"\nto = "09:00"\nprofile = "p"\n'
        "[profiles.p]\nnice = 25\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    files = lambda: sorted(p for p in ws.sys.rglob("*") if p.is_file() and ".git" not in p.parts)  # noqa: E731
    before = [(p, p.read_bytes()) for p in files()]
    (line,) = _machine_lines(ctx)
    assert line.status == "fail" and "nice" in line.message
    assert [(p, p.read_bytes()) for p in files()] == before


def test_req262_doctor_without_file(workspace, monkeypatch, tmp_path):
    _, ctx = _ctx(workspace)
    path = tmp_path / "absent.toml"
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    monkeypatch.setattr(
        schedule,
        "MACHINE_ID_FILES",
        (tmp_path / "machine-id", tmp_path / "dbus-machine-id"),
    )
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "96897809c8ff")
    (line,) = _machine_lines(ctx)
    assert line.status == "ok"
    assert f"no settings file ({path})" in line.message
    assert "from hostname" in line.message
    assert "96897809c8ff" not in line.message


def test_req337_doctor_host_named(workspace, monkeypatch, tmp_path):
    _, ctx = _ctx(workspace)
    path = tmp_path / "machine.toml"
    path.write_text('[host]\nname = "xeon-vm"\n', encoding="utf-8")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    (line,) = _machine_lines(ctx)
    assert line.status == "ok"
    assert "host xeon-vm (named)" in line.message


@pytest.mark.req("REQ-366")
def test_req366_doctor_warns(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    db = "csaf-toolkit"
    C.__init__()
    C.load(toml)
    ctx = make_context(C)
    assert not [x for x in doctor.run(ctx, only=["decisions-file"]) if x.status == "warn"]
    toml.write_text(
        text.replace(f"[repos.{db}]\n", f'[repos.{db}]\ndecisions_file = "docs/decisions.md"\n', 1),
        encoding="utf-8",
    )
    C.__init__()
    C.load(toml)
    warns = [
        x
        for x in doctor.run(make_context(C), only=["decisions-file"])
        if x.status == "warn" and x.label.endswith(db)
    ]
    assert [w.message for w in warns] == [
        "decisions_file removed (ADR-0074): import it with "
        f"orch decisions import --repo {db} docs/decisions.md and delete the key"
    ]


# --- containers check (REQ-427) ---


@pytest.fixture
def engine_env(tmp_path, monkeypatch):
    from beads_orch.adapters import containers
    from tests.fakes.engine_bin import engine_bin
    from tests.fakes.engine_bin import engine_env as write_engine_env

    bindir = engine_bin(tmp_path)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ORCH_FAKE_ENGINE_STATE", str(tmp_path / "state.json"))
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("ORCH_FAKE_ENGINE_LOG", str(log))
    write_engine_env(
        bindir,
        {"ORCH_FAKE_ENGINE_STATE": str(tmp_path / "state.json"), "ORCH_FAKE_ENGINE_LOG": str(log)},
    )
    containers._cache.clear()
    return log


def _containers_line(tmp_path, table):
    from tests.unit.test_config import write

    general = f"[containers]\n{table}" if table is not None else ""
    C.load(write(tmp_path, general=general))
    (r,) = doctor._containers(make_context(C))
    return r


def test_req427_rootless_engine(tmp_path, engine_env):
    r = _containers_line(tmp_path, 'engine = "podman"')
    assert r.status == "ok" and "rootless-local" in r.message


def test_req427_engine_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    r = _containers_line(tmp_path, 'engine = "podman"')
    assert r.status == "fail" and "podman" in r.message


def test_req427_rootful_with_opt_in(tmp_path, engine_env, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_ROOTFUL", "1")
    r = _containers_line(tmp_path, 'engine = "podman"\nallow_rootful = true')
    assert r.status == "warn"
    assert "agents with the operator's uid can reach a rootful engine (R-181)" in r.message


def test_req427_not_configured(tmp_path, engine_env):
    r = _containers_line(tmp_path, None)
    assert r.status == "ok" and r.message.startswith("skipped")
    assert not engine_env.exists() or engine_env.read_text() == ""


def test_req427_compose_version_failing(tmp_path, engine_env):
    r = _containers_line(tmp_path, 'engine = "podman"\ncompose = ["false"]')
    assert r.status == "fail"


def _info_engine(tmp_path, monkeypatch, body):
    """A `podman` that answers `info` with `body` (a shell snippet) ahead of the fake engine."""
    from beads_orch.adapters import containers

    directory = tmp_path / "hostile-bin"
    directory.mkdir()
    program = directory / "podman"
    program.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")
    containers._cache.clear()


@pytest.mark.parametrize(
    "body",
    [
        "echo 'this is not json'",
        "echo '{}' | sed 's/.*/[]/'",
        "head -c 1048576 /dev/zero | tr '\\0' 'x'",
        "printf '\\033[31mred\\n'",
    ],
    ids=["non-json", "not-an-object", "one-mebibyte-string", "control-bytes"],
)
def test_req427_hostile_info_output_fails_with_a_cut_reason(tmp_path, monkeypatch, body):
    _info_engine(tmp_path, monkeypatch, body)
    r = _containers_line(tmp_path, 'engine = "podman"')
    assert r.status == "fail"
    assert len(r.message) < 300 and "\n" not in r.message and "\x1b" not in r.message


def test_req427_info_empty_object_is_not_rootless(tmp_path, monkeypatch):
    _info_engine(tmp_path, monkeypatch, "echo '{}'")
    r = _containers_line(tmp_path, 'engine = "podman"')
    assert r.status == "fail" and "rootful" in r.message


def test_req427_engine_down_fails(tmp_path, engine_env, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_DOWN", "1")
    r = _containers_line(tmp_path, 'engine = "podman"')
    assert r.status == "fail" and len(r.message) < 300


def test_req427_tcp_without_tls_dir_runs_no_engine(tmp_path, engine_env):
    r = _containers_line(tmp_path, 'engine = "docker"\nendpoint = "tcp://h:2375"')
    assert r.status == "fail" and "tls_dir" in r.message
    assert not engine_env.exists() or engine_env.read_text() == ""


def test_req427_secret_endpoint_with_user_is_not_printed(tmp_path, engine_env, monkeypatch):
    from beads_orch.platform import secrets

    monkeypatch.setenv(secrets.env_name("eng"), "ssh://alice@secret-host")
    table = 'engine = "podman"\nendpoint = { secret = "eng" }'
    r = _containers_line(tmp_path, table)
    assert r.status == "ok" and "remote" in r.message
    text = f"{r.status} {r.message} {r.hint}"
    assert "alice" not in text and "secret-host" not in text


def test_req427_missing_compose_fails_naming_it(tmp_path, engine_env):
    r = _containers_line(tmp_path, 'engine = "podman"\ncompose = ["missing-compose"]')
    assert r.status == "fail" and "missing-compose" in r.message


def test_req427_remote_ssh_engine_is_ok_naming_remote(tmp_path, engine_env):
    r = _containers_line(tmp_path, 'engine = "podman"\nendpoint = "ssh://h"')
    assert r.status == "ok" and "remote" in r.message


@pytest.fixture
def layer_workspace(workspace, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_USER_CONFIG", str(tmp_path / "user.toml"))
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "machine.toml"))
    return workspace(single=True)


def _layer_doctor(ws):
    import sys

    from beads_orch.platform.util import sh

    return sh(
        [sys.executable, "-m", "beads_orch", "doctor", "--only", "config-layers"],
        cwd=ws.sys,
        check=False,
    )


def test_req453_ignored_repo_file(layer_workspace):
    ws = layer_workspace
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text().replace("[repos.app]\n", '[repos.app]\nrepo_config = ".orch/repo.toml"\n')
    )
    repo_file = ws.sys / ".orch" / "repo.toml"
    repo_file.parent.mkdir()
    repo_file.write_text('[general]\ngate_shell = ["sh", "-c"]\n')
    git("add", ".orch/repo.toml", cwd=ws.sys)
    git("commit", "-m", "Add invalid repo configuration", cwd=ws.sys)
    result = _layer_doctor(ws)
    assert result.returncode == 1
    [line] = [line for line in result.stdout.splitlines() if "repo.app:" in line]
    assert "fail" in line and "general.gate_shell" in line and "ignored:" in line
    assert "app@develop:.orch/repo.toml" in line


@pytest.mark.parametrize("table", ["schedule", "profiles", "host"])
def test_req453_machine_table_in_orch_toml(layer_workspace, table):
    ws = layer_workspace
    with (ws.sys / "orch.toml").open("a") as f:
        f.write(f"\n[{table}]\n")
    C.load(ws.sys / "orch.toml")
    [warn] = [line for line in _lines(make_context(C), "config-layers") if line.status == "warn"]
    assert f"[{table}] belongs in machine.toml" in warn.message
    assert "machine.toml" in warn.hint


def test_req453_all_layers_fine(layer_workspace, tmp_path):
    ws = layer_workspace
    (tmp_path / "machine.toml").write_text("[host]\n")
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text().replace("[repos.app]\n", '[repos.app]\nrepo_config = ".orch/repo.toml"\n')
    )
    repo_file = ws.sys / ".orch" / "repo.toml"
    repo_file.parent.mkdir()
    repo_file.write_text('test_command = "true"\n')
    git("add", ".orch/repo.toml", cwd=ws.sys)
    git("commit", "-m", "Add repo configuration", cwd=ws.sys)
    C.load(path)
    lines = _lines(make_context(C), "config-layers")
    assert [line.status for line in lines] == ["ok"] * 6
    assert [line.message.split(":", 1)[0] for line in lines] == [
        "orch",
        "team",
        "user",
        "machine",
        "workspace",
        "repo.app",
    ]
    assert lines[2].message == f"user: {tmp_path / 'user.toml'}: absent"
    assert lines[-1].message == "repo.app: app@develop:.orch/repo.toml: loaded"


def test_req448_unknown_table_in_machine_toml(layer_workspace, tmp_path):
    (tmp_path / "machine.toml").write_text("[misc]\nvalue = 1\n")
    C.load(layer_workspace.sys / "orch.toml")
    [warn] = [line for line in _lines(make_context(C), "config-layers") if line.status == "warn"]
    assert warn.message == f"{tmp_path / 'machine.toml'}: [misc]: unknown table, ignored"
    assert "machine.toml" in warn.hint


# --- review-requests (REQ-468) ---------------------------------------------------------------


def _review_ctx(workspace, tmp_path, monkeypatch, api_url, *, approvers='["alice"]', remote=True):
    import subprocess

    ws = workspace()
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + '\n[repos.csaf-toolkit.review_requests]\nprovider = "github"\nproject = "acme/app"\n'
        f'api_url = "{api_url}"\ntoken = {{ secret = "gh-token" }}\napprovers = {approvers}\n',
        encoding="utf-8",
    )
    C.load(toml)
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    if remote:
        subprocess.run(
            ["git", "remote", "add", "origin", str(bare)],
            cwd=doctor.repo_path("csaf-toolkit"),
            check=True,
        )
    return make_context(C)


def _review(ctx, live=False):
    return [
        x
        for x in doctor.run(ctx, only=["review-requests"], live=live)
        if x.label == "review-requests:csaf-toolkit"
    ]


def test_req468_not_configured(workspace, monkeypatch):
    ws, ctx = _ctx(workspace)

    def boom(*a, **k):
        raise AssertionError("no git or provider call")

    monkeypatch.setattr(doctor, "git", boom)
    monkeypatch.setattr(doctor, "sh", boom)
    lines = doctor.run(ctx, only=["review-requests"], live=True)
    assert lines and all(x.status == "ok" and "skipped" in x.message for x in lines)


def test_req468_token_missing(workspace, tmp_path, monkeypatch):
    monkeypatch.delenv("ORCH_SECRET_GH_TOKEN", raising=False)
    ctx = _review_ctx(workspace, tmp_path, monkeypatch, "http://127.0.0.1:9")
    (x,) = _review(ctx)
    assert x.status == "fail"
    assert "gh-token" in x.message and "ORCH_SECRET_GH_TOKEN" in x.message


def test_req468_no_push_access(workspace, tmp_path, monkeypatch):
    from tests.fakes.review_host import ReviewHost

    monkeypatch.setenv("ORCH_SECRET_GH_TOKEN", "s3cret-value")
    with ReviewHost("github") as host:
        host.set_permission(False)
        ctx = _review_ctx(workspace, tmp_path, monkeypatch, host.url)
        lines = _review(ctx, live=True)
    assert [x.status for x in lines] == ["ok", "fail"]
    assert "acme/app" in lines[1].message
    assert all("s3cret-value" not in x.message + x.hint for x in lines)


def test_req468_live_checks_off_by_default(workspace, tmp_path, monkeypatch):
    from tests.fakes.review_host import ReviewHost

    monkeypatch.setenv("ORCH_SECRET_GH_TOKEN", "x")
    with ReviewHost("github") as host:
        ctx = _review_ctx(workspace, tmp_path, monkeypatch, host.url)
        (x,) = _review(ctx)
        assert (x.status, host.requests) == ("ok", [])
        live = _review(ctx, live=True)
        assert [y.status for y in live] == ["ok", "ok"] and host.requests


def test_req468_empty_approvers_warn(workspace, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_SECRET_GH_TOKEN", "x")
    ctx = _review_ctx(workspace, tmp_path, monkeypatch, "http://127.0.0.1:9", approvers="[]")
    (x,) = _review(ctx)
    assert x.status == "warn" and "orch approve" in x.hint


def test_req468_missing_remote_fails(workspace, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_SECRET_GH_TOKEN", "x")
    ctx = _review_ctx(workspace, tmp_path, monkeypatch, "http://127.0.0.1:9", remote=False)
    (x,) = _review(ctx)
    assert x.status == "fail" and "origin" in x.message
