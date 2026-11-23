"""Gate data files (ADR-0028 Decision 2): ORCH_GATE_SCOPE and the changed-paths file."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
from pathlib import Path

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.app.gitops import C
from beads_orch.platform import util

pytestmark = pytest.mark.component("gate")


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
    monkeypatch.setattr(C, "tmp_root", tmp_path / "ws-tmp", raising=False)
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
    return gates.run_gate("db", {"id": "t1"}, str(env), merge=True, changed_base=base, **kw)


@pytest.mark.req("REQ-170")
def test_changed_paths_are_file_content_only(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    assert merge_gate(env) == (True, "", "code")
    assert (out / "changed").read_bytes() == b"$(touch pwned).py\0a.py\0"
    assert (out / "scope").read_text().strip() == "full"
    assert not (env / "pwned").exists()
    path = (out / "path").read_text().strip()
    # ADR-0042: in the gate's own per-run dir under temp_root, removed with it.
    assert Path(path).parent.parent == C.tmp_root
    assert Path(path).parent.name.startswith("files-")
    assert (out / "mode").read_text().strip() == "600"
    assert not os.path.exists(path)
    assert list(C.tmp_root.iterdir()) == []


@pytest.mark.req("REQ-170")
def test_missing_ref_and_none_write_star(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    assert merge_gate(env, base="refs/heads/nope")[0]
    assert (out / "changed").read_bytes() == b"*\0"
    (out / "changed").unlink()
    assert merge_gate(env, base=None)[0]
    assert (out / "changed").read_bytes() == b"*\0"


@pytest.mark.req("REQ-170")
def test_diff_oserror_writes_star(env, monkeypatch):
    def boom(*a, **k):
        raise OSError("no git")

    monkeypatch.setattr(gate_adapter, "sh", boom)
    f = gate_adapter.gate_files(
        str(env), "full", changed=True, changed_base="develop", report=False
    )
    try:
        assert Path(f.changed).read_bytes() == b"*\0"
    finally:
        gate_adapter.remove_gate_files(f)


@pytest.mark.req("REQ-170")
def test_release_gate_empty_file_and_scope_full(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    ok, why, _ = gates.release_gate("db", env)
    assert (ok, why) == (True, "")
    assert (out / "changed").read_bytes() == b""
    assert (out / "scope").read_text().strip() == "full"
    assert not os.path.exists((out / "path").read_text().strip())


def attempt_gate(env, base="refs/heads/develop", **kw):
    return gates.run_gate("db", {"id": "t1"}, str(env), changed_base=base, **kw)


@pytest.mark.req("REQ-170")
def test_attempt_gate_gets_changed_paths_without_report(env, tmp_path):
    g(env, "branch", "feature/x", "develop")
    (env / "$(touch pwned).py").unlink()
    g(env, "add", "-A")
    g(env, "commit", "-qm", "only a")
    out = setup_cmd(env, tmp_path)
    C.repos["db"]["test_command"] = (
        COPY.format(d=out) + f"; env | grep -c ORCH_GATE_REPORT > {out}/report; true"
    )
    assert attempt_gate(env, "refs/heads/feature/x")[0]
    assert (out / "scope").read_text().strip() == "attempt"
    assert (out / "changed").read_bytes() == b"a.py\0"
    assert (out / "report").read_text().strip() == "0"
    assert not os.path.exists((out / "path").read_text().strip())


@pytest.mark.req("REQ-170")
def test_attempt_gate_file_removed_after_failure(env, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    C.repos["db"]["test_command"] = COPY.format(d=out) + "; exit 1"
    assert not attempt_gate(env)[0]
    assert (out / "changed").exists()
    assert not os.path.exists((out / "path").read_text().strip())


@pytest.mark.req("REQ-170")
def test_attempt_gate_missing_target_or_none_writes_star(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    for base in ("refs/heads/missing", None):
        assert attempt_gate(env, base)[0]
        assert (out / "changed").read_bytes() == b"*\0"


@pytest.mark.req("REQ-170")
def test_attempt_gate_diffs_two_trees_merge_gate_from_merge_base(env, tmp_path):
    g(env, "checkout", "-q", "develop")
    g(env, "checkout", "-q", "-b", "feature/x")
    (env / "src").mkdir()
    (env / "src" / "b.py").write_text("b\n")
    g(env, "add", "-A")
    g(env, "commit", "-qm", "target moved")
    g(env, "checkout", "-q", "feature/t")
    out = setup_cmd(env, tmp_path)
    assert attempt_gate(env, "refs/heads/feature/x")[0]
    assert sorted((out / "changed").read_bytes().decode().split("\0")[:-1]) == [
        "$(touch pwned).py",
        "a.py",
        "src/b.py",
    ]
    assert merge_gate(env, "refs/heads/feature/x")[0]
    assert sorted((out / "changed").read_bytes().decode().split("\0")[:-1]) == [
        "$(touch pwned).py",
        "a.py",
    ]
    assert not (env / "pwned").exists()


@pytest.mark.req("REQ-170")
def test_probe_and_run_command_get_no_gate_variables(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    gate_adapter.probe_gate("db", str(env), C.repos["db"]["test_command"], 30)
    assert (out / "scope").read_text().strip() == ""
    assert not (out / "changed").exists()
    gate_adapter.run_command("db", env, C.repos["db"]["test_command"], 30)
    assert (out / "scope").read_text().strip() == ""
    assert not (out / "changed").exists()


@pytest.mark.req("REQ-170")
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


@pytest.mark.req("REQ-170")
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
    real = gate_adapter.gate_files

    def spy(*a, **k):
        f = real(*a, **k)
        made.append(f.changed)
        return f

    def raising(*a, **k):
        raise RuntimeError("shell gone")

    monkeypatch.setattr(gate_adapter, "gate_files", spy)
    monkeypatch.setattr(gate_adapter, "stage_run", raising)
    with pytest.raises(RuntimeError):
        merge_gate(env)
    assert made and not os.path.exists(made[0])


@pytest.mark.req("REQ-170")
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
    assert gates.release_gate("db", env) == (
        False,
        "release gate data files not created: disk full",
        "",
    )


@pytest.mark.req("REQ-170")
def test_report_dir_created_and_removed_and_failed_removal_logged(env, monkeypatch):
    f = gate_adapter.gate_files(str(env), "full", changed=True, changed_base="", report=True)
    assert Path(f.report).is_dir() and f.env["ORCH_GATE_REPORT"] == f.report
    assert stat.S_IMODE(os.stat(f.changed).st_mode) == 0o600
    gate_adapter.remove_gate_files(f)
    assert not os.path.exists(f.report) and not os.path.exists(f.changed)
    logged = []
    monkeypatch.setattr(gate_adapter, "log", logged.append)
    monkeypatch.setattr(Path, "unlink", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    monkeypatch.setattr(
        gate_adapter.shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(OSError("y"))
    )
    gate_adapter.remove_gate_files(f)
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
        gate_adapter.gate_files(str(env), "full", changed=True, changed_base="", report=True)
    assert made and not os.path.exists(made[0])


HOSTILE = [
    "$(touch pwned).py",
    "`id`.py",
    "a;b.py",
    "-rf.py",
    "--rootdir=x.py",
    "sp ace.py",
    "nl\nname.py",
]


@pytest.mark.req("REQ-170")
def test_req170_a_diff_argv_is_the_fixed_list(env, tmp_path, monkeypatch):
    setup_cmd(env, tmp_path)
    calls = []
    real = gate_adapter.sh

    def spy(cmd, *a, **k):
        calls.append(list(cmd))
        return real(cmd, *a, **k)

    monkeypatch.setattr(gate_adapter, "sh", spy)
    assert merge_gate(env, base="refs/heads/develop")[0]
    diffs = [c for c in calls if c[:2] == ["git", "diff"]]
    assert diffs == [
        [
            "git",
            "diff",
            "--name-only",
            "-z",
            "--no-renames",
            "--no-ext-diff",
            "--end-of-options",
            "refs/heads/develop...HEAD",
            "--",
        ]
    ]


@pytest.mark.req("REQ-170")
def test_req170_b_hostile_names_are_only_file_bytes(env, tmp_path):
    for n in HOSTILE:
        (env / n).write_text("x\n")
    g(env, "add", "-A")
    g(env, "commit", "-qm", "hostile")
    out = setup_cmd(env, tmp_path)
    assert merge_gate(env)[0]
    names = sorted({*HOSTILE, "a.py"})
    got = (out / "changed").read_bytes()
    assert got.endswith(b"\0") and sorted(got.decode().split("\0")[:-1]) == names
    assert sorted(got.split(b"\0")[:-1]) == sorted(n.encode() for n in names)
    assert not (env / "pwned").exists() and not (tmp_path / "pwned").exists()
    assert not list(tmp_path.glob("**/pwned"))


@pytest.mark.req("REQ-170")
def test_req170_c_missing_ref_star_and_release_empty(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    assert merge_gate(env, base="refs/heads/missing")[0]
    assert (out / "changed").read_bytes() == b"*\0"
    assert gates.release_gate("db", env)[0]
    assert (out / "changed").read_bytes() == b""


@pytest.mark.req("REQ-170")
def test_req170_d_file_location_and_mode(env, tmp_path):
    f = gate_adapter.gate_files(
        str(env), "full", changed=True, changed_base="develop", report=False
    )
    try:
        p = Path(f.changed)
        assert p.parent.parent == C.tmp_root and p.parent.name.startswith("files-")
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
        wt = env.resolve()
        assert wt not in p.resolve().parents
    finally:
        gate_adapter.remove_gate_files(f)
    assert not os.path.exists(f.changed)
    assert list(C.tmp_root.iterdir()) == []


@pytest.mark.req("REQ-170")
def test_req170_e_gate_shell_argv_same_with_and_without_file(env, tmp_path, monkeypatch):
    setup_cmd(env, tmp_path)
    cmd = C.repos["db"]["test_command"]
    calls = []
    real = util.sh

    def spy(c, *a, **k):
        if list(c[: len(C.gate_shell)]) == list(C.gate_shell):
            calls.append((list(c), k.get("extra_env")))
        return real(c, *a, **k)

    monkeypatch.setattr(util, "sh", spy)
    assert attempt_gate(env)[0]  # attempt: with file too
    assert merge_gate(env)[0]  # merge: with file
    (a, ea), (m, em) = calls
    assert a == m == [*C.gate_shell, cmd]
    assert "ORCH_GATE_CHANGED" in ea and "ORCH_GATE_CHANGED" in em
    for name in ("pwned", "a.py"):
        assert not any(name in part for part in m)


@pytest.mark.req("REQ-170")
def test_req170_f_removed_after_pass(env, tmp_path):
    out = setup_cmd(env, tmp_path)
    assert merge_gate(env)[0]
    assert not os.path.exists((out / "path").read_text().strip())


@pytest.mark.req("REQ-170")
def test_req170_g_pipeline_command_step_gets_no_gate_variable(env, tmp_path, monkeypatch):
    from beads_orch.app.pipeline import human as app_pipeline_human

    assert app_pipeline_human.run_command is gate_adapter.run_command
    seen = []
    real = util.sh

    def spy(c, *a, **k):
        seen.append(k.get("extra_env"))
        return real(c, *a, **k)

    monkeypatch.setattr(util, "sh", spy)
    gate_adapter.run_command("db", env, "true", 30)
    # ORCH_GATE_PHASES is offered to every local gate run (REQ-533); the files are not
    names = {k for e in seen if e for k in e if k.startswith("ORCH_GATE_")}
    assert seen and names <= {"ORCH_GATE_PHASES"}


@pytest.mark.req("REQ-692")
def test_req692_computed_paths_reach_the_data_file(env, tmp_path):
    """With a rule the plan's paths are computed and written; without, the diff is."""
    out = setup_cmd(env, tmp_path)
    rule = {"name": "py", "paths": ["**/*.py"], "command": C.repos["db"]["test_command"]}
    C.repos["db"]["gate_rules"] = [rule]
    assert merge_gate(env)[0]
    assert (out / "changed").read_bytes() == b"$(touch pwned).py\0a.py\0"


@pytest.mark.req("REQ-170")
def test_attempt_replay_file_uses_the_ticket_target(env, tmp_path):
    # feature/x holds a.py; the worktree (feature/t) adds b.py on top of it
    g(env, "branch", "feature/x", "feature/t")
    (env / "b.py").write_text("b\n")
    g(env, "add", "-A")
    g(env, "commit", "-qm", "more")
    out = setup_cmd(env, tmp_path)
    seen = []
    for target in ("develop", "feature/x", "missing"):
        replays = gates.replay_gate("db", {"id": "t1"}, env, "attempt", [["shell"]], target=target)
        assert replays is not None
        assert (out / "scope").read_text().strip() == "attempt"
        seen.append((out / "changed").read_bytes())
        assert not os.path.exists((out / "path").read_text().strip())
    assert seen == [b"$(touch pwned).py\0a.py\0b.py\0", b"b.py\0", b"*\0"]
    assert not (env / "pwned").exists()


@pytest.mark.req("REQ-170")
def test_integration_replay_keeps_the_base_branch_with_a_target(env, tmp_path):
    g(env, "branch", "feature/x", "feature/t")
    (env / "b.py").write_text("b\n")
    g(env, "add", "-A")
    g(env, "commit", "-qm", "more")
    out = setup_cmd(env, tmp_path, base_branch="develop")
    assert gates.replay_gate(
        "db", {"id": "t1"}, env, "integration", [["shell"]], target="feature/x"
    )
    assert (out / "scope").read_text().strip() == "integration"
    assert sorted((out / "changed").read_bytes().decode().split("\0")[:-1]) == [
        "$(touch pwned).py",
        "a.py",
        "b.py",
    ]
    assert not (env / "pwned").exists()


INTEGRATION_BRANCH = "feature/$(touch${IFS}pwned);`touch${IFS}pwned`&|>x"


@pytest.mark.req("REQ-170")
def test_attempt_gate_hostile_integration_branch_never_reaches_a_command(
    env, tmp_path, monkeypatch
):
    g(env, "branch", INTEGRATION_BRANCH, "develop")
    out = setup_cmd(env, tmp_path, base_branch="develop")
    gate_calls, diffs = [], []
    real = util.sh

    def spy(c, *a, **k):
        if list(c[: len(C.gate_shell)]) == list(C.gate_shell):
            gate_calls.append(list(c))
        return real(c, *a, **k)

    real_adapter = gate_adapter.sh

    def spy_adapter(c, *a, **k):
        if list(c[:2]) == ["git", "diff"]:
            diffs.append(list(c))
        return real_adapter(c, *a, **k)

    monkeypatch.setattr(util, "sh", spy)
    monkeypatch.setattr(gate_adapter, "sh", spy_adapter)
    replays = gates.replay_gate(
        "db", {"id": "t1"}, env, "attempt", [["shell"]], target=INTEGRATION_BRANCH
    )
    assert replays is not None
    assert gate_calls == [[*C.gate_shell, C.repos["db"]["test_command"]]]
    assert len(diffs) == 1 and any(INTEGRATION_BRANCH in p for p in diffs[0])  # one argument
    assert all("touch" not in p for p in diffs[0] if INTEGRATION_BRANCH not in p)
    changed = (out / "changed").read_bytes()
    assert changed and b"touch" not in changed.replace(b"$(touch pwned).py", b"")
    assert not list(tmp_path.glob("**/pwned")) and not (env / "pwned").exists()
    assert not os.path.exists((out / "path").read_text().strip())


@pytest.mark.req("REQ-170")
def test_attempt_gate_file_is_outside_the_worktree_and_removed_when_the_gate_raises(
    env, tmp_path, monkeypatch
):
    made = []
    real = gate_adapter.gate_files

    def spy(*a, **k):
        f = real(*a, **k)
        p = Path(f.changed)
        made.append((p, p.exists(), env.resolve() not in p.resolve().parents))
        return f

    def raising(*a, **k):
        raise RuntimeError("shell gone")

    monkeypatch.setattr(gate_adapter, "gate_files", spy)
    monkeypatch.setattr(gate_adapter, "stage_run", raising)
    setup_cmd(env, tmp_path)
    with pytest.raises(RuntimeError):
        attempt_gate(env)
    [(p, existed, outside)] = made
    assert existed and outside and not p.exists() and list(C.tmp_root.iterdir()) == []
