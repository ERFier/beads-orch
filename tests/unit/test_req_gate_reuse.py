"""REQ-46..REQ-48: gate fingerprint, skip only on an exact match, record after an own green run.

Unit cases call `gate_policy.fingerprint`, `gate_adapter.gate_tree` and `gates.run_gate(..., st=...)`
on a temporary git repo; flow cases run the real `orch` against the fakes with a gate that
appends a line to a counter file (outside the worktree) per run.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.platform.config import C
from beads_orch.services import gate as gate_policy


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


# ------------------------------------------------------------------ REQ-46 (a), (b)


def test_req46_a_every_element_changes_the_fingerprint(cfg, monkeypatch):
    base = gate_policy.fingerprint(gitops.C.gate_shell, "s", "c")
    assert base == gate_policy.fingerprint(gitops.C.gate_shell, "s", "c")
    assert base != gate_policy.fingerprint(gitops.C.gate_shell, "s2", "c")
    assert base != gate_policy.fingerprint(gitops.C.gate_shell, "s", "c2")
    for shell in (["sh", "-lc"], ["bash", "-c"], ["bash", "-lc", "-x"], ["zsh", "-lc"]):
        monkeypatch.setattr(C, "gate_shell", shell)
        assert gate_policy.fingerprint(gitops.C.gate_shell, "s", "c") != base, shell


def test_req46_b_split_point_and_shell_arity_matter(cfg, monkeypatch):
    assert gate_policy.fingerprint(gitops.C.gate_shell, "a", "b c") != gate_policy.fingerprint(
        gitops.C.gate_shell, "a b", "c"
    )
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"])
    two = gate_policy.fingerprint(gitops.C.gate_shell, "", "x")
    monkeypatch.setattr(C, "gate_shell", ["bash -lc"])
    assert gate_policy.fingerprint(gitops.C.gate_shell, "", "x") != two


def test_req46_d_check_part_of_the_command_changes_the_fingerprint(cfg):
    assert gate_policy.fingerprint(
        gitops.C.gate_shell, "s", "ruff check . && c"
    ) != gate_policy.fingerprint(gitops.C.gate_shell, "s", "ruff format --check . && c")


# ------------------------------------------------------------------ flow helpers


# ------------------------------------------------------------------ REQ-46 (c)


@pytest.mark.req("REQ-169")
def test_req169_d_attempt_pass_is_reused_by_attempt_only(cfg, monkeypatch):
    # In-process: the tree, the head and the command run are stubbed (the unit tier starts no process).
    journal = []
    runs = []
    monkeypatch.setattr(gates, "log", lambda *a, **k: None)
    monkeypatch.setattr(gates, "journal_gate", lambda **f: journal.append(f))
    monkeypatch.setattr(gate_adapter, "gate_tree", lambda path: "T")
    monkeypatch.setattr(
        gate_adapter, "head", lambda path, rev="HEAD": "T" if "tree" in rev else "H"
    )
    monkeypatch.setattr(gate_adapter, "gate_files", lambda *a, **k: SimpleNamespace(report=None))
    monkeypatch.setattr(gate_adapter, "remove_gate_files", lambda files: None)
    monkeypatch.setattr(gate_adapter, "safe", lambda fn: None)
    monkeypatch.setattr(gate_adapter, "stage_backends", lambda db, stage: ["shell"])

    def execute(db, cmd, path, report, **k):
        runs.append(cmd)
        now = datetime.now(UTC)
        report(gate_adapter.GateRun(False, cmd, now, now, 0.0, "passed", False))
        return [True, "", "code", None]

    monkeypatch.setattr(gate_adapter, "execute", execute)
    cfg["test_command"] = "pytest"
    ticket = {"id": "t", "metadata": {"test": "pytest"}}
    st = {}
    assert gates.run_gate("db", ticket, "/tmp/wt", st=st)[0]
    assert gates.run_gate("db", ticket, "/tmp/wt", st=st)[0]  # second attempt on T: reused
    assert len(runs) == 1
    assert journal[-1]["outcome"] == "reused" and journal[-1]["scope"] == "attempt"
    assert gates.run_gate("db", ticket, "/tmp/wt", merge=True, st=st, scope="full")[0]
    assert len(runs) == 2  # the full merge gate runs the command again
    assert journal[-1]["outcome"] == "passed" and journal[-1]["scope"] == "full"


# ------------------------------------------------------------------ REQ-47 (a)-(g)


# ------------------------------------------------------------------ REQ-48 (b)-(d)
