from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch import specs


def fake_git(tree=(), listing=()):
    """Stand-in for `git`: `tree` are existing paths on base, `listing` the ls-tree answers."""

    def run(*args, **kw):
        if args[0] == "ls-tree":
            hit = args[-1] in listing
            return SimpleNamespace(returncode=0, stdout=args[-1] if hit else "")
        if args[0] == "cat-file":
            ok = args[2].split(":", 1)[1] in tree
            return SimpleNamespace(returncode=0 if ok else 1, stdout="")
        if args[0] == "show":
            return SimpleNamespace(returncode=0, stdout="# Change\n")
        raise AssertionError(args)

    return run


@pytest.fixture
def env(monkeypatch):
    created = []
    monkeypatch.setattr(specs, "git", fake_git(tree={"openspec/changes/x/proposal.md"}))
    monkeypatch.setattr(specs, "base_of", lambda db: "develop")
    monkeypatch.setattr(specs, "repo_path", lambda db: "/nowhere")
    monkeypatch.setattr(specs, "integration_branches", lambda db: False)
    monkeypatch.setattr(specs, "is_system_level", lambda db: False)

    def create(db, title, desc, lbls, prio=2, parent=None, itype="task"):
        created.append((title, desc, lbls, parent))
        return "t-1"

    monkeypatch.setattr(specs, "bd_create", create)
    return created


def test_plan_change_creates_ticket_and_sets_open_plan(env):
    s: dict = {}
    assert specs.plan_change(s, "r", "openspec/changes/x", intro="Hello") == "t-1"
    key = "r:openspec/changes/x"
    assert s["specs"][key]["open_plan"] == "t-1"
    title, desc, lbls, parent = env[0]
    assert title.startswith("Plan: x") and desc.startswith("Hello\n\nPlan the openspec folder")
    assert lbls == ["role:plan", "spec", "spec:openspec"] and parent is None


def test_plan_change_system_and_integration_flags(env, monkeypatch):
    monkeypatch.setattr(specs, "is_system_level", lambda db: True)
    monkeypatch.setattr(specs, "integration_branches", lambda db: True)
    s: dict = {}
    specs.plan_change(s, "r", "openspec/changes/x")
    assert s["specs"]["r:openspec/changes/x"]["integration"] is True
    assert env[0][2][0] == "role:system-plan" and env[0][1].startswith("Plan the")


@pytest.mark.parametrize(
    ("folder", "text"),
    [("/abs", "relative path"), ("openspec/changes/none", "has no")],
)
def test_plan_change_rejects_bad_folder(env, folder, text):
    with pytest.raises(specs.PlanError, match=text):
        specs.plan_change({}, "r", folder)


def test_plan_change_open_plan_refused(env):
    s = {"specs": {"r:openspec/changes/x": {"open_plan": "t-0"}}}
    with pytest.raises(specs.PlanError, match="already has an open planning ticket: t-0"):
        specs.plan_change(s, "r", "openspec/changes/x")


def test_plan_change_unchanged_and_replan(env, monkeypatch):
    rec = {"commit": "abcdef0123456789", "epic": "e-1"}
    s = {"specs": {"r:openspec/changes/x": {"commit": rec["commit"], "epic": "e-1"}}}
    monkeypatch.setattr(specs, "changed_since", lambda ref, r: " \n")
    with pytest.raises(specs.PlanError, match="has not changed since it was planned"):
        specs.plan_change(s, "r", "openspec/changes/x")
    monkeypatch.setattr(specs, "changed_since", lambda ref, r: "diff")
    monkeypatch.setattr(specs, "issue", lambda db, i: {"status": "open"})
    assert specs.plan_change(s, "r", "openspec/changes/x") == "t-1"
    title, _, lbls, parent = env[0]
    assert title.startswith("Replan:") and "spec-delta" in lbls and parent == "e-1"
    s["specs"]["r:openspec/changes/x"].pop("open_plan")
    monkeypatch.setattr(specs, "issue", lambda db, i: {"status": "closed"})
    specs.plan_change(s, "r", "openspec/changes/x")
    assert env[1][3] is None


@pytest.mark.parametrize(
    ("listing", "expected"),
    [(("openspec",), "openspec"), ((".specify",), "speckit"), ((), None)],
)
def test_repo_format(env, monkeypatch, listing, expected):
    monkeypatch.setattr(specs, "git", fake_git(listing=listing))
    assert specs.repo_format("r") == expected
