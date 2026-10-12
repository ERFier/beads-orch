"""REQ-46..REQ-48: gate fingerprint, skip only on an exact match, record after an own green run.

Unit cases call `gitops.gate_fingerprint`, `gitops.gate_tree` and `gitops.run_gate(..., st=...)`
on a temporary git repo; flow cases run the real `orch` against the fakes with a gate that
appends a line to a counter file (outside the worktree) per run.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from beads_orch import gitops
from beads_orch.config import C


def _git(path, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "r"
    p.mkdir()
    _git(p, "init", "-q")
    (p / "a.txt").write_text("a\n")
    _git(p, "add", "a.txt")
    _git(p, "commit", "-qm", "init")
    return p


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


def _issue(cmd="true"):
    return {"id": "t-1", "description": f"TEST: {cmd}"}


def _spy(monkeypatch):
    """Count gate-shell runs (the only `bash` subprocesses)."""
    calls = []
    real = gitops.sh

    def spy(cmd, **kw):
        if cmd[0] == "bash":
            calls.append(cmd)
        return real(cmd, **kw)

    monkeypatch.setattr(gitops, "sh", spy)
    return calls


# ------------------------------------------------------------------ REQ-46 (a), (b)


def test_req46_a_every_element_changes_the_fingerprint(cfg, monkeypatch):
    base = gitops.gate_fingerprint("s", "c")
    assert base == gitops.gate_fingerprint("s", "c")
    assert base != gitops.gate_fingerprint("s2", "c")
    assert base != gitops.gate_fingerprint("s", "c2")
    for shell in (["sh", "-lc"], ["bash", "-c"], ["bash", "-lc", "-x"], ["zsh", "-lc"]):
        monkeypatch.setattr(C, "gate_shell", shell)
        assert gitops.gate_fingerprint("s", "c") != base, shell


def test_req46_b_split_point_and_shell_arity_matter(cfg, monkeypatch):
    assert gitops.gate_fingerprint("a", "b c") != gitops.gate_fingerprint("a b", "c")
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"])
    two = gitops.gate_fingerprint("", "x")
    monkeypatch.setattr(C, "gate_shell", ["bash -lc"])
    assert gitops.gate_fingerprint("", "x") != two


# ------------------------------------------------------------------ flow helpers

e2e = pytest.mark.e2e


def _set_toolkit_keys(ws, keys):
    path = ws.root / "sys" / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            "require_approval = true\n" + keys,
        ),
        encoding="utf-8",
    )


def _docs_ticket(ws, test_line):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"TEST: {test_line}",
        "-p",
        "1",
    )["id"]


def _state_ticket(ws, tid):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text()).get("tickets", {}).get(f"csaf-toolkit:{tid}")


def _setup(ws, tmp_path, extra=""):
    """A ticket at ready-to-merge whose merge gate counts its runs (the attempt gate is `true`)."""
    counter = tmp_path / "gate-count"
    _set_toolkit_keys(ws, f'test_command = "echo run >> {counter}"\n{extra}')
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    return tid, counter


def _runs(counter):
    return len(counter.read_text().splitlines()) if counter.exists() else 0


def _hold(ws, tid):
    """Approve while the main checkout is dirty: the merge gate runs, the merge is refused."""
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "README").write_text("dirty\n")
    assert "checkout" in ws.orch("approve", tid)


def _clean(ws):
    subprocess.run(["git", "checkout", "--", "README"], cwd=ws.root / "csaf-toolkit", check=True)


def _worktree(ws, tid):
    out = _git(ws.root / "csaf-toolkit", "worktree", "list", "--porcelain")
    paths = [
        ln.split(" ", 1)[1] for ln in out.splitlines() if ln.startswith("worktree ") and tid in ln
    ]
    assert paths
    return Path(paths[0])


def _edit_state(ws, tid, fn):
    f = ws.sys / ".orchestra" / "state.json"
    data = json.loads(f.read_text())
    fn(data["tickets"][f"csaf-toolkit:{tid}"])
    f.write_text(json.dumps(data))


# ------------------------------------------------------------------ REQ-46 (c)


@e2e
def test_req46_c_gate_setup_change_reruns_gate(workspace, tmp_path):
    ws = workspace()
    tid, counter = _setup(ws, tmp_path)
    _hold(ws, tid)
    _clean(ws)
    assert _runs(counter) == 1
    cfg = ws.root / "sys" / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace(
            "require_approval = true\n", 'require_approval = true\ngate_setup = "true"\n', 1
        ),
        encoding="utf-8",
    )
    ws.orch("approve", tid)
    assert _runs(counter) == 2


# ------------------------------------------------------------------ REQ-47 (a)-(g)


@e2e
def test_req47_a_dirty_main_then_clean_skips_merge_gate(workspace, tmp_path):
    ws = workspace()
    tid, counter = _setup(ws, tmp_path)
    _hold(ws, tid)
    assert _runs(counter) == 1
    first = _state_ticket(ws, tid)["gate_ok"]["commit"]
    assert len(first) == 40
    _clean(ws)
    out = ws.orch("approve", tid)
    assert _runs(counter) == 1
    assert f"gate skipped, passed on {first} with the same tree and command" in out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


@e2e
def test_req47_b_base_commit_between_approves_runs_gate(workspace, tmp_path):
    ws = workspace()
    tid, counter = _setup(ws, tmp_path)
    _hold(ws, tid)
    _clean(ws)
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "other.txt").write_text("new\n")
    _git(toolkit, "add", "other.txt")
    _git(toolkit, "commit", "-qm", "base")
    ws.orch("approve", tid)
    assert _runs(counter) == 2


@e2e
def test_req47_c_switch_off_runs_both_gates(workspace, tmp_path):
    ws = workspace()
    counter = tmp_path / "gate-count"
    _set_toolkit_keys(ws, f'test_command = "echo run >> {counter}"\nreuse_gate_results = false')
    tid = _docs_ticket(ws, f"echo run >> {counter}")
    ws.orch("run", "--once")  # attempt gate: same command, same tree
    assert _runs(counter) == 1
    ws.orch("approve", tid)
    assert _runs(counter) == 2
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


BAD_RECORDS = [
    pytest.param(None, id="absent"),
    pytest.param("x", id="string"),
    pytest.param({"tree": "t", "commit": "c"}, id="no-fingerprint"),
    pytest.param({"tree": 7, "fingerprint": 7}, id="tree-int"),
]


@e2e
@pytest.mark.parametrize("bad", BAD_RECORDS)
def test_req47_d_unusable_record_runs_gate_without_error(workspace, tmp_path, bad):
    ws = workspace()
    tid, counter = _setup(ws, tmp_path)
    _hold(ws, tid)
    _clean(ws)

    def damage(t):
        if bad is None:
            t.pop("gate_ok", None)
        else:
            t["gate_ok"] = bad

    _edit_state(ws, tid, damage)
    out = ws.orch("approve", tid)
    assert "Traceback" not in out
    assert _runs(counter) == 2
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


def test_req47_d_gate_ok_dict_tree_int_unit(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    for bad in (None, "x", {"tree": "t"}, {"fingerprint": "f"}, {"tree": 7, "fingerprint": 7}):
        st = {} if bad is None else {"gate_ok": bad}
        assert gitops.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 5


def test_req47_e_tree_failure_runs_gate_and_writes_no_record(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    st: dict = {}
    assert gitops.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1 and "gate_ok" in st
    # a failing `git` makes gate_tree return None: no skip despite the record, no new record
    real = gitops.sh

    def broken(cmd, **kw):
        if cmd[0] == "git":
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return real(cmd, **kw)

    monkeypatch.setattr(gitops, "sh", broken)
    assert gitops.gate_tree(str(repo)) is None
    st2 = {"gate_ok": dict(st["gate_ok"])}
    before = json.dumps(st2["gate_ok"], sort_keys=True)
    assert gitops.run_gate("db", _issue(), str(repo), st=st2)[0] is True
    assert len(calls) == 2
    assert json.dumps(st2["gate_ok"], sort_keys=True) == before  # last_gate is separate
    st3: dict = {}
    gitops.run_gate("db", _issue(), str(repo), st=st3)
    assert "gate_ok" not in st3


def test_req47_f_untracked_runs_ignored_skips(repo, cfg, monkeypatch):
    (repo / ".gitignore").write_text("ignored.tmp\n")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-qm", "ignore")
    calls = _spy(monkeypatch)
    st: dict = {}
    gitops.run_gate("db", _issue(), str(repo), st=st)
    assert len(calls) == 1
    (repo / "ignored.tmp").write_text("x\n")  # ignored: tree unchanged → skipped (R-34)
    gitops.run_gate("db", _issue(), str(repo), st=st)
    assert len(calls) == 1
    (repo / "new.txt").write_text("x\n")  # untracked, not ignored → runs
    gitops.run_gate("db", _issue(), str(repo), st=st)
    assert len(calls) == 2


def test_req47_g_merge_with_untracked_file_runs_and_records_nothing(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    st: dict = {}
    (repo / "dirty.txt").write_text("d\n")
    assert gitops.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert "gate_ok" not in st
    # even with a matching attempt record (tree incl. the untracked file) the merge gate runs
    gitops.run_gate("db", _issue(), str(repo), st=st)
    assert "gate_ok" in st and len(calls) == 2
    assert gitops.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert len(calls) == 3


# ------------------------------------------------------------------ REQ-48 (b)-(d)


def test_req48_b_failing_run_on_other_tree_keeps_record_byte_identical(repo, cfg):
    st: dict = {}
    assert gitops.run_gate("db", _issue(), str(repo), st=st)[0] is True
    before = json.dumps(st["gate_ok"], sort_keys=True)
    assert st["gate_ok"]["tree"]
    (repo / "b.txt").write_text("b\n")
    assert gitops.run_gate("db", _issue("false"), str(repo), st=st)[0] is False
    assert json.dumps(st["gate_ok"], sort_keys=True) == before
    assert st["last_gate"]["passed"] is False  # the attempt outcome is recorded separately


def test_req48_c_timeout_writes_no_record(repo, cfg, monkeypatch):
    monkeypatch.setattr(C, "general", {"timeout_s": 1})
    st: dict = {}
    ok, why, kind = gitops.run_gate("db", _issue("sleep 5"), str(repo), st=st)
    assert not ok and "timed out" in why and kind == "code"
    assert "gate_ok" not in st


def test_req48_c_setup_failure_writes_no_record(repo, cfg):
    cfg["gate_setup"] = "false"
    st: dict = {}
    ok, why, kind = gitops.run_gate("db", _issue("true"), str(repo), st=st)
    assert not ok and kind == "env" and "gate setup failed" in why
    assert "gate_ok" not in st


def test_req48_d_gate_that_writes_untracked_file_writes_no_record(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    st: dict = {}
    assert gitops.run_gate("db", _issue("touch artefact.txt"), str(repo), st=st)[0] is True
    assert "gate_ok" not in st
    # merge gate over a worktree with that artefact still runs
    gitops.run_gate("db", _issue("true"), str(repo), merge=True, st=st)
    assert len(calls) == 2 and "gate_ok" not in st
    assert os.path.exists(repo / "artefact.txt")
