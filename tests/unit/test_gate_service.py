"""services/gate.py decides from given values (ADR-0163 Decision 2, REQ-691)."""

from __future__ import annotations

import hashlib
import json
import subprocess

import pytest

from beads_orch.adapters import gatebackends
from beads_orch.core.text import one_line
from beads_orch.services import gate as gate_policy

DOCS = {"name": "docs", "paths": ["docs/**"], "command": "make docs", "stages": ["base"]}


def _inputs(**kw):
    base = {
        "merge": True,
        "scope": "full",
        "selected": "pytest",
        "check": "",
        "rules": [DOCS],
        "own_command": False,
    }
    return gate_policy.GateInputs(**{**base, **kw})


def test_req691_rule_choice_without_a_process(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a process was started")

    monkeypatch.setattr(subprocess, "Popen", boom)
    plan = gate_policy.plan(_inputs(), lambda: ("docs/a.md",))
    assert plan.cmd == plan.selected == "make docs"
    assert plan.names == ("docs",)
    assert plan.stage == "base" and plan.by_rules


def test_req691_changed_paths_only_when_a_rule_applies():
    def fail():
        raise AssertionError("changed must not be called")

    plan = gate_policy.plan(_inputs(merge=False, check="chk"), fail)
    assert plan.stage == "attempt" and plan.cmd == "chk && pytest"
    assert plan.paths is gate_policy.NOT_COMPUTED


def test_req691_unknown_merge_scope():
    with pytest.raises(ValueError):
        gate_policy.plan(_inputs(scope="partial"), lambda: ())


def test_req691_reuse_refused_on_another_tree():
    fp = gate_policy.fingerprint(["bash", "-lc"], "s", "c")
    rec = {"tree": "t1", "fingerprint": fp, "commit": "h"}
    args = {
        "fingerprint": fp,
        "extra": "",
        "plain": True,
        "remote": False,
        "head": "",
        "enabled": True,
    }
    assert gate_policy.reusable(rec, tree="t1", **args)
    assert not gate_policy.reusable(rec, tree="t2", **args)


@pytest.mark.parametrize("text", ["x" * 300, "a\nb", "", None, "tab\there\x1b[2J"])
def test_one_line_equals_flow_one_line(text):
    for n in (80, 200):
        assert gate_policy._one_line(text, n) == one_line(text, n)


def test_id_pattern_equals_gatebackends():
    assert gate_policy._ID_OK.pattern == gatebackends._ID_OK.pattern


def test_req748_standalone_scope_plan_and_fingerprint():
    plan = gate_policy.plan(_inputs(scope="standalone", rules=[]), lambda: ())
    assert (plan.stage, plan.scope) == ("base", "standalone")
    args = (["bash", "-lc"], "s", "pytest")
    full, alone = (gate_policy.fingerprint(*args, scope=s) for s in ("full", "standalone"))
    assert full != alone  # same command: a standalone pass is never reused by a full gate
    assert full == gate_policy.fingerprint(*args)


@pytest.mark.req("REQ-748")
def test_req748_standalone_and_integration_records_are_never_reused_across_scopes():
    args = (["bash", "-lc"], "s", "pytest")
    fps = {
        s: gate_policy.fingerprint(*args, scope=s) for s in ("full", "integration", "standalone")
    }
    assert len(set(fps.values())) == 3  # a gate_ok of one scope never matches another


@pytest.mark.req("REQ-169")
def test_req169_d_only_a_full_scope_keeps_the_plain_fingerprint():
    shell, setup, command = ["bash", "-lc"], "s", "pytest"
    plain = hashlib.sha256(json.dumps([*shell, setup, command]).encode()).hexdigest()
    assert gate_policy.fingerprint(shell, setup, command) == plain
    assert gate_policy.fingerprint(shell, setup, command, "full") == plain
    for scope in ("attempt", "integration", "standalone"):
        suffixed = hashlib.sha256(json.dumps([*shell, setup, command, scope]).encode()).hexdigest()
        assert gate_policy.fingerprint(shell, setup, command, scope) == suffixed
    assert gate_policy.fingerprint(shell, setup, command, "attempt") != plain
