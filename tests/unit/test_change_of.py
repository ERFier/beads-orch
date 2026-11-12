"""change_of, ticket_base, change_epic, movable and integration_branch (pure helpers)."""

from __future__ import annotations

import pytest

from beads_orch.app import gitops
from beads_orch.app.kinds import plan
from beads_orch.platform.config import C
from beads_orch.store.changes import changes as change_repo

KEY = "db:openspec/changes/x"


@pytest.fixture(autouse=True)
def cfg(monkeypatch):
    monkeypatch.setattr(C, "repos", {"db": {"base_branch": "develop"}, "other": {}}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)


def state(**rec) -> dict:
    base = {"integration": True, "epic": "db-1", "tickets": {"db-1.1": ["1.1"]}}
    return {"specs": {KEY: {**base, **rec}}}


def record(s: dict, key: str = KEY):
    """The typed record stored under `key` in the state `s`."""
    db, _, name = key.partition(":")
    return change_repo(s).get(db, name)


def test_integration_branch(monkeypatch):
    assert gitops.integration_branch(KEY) == "feature/x"
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"feature": "feat"}}, raising=False)
    assert gitops.integration_branch(KEY) == "feat/x"


def test_member_ticket():
    s = state()
    assert gitops.change_of("db", "db-1.1", s) == record(s)
    assert gitops.ticket_base("db", {"id": "db-1.1"}, s) == "feature/x"


def test_epic_descendant_is_member():
    s = state()
    assert gitops.change_of("db", "db-1.9", s) is not None
    assert gitops.ticket_base("db", {"id": "db-1.9"}, s) == "feature/x"


def test_bug_batch_member_sub_tickets_belong_to_the_batch():
    k = "db:bug-batch/gate"
    s = {"specs": {k: {"integration": True, "epic": "db-9", "tickets": {"db-30": []}}}}
    for tid in ("db-30.1", "db-30.2.1"):
        assert gitops.change_of("db", tid, s) == record(s, k)
        assert gitops.ticket_base("db", {"id": tid}, s) == "fix/bugs-gate"
    assert gitops.change_of("db", "db-31.1", s) is None


def test_epic_itself_is_not_member():
    s = state()
    assert gitops.change_of("db", "db-1", s) is None
    assert gitops.ticket_base("db", {"id": "db-1"}, s) == "develop"


@pytest.mark.parametrize(
    "s",
    [
        {},
        {"specs": None},
        state(done=True),
        state(blocked="why"),
        state(integration=False),
        {"specs": {"other:p/x": {"integration": True, "tickets": {"db-1.1": []}}}},
    ],
)
def test_not_a_member(s):
    assert gitops.change_of("db", "db-1.1", s) is None
    assert gitops.ticket_base("db", {"id": "db-1.1"}, s) == "develop"


def test_unrelated_ticket_and_record_without_integration_key():
    s = state()
    del s["specs"][KEY]["integration"]
    assert gitops.change_of("db", "db-1.1", s) is None
    assert gitops.change_of("db", "db-2", state()) is None


def test_record_without_epic_matches_only_recorded_tickets():
    s = {"specs": {KEY: {"integration": True, "tickets": {}}}}
    assert gitops.change_of("db", "db-2", s) is None
    assert gitops.ticket_base("db", {"id": "db-2"}, s) == "develop"
    s = {"specs": {KEY: {"integration": True, "tickets": None, "epic": "db-1"}}}
    assert gitops.change_of("db", "db-2", s) is None
    assert gitops.change_of("db", "db-1.3", s) is not None


def test_recorded_branch_returned_as_is():
    s = state(integration_branch="feature/y")
    assert gitops.ticket_base("db", {"id": "db-1.1"}, s) == "feature/y"


def test_first_sorted_record_wins():
    s = state()
    s["specs"]["db:a/first"] = dict(s["specs"][KEY])
    assert gitops.change_of("db", "db-1.1", s).key == "db:a/first"


def test_change_epic():
    assert gitops.change_epic("db", "db-1", state(change_merge="pending")) is not None
    assert gitops.change_epic("db", "db-1", state()) is None
    assert gitops.change_epic("db", "db-1", state(change_merge="merged")) is None
    assert gitops.change_epic("db", "db-1", state(change_merge="pending", done=True)) is None
    assert gitops.change_epic("db", "db-2", state(change_merge="pending")) is None
    assert gitops.change_epic("other", "db-1", state(change_merge="pending")) is None
    assert gitops.change_epic("db", "db-1", {}) is None


def test_movable():
    s = state(integration_branch="feature/x")
    assert gitops.movable("db", "develop", s)
    assert gitops.movable("db", "feature/x", s)
    assert not gitops.movable("db", "feature/x", state(integration_branch="feature/x", done=True))
    assert not gitops.movable("db", "main-human-branch", s)
    assert not gitops.movable("other", "feature/x", s)
    assert not gitops.movable("db", "", s)
    assert not gitops.movable("db", None, s)
    assert not gitops.movable("db", "feature/x", {})


def test_req522_replan_record_names_and_membership(monkeypatch):
    rk = "db:replan/x-7"
    prefixed = {"specs": {rk: {"format": "replan", "branch_prefix": "fix"}}}
    assert gitops.integration_branch(rk, record(prefixed, rk)) == "fix/replan-x-7"
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"feature": "feature"}}, raising=False)
    assert gitops.integration_branch("db:replan/x-8") == "feature/replan-x-8"
    assert gitops.integration_branch("db:bug-batch/b") == "fix/bugs-b"
    assert gitops.integration_branch(KEY) == "feature/x"
    rec = {"integration": True, "format": "replan", "epic": "x-7", "tickets": {"x-7.1": []}}
    s = {"specs": {rk: rec}}
    assert gitops.change_of("db", "x-7.1", s) == record(s, rk)
    assert gitops.change_of("db", "x-7.2.1", s) == record(s, rk)
    assert gitops.change_of("db", "x-7", s) is None
    assert gitops.change_of("db", "x-70.1", s) is None
    assert gitops.replan_record_of("db", "x-7", s) == record(s, rk)
    assert gitops.replan_record_of("db", "x-7.1", s) is None
    assert gitops.ticket_base("db", {"id": "x-7"}, s) == "develop"


def _plan_env(monkeypatch, issues: dict[str, dict], paths: tuple[str, ...] = ()):
    """kinds with a fake Beads: `issues` by id; returns the logs and the added dependencies.

    `paths` are what the change's integration branch already changed against the base."""
    from beads_orch.app.kinds import common as kinds
    from beads_orch.app.kinds import plan

    logs: list[str] = []
    deps: list[tuple] = []
    monkeypatch.setattr("beads_orch.app.kinds.common.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", logs.append)
    monkeypatch.setattr(plan, "_integration_paths", lambda db, rec: set(paths))
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.plan.blocks_ids", lambda i: [])
    monkeypatch.setattr("beads_orch.app.kinds.plan.depends_transitively", lambda db, a, b: False)
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.dep_add", lambda db, a, b, t=None: deps.append((a, b, t)) or True
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.dep_add",
        lambda db, a, b, t=None: deps.append((a, b, t)) or True,
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.dep_add", lambda db, a, b, t=None: deps.append((a, b, t)) or True
    )
    return kinds, logs, deps


def _issue(tid: str, files: str, **kw) -> dict:
    return {"id": tid, "status": "open", "description": f"Files: {files}\n", **kw}


@pytest.mark.parametrize(
    ("files", "waits"),
    [
        ("src/beads_orch/gitops.py", True),
        ("src/beads_orch/gitops.py, docs/x.md", True),
        ("src/beads_orch/", True),
        ("src/beads_orch/other.py", False),
    ],
)
def test_plan_ticket_waits_for_in_flight_change_touching_its_files(monkeypatch, files, waits):
    issues = {
        "db-1": {"id": "db-1", "status": "open", "issue_type": "epic"},
        "db-1.1": _issue("db-1.1", "src/beads_orch/gitops.py"),
        "ex-2.1": _issue("ex-2.1", files),
    }
    kinds, logs, deps = _plan_env(monkeypatch, issues)
    plan._depend_on_in_flight("db", "ex-2", ["ex-2.1"], state())
    assert deps == ([("ex-2.1", "db-1", "blocks")] if waits else [])
    assert any("waits for in-flight change db-1" in line for line in logs) is waits


@pytest.mark.parametrize("branch_paths", [(), ("src/beads_orch/gitops.py",)])
def test_plan_ticket_waits_for_path_only_a_closed_member_touched(monkeypatch, branch_paths):
    # the only member touching the path is closed: merged into the integration branch
    issues = {
        "db-1": {"id": "db-1", "status": "open", "issue_type": "epic"},
        "db-1.1": {**_issue("db-1.1", "src/beads_orch/gitops.py"), "status": "closed"},
        "ex-2.1": _issue("ex-2.1", "src/beads_orch/gitops.py"),
    }
    kinds, _logs, deps = _plan_env(monkeypatch, issues, branch_paths)
    plan._depend_on_in_flight("db", "ex-2", ["ex-2.1"], state())
    assert deps == [("ex-2.1", "db-1", "blocks")]
    # a path only the branch diff shows (no Files: section names it) counts as well
    issues["db-1.1"]["description"] = "Files: other.py\n"
    kinds, _logs, deps = _plan_env(monkeypatch, issues, ("src/beads_orch/gitops.py",))
    plan._depend_on_in_flight("db", "ex-2", ["ex-2.1"], state())
    assert deps == [("ex-2.1", "db-1", "blocks")]


def test_plan_ticket_of_the_change_itself_gets_no_dependency(monkeypatch):
    issues = {"db-1.1": _issue("db-1.1", "a.py"), "db-1.2": _issue("db-1.2", "a.py")}
    kinds, _logs, deps = _plan_env(monkeypatch, issues)
    plan._depend_on_in_flight("db", "db-1", ["db-1.2"], state())
    assert deps == []
