"""REQ-46..REQ-48: gate fingerprint, skip only on an exact match, record after an own green run.

Unit cases call `gitops.gate_fingerprint`, `gitops.gate_tree` and `gitops.run_gate(..., st=...)`
on a temporary git repo; flow cases run the real `orch` against the fakes with a gate that
appends a line to a counter file (outside the worktree) per run.
"""

from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.config import C
from tests.test_req_gate_reuse import _git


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


# ------------------------------------------------------------------ REQ-46 (c)


# ------------------------------------------------------------------ REQ-47 (a)-(g)


# ------------------------------------------------------------------ REQ-48 (b)-(d)
