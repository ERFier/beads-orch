"""Gate data files (ADR-0028 Decision 2): ORCH_GATE_SCOPE and the changed-paths file."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
from pathlib import Path

import pytest

from beads_orch import gitops
from beads_orch.gitops import C


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("one\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-qm", "init")
    g(repo, "checkout", "-q", "-b", "feature/t")
    (repo / "a.py").write_text("a\n")
    (repo / "$(touch pwned).py").write_text("b\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-qm", "ticket")
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    monkeypatch.delenv("ORCH_GATE_CHANGED", raising=False)
    monkeypatch.delenv("ORCH_GATE_SCOPE", raising=False)
    return repo


COPY = (
    'echo "$ORCH_GATE_SCOPE" > {d}/scope; '
    'echo "$ORCH_GATE_CHANGED" > {d}/path; '
    'if [ -n "$ORCH_GATE_CHANGED" ]; then cp "$ORCH_GATE_CHANGED" {d}/changed; '
    'stat -c %a "$ORCH_GATE_CHANGED" > {d}/mode; fi'
)


def setup_cmd(env, tmp_path, **cfg):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    C.repos["db"].update(test_command=COPY.format(d=out), **cfg)
    return out


def merge_gate(env, base="develop", **kw):
    return gitops.run_gate("db", {"id": "t1"}, str(env), merge=True, changed_base=base, **kw)


def test_changed_paths_are_file_content_only(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    assert merge_gate(env) == (True, "", "code")
    assert (out / "changed").read_bytes() == b"$(touch pwned).py\0a.py\0"
    assert (out / "scope").read_text().strip() == "full"
    assert not (env / "pwned").exists()
    path = (out / "path").read_text().strip()
    assert Path(path).parent == Path(tempfile.gettempdir())
    assert (out / "mode").read_text().strip() == "600"
    assert not os.path.exists(path)


def test_missing_ref_and_none_write_star(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    assert merge_gate(env, base="refs/heads/nope")[0]
    assert (out / "changed").read_bytes() == b"*\0"
    (out / "changed").unlink()
    assert merge_gate(env, base=None)[0]
    assert (out / "changed").read_bytes() == b"*\0"


def test_diff_oserror_writes_star(env, monkeypatch):
    def boom(*a, **k):
        raise OSError("no git")

    monkeypatch.setattr(gitops, "sh", boom)
    f = gitops.gate_files(str(env), "full", changed=True, changed_base="develop", report=False)
    try:
        assert Path(f.changed).read_bytes() == b"*\0"
    finally:
        gitops.remove_gate_files(f)


def test_release_gate_empty_file_and_scope_full(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    ok, why, _ = gitops.release_gate("db", env)
    assert (ok, why) == (True, "")
    assert (out / "changed").read_bytes() == b""
    assert (out / "scope").read_text().strip() == "full"
    assert not os.path.exists((out / "path").read_text().strip())


def test_attempt_gate_scope_only(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    assert gitops.run_gate("db", {"id": "t1"}, str(env))[0]
    assert (out / "scope").read_text().strip() == "attempt"
    assert (out / "path").read_text().strip() == ""
    assert not (out / "changed").exists()


def test_probe_and_run_command_get_no_gate_variables(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    gitops.probe_gate("db", str(env), C.repos["db"]["test_command"], 30)
    assert (out / "scope").read_text().strip() == ""
    assert not (out / "changed").exists()
    gitops.run_command("db", env, C.repos["db"]["test_command"], 30)
    assert (out / "scope").read_text().strip() == ""
    assert not (out / "changed").exists()


def test_rerun_gets_same_file_and_removed_after_failure(env, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    C.repos["db"].update(
        test_command=f'echo "$ORCH_GATE_CHANGED" >> {out}/paths; exit 1',
        gate_rerun=f'echo "$ORCH_GATE_CHANGED" >> {out}/paths; cp "$ORCH_GATE_CHANGED" {out}/c',
    )
    ok, _, _ = merge_gate(env)
    first, second = (out / "paths").read_text().split()
    assert ok and first == second
    assert (out / "c").read_bytes() == b"$(touch pwned).py\0a.py\0"
    assert not os.path.exists(first)


def test_failure_timeout_and_raising_shell_remove_file(env, tmp_path, monkeypatch):
    seen = tmp_path / "seen"
    C.repos["db"]["test_command"] = f'echo "$ORCH_GATE_CHANGED" > {seen}; exit 1'
    assert not merge_gate(env)[0]
    assert not os.path.exists(seen.read_text().strip())
    C.repos["db"]["test_command"] = f'echo "$ORCH_GATE_CHANGED" > {seen}; sleep 30'
    C.general["timeout_s"] = 1
    assert not merge_gate(env)[0]
    assert not os.path.exists(seen.read_text().strip())
    made = []
    real = gitops.gate_files

    def spy(*a, **k):
        f = real(*a, **k)
        made.append(f.changed)
        return f

    def raising(*a, **k):
        raise RuntimeError("shell gone")

    monkeypatch.setattr(gitops, "gate_files", spy)
    monkeypatch.setattr(gitops, "_gate_once", raising)
    with pytest.raises(RuntimeError):
        merge_gate(env)
    assert made and not os.path.exists(made[0])


def test_mkstemp_oserror_is_env_result_without_gate_process(env, tmp_path, monkeypatch):
    ran = tmp_path / "ran"
    C.repos["db"]["test_command"] = f"touch {ran}"

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(tempfile, "mkstemp", boom)
    ok, why, kind = merge_gate(env)
    assert (ok, kind) == (False, "env")
    assert why == "gate data files not created: disk full"
    assert not ran.exists()
    assert gitops.release_gate("db", env) == (
        False,
        "release gate data files not created: disk full",
        "",
    )


def test_report_dir_created_and_removed_and_failed_removal_logged(env, monkeypatch):
    f = gitops.gate_files(str(env), "full", changed=True, changed_base="", report=True)
    assert Path(f.report).is_dir() and f.env["ORCH_GATE_REPORT"] == f.report
    assert stat.S_IMODE(os.stat(f.changed).st_mode) == 0o600
    gitops.remove_gate_files(f)
    assert not os.path.exists(f.report) and not os.path.exists(f.changed)
    logged = []
    monkeypatch.setattr(gitops, "log", logged.append)
    monkeypatch.setattr(Path, "unlink", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    monkeypatch.setattr(
        gitops.shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(OSError("y"))
    )
    gitops.remove_gate_files(f)
    assert logged == [
        "gate changed-paths file not removed: x",
        "gate report directory not removed: y",
    ]


def test_report_mkdtemp_failure_removes_changed_file(env, monkeypatch):
    made = []
    real = tempfile.mkstemp

    def spy(*a, **k):
        fd, p = real(*a, **k)
        made.append(p)
        return fd, p

    monkeypatch.setattr(tempfile, "mkstemp", spy)
    monkeypatch.setattr(
        tempfile, "mkdtemp", lambda *a, **k: (_ for _ in ()).throw(OSError("nodir"))
    )
    with pytest.raises(OSError):
        gitops.gate_files(str(env), "full", changed=True, changed_base="", report=True)
    assert made and not os.path.exists(made[0])
