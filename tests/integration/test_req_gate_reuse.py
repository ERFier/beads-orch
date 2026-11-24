"""REQ-46..REQ-48: gate fingerprint, skip only on an exact match, record after an own green run.

Unit cases call `gate_policy.fingerprint`, `gate_adapter.gate_tree` and `gates.run_gate(..., st=...)`
on a temporary git repo; flow cases run the real `orch` against the fakes with a gate that
appends a line to a counter file (outside the worktree) per run.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.platform import schedule, util
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("gate")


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
    return {"id": "t-1", "metadata": {"test": cmd}}


def _spy(monkeypatch):
    """Count gate-shell runs (the only `bash` subprocesses)."""
    calls = []
    real = util.sh

    def spy(cmd, **kw):
        if cmd[0] == "bash":
            calls.append(cmd)
        return real(cmd, **kw)

    monkeypatch.setattr(util, "sh", spy)
    return calls


# ------------------------------------------------------------------ REQ-46 (a), (b)


# ------------------------------------------------------------------ flow helpers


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
        "--metadata",
        json.dumps({"test": test_line}),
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
    assert "checkout" in ws.approve_and_run(tid)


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


# ------------------------------------------------------------------ REQ-47 (a)-(g)


BAD_RECORDS = [
    pytest.param(None, id="absent"),
    pytest.param("x", id="string"),
    pytest.param({"tree": "t", "commit": "c"}, id="no-fingerprint"),
    pytest.param({"tree": 7, "fingerprint": 7}, id="tree-int"),
]


def test_req47_d_gate_ok_dict_tree_int_unit(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    for bad in (None, "x", {"tree": "t"}, {"fingerprint": "f"}, {"tree": 7, "fingerprint": 7}):
        st = {} if bad is None else {"gate_ok": bad}
        assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 5


def test_req47_e_tree_failure_runs_gate_and_writes_no_record(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    st: dict = {}
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1 and "gate_ok" in st
    # a failing `git` makes gate_tree return None: no skip despite the record, no new record
    real = gate_adapter.sh

    def broken(cmd, **kw):
        if cmd[0] == "git":
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return real(cmd, **kw)

    monkeypatch.setattr(gate_adapter, "sh", broken)
    assert gate_adapter.gate_tree(str(repo)) is None
    st2 = {"gate_ok": dict(st["gate_ok"])}
    before = json.dumps(st2["gate_ok"], sort_keys=True)
    assert gates.run_gate("db", _issue(), str(repo), st=st2)[0] is True
    assert len(calls) == 2
    assert json.dumps(st2["gate_ok"], sort_keys=True) == before  # last_gate is separate
    st3: dict = {}
    gates.run_gate("db", _issue(), str(repo), st=st3)
    assert "gate_ok" not in st3


def test_req47_f_untracked_runs_ignored_skips(repo, cfg, monkeypatch):
    (repo / ".gitignore").write_text("ignored.tmp\n")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-qm", "ignore")
    calls = _spy(monkeypatch)
    st: dict = {}
    gates.run_gate("db", _issue(), str(repo), st=st)
    assert len(calls) == 1
    (repo / "ignored.tmp").write_text("x\n")  # ignored: tree unchanged → skipped (R-34)
    gates.run_gate("db", _issue(), str(repo), st=st)
    assert len(calls) == 1
    (repo / "new.txt").write_text("x\n")  # untracked, not ignored → runs
    gates.run_gate("db", _issue(), str(repo), st=st)
    assert len(calls) == 2


def test_req47_g_merge_with_untracked_file_runs_and_records_nothing(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    st: dict = {}
    (repo / "dirty.txt").write_text("d\n")
    assert gates.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert "gate_ok" not in st
    # even with a matching attempt record (tree incl. the untracked file) the merge gate runs
    gates.run_gate("db", _issue(), str(repo), st=st)
    assert "gate_ok" in st and len(calls) == 2
    assert gates.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert len(calls) == 3


# ------------------------------------------------------------------ REQ-48 (b)-(d)


def test_req48_b_failing_run_on_other_tree_keeps_record_byte_identical(repo, cfg):
    st: dict = {}
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    before = json.dumps(st["gate_ok"], sort_keys=True)
    assert st["gate_ok"]["tree"]
    (repo / "b.txt").write_text("b\n")
    assert gates.run_gate("db", _issue("false"), str(repo), st=st)[0] is False
    assert json.dumps(st["gate_ok"], sort_keys=True) == before
    assert st["last_gate"]["passed"] is False  # the attempt outcome is recorded separately


def test_req48_c_timeout_writes_no_record(repo, cfg, monkeypatch):
    monkeypatch.setattr(C, "general", {"timeout_s": 1})
    st: dict = {}
    ok, why, kind = gates.run_gate("db", _issue("sleep 5"), str(repo), st=st)
    assert not ok and "timed out" in why and kind == "code"
    assert "gate_ok" not in st


def test_req48_c_setup_failure_writes_no_record(repo, cfg):
    cfg["gate_setup"] = "false"
    st: dict = {}
    ok, why, kind = gates.run_gate("db", _issue("true"), str(repo), st=st)
    assert not ok and kind == "env" and "gate setup failed" in why
    assert "gate_ok" not in st


def test_req48_d_gate_that_writes_untracked_file_writes_no_record(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    st: dict = {}
    assert gates.run_gate("db", _issue("touch artefact.txt"), str(repo), st=st)[0] is True
    assert "gate_ok" not in st
    # merge gate over a worktree with that artefact still runs
    gates.run_gate("db", _issue("true"), str(repo), merge=True, st=st)
    assert len(calls) == 2 and "gate_ok" not in st
    assert os.path.exists(repo / "artefact.txt")


def test_req242_gate_tree_after_mypy_run(repo):
    ignore_lines = (Path(__file__).resolve().parents[2] / ".gitignore").read_text().splitlines()
    assert ".mypy_cache/" in ignore_lines
    (repo / ".gitignore").write_text(ignore_lines[ignore_lines.index(".mypy_cache/")] + "\n")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-qm", "ignore mypy cache")
    before = gate_adapter.gate_tree(str(repo))
    assert before is not None
    (repo / ".mypy_cache").mkdir()
    (repo / ".mypy_cache" / "x").write_text("cache\n")
    assert gate_adapter.gate_tree(str(repo)) == before


def test_req236_changed_check_runs_the_gate_again(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    cfg["attempt_check_command"] = "true"
    st: dict = {}
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1 and "gate_ok" in st
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1
    cfg["attempt_check_command"] = ":"
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 2


def test_req260_reuse_across_switch(repo, cfg, monkeypatch):
    calls = _spy(monkeypatch)
    monkeypatch.setattr(schedule, "current", lambda: schedule.Active())
    st: dict = {}
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    recorded = dict(st["last_gate"])
    monkeypatch.setattr(schedule, "current", lambda: schedule.Active(gate_workers=2))
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1
    assert st["last_gate"]["command"] == recorded["command"]


def test_req260_fingerprint_and_command_unchanged(repo, cfg, monkeypatch):
    journalled = []
    monkeypatch.setattr(gates, "journal_gate", lambda **kw: journalled.append(kw["command"]))
    seen = []
    for workers in (None, 2):
        monkeypatch.setattr(schedule, "current", lambda w=workers: schedule.Active(gate_workers=w))
        st: dict = {}
        assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
        seen.append((st["gate_ok"]["fingerprint"], st["last_gate"]["command"]))
    assert seen[0] == seen[1]
    assert journalled[0] == journalled[1] == seen[0][1]
