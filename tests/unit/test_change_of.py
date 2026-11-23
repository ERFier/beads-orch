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


def _plan_env(monkeypatch, issues: dict[str, dict]):
    """kinds with a fake Beads: `issues` by id; returns the logs and the added dependencies."""
    from beads_orch.app.kinds import common as kinds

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
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, x: issues.get(x, {}))
    monkeypatch.setattr("beads_orch.app.kinds.plan.blocks_ids", lambda i: [])
    monkeypatch.setattr("beads_orch.app.kinds.plan.blocks_chain", lambda db, a, b: [])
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
    ("theirs", "mine", "shared"),
    [
        # an ordinary overlap, on a file and on a directory above it
        ("src/beads_orch/gitops.py", "src/beads_orch/gitops.py", "src/beads_orch/gitops.py"),
        ("src/beads_orch/gitops.py", "src/beads_orch/", "src/beads_orch/gitops.py"),
        ("src/beads_orch/gitops.py", "src/beads_orch/other.py", ""),
        # the a3zw2 case: the other change splits the shared module
        (
            "src/beads_orch/gitops.py (split into adapters/git)",
            "src/beads_orch/gitops.py",
            "src/beads_orch/gitops.py",
        ),
        # registry and index files do not create a dependency
        ("docs/adr/index.md", "docs/adr/index.md", ""),
        ("size-budget.toml, changelog.d/+x.fixed.md", "size-budget.toml, changelog.d/", ""),
        ("docs/reference/labels.md", "docs/reference/", ""),
        # a registry rewrite does create one (the marker is on either side)
        ("docs/adr/index.md (rewritten)", "docs/adr/index.md", "docs/adr/index.md"),
    ],
)
def test_plan_ticket_waits_for_open_member_sharing_a_path_not_the_epic(
    monkeypatch, theirs, mine, shared
):
    issues = {
        "db-1": {"id": "db-1", "status": "open", "issue_type": "epic"},
        "db-1.1": _issue("db-1.1", theirs),
        "ex-2.1": _issue("ex-2.1", mine),
    }
    _kinds, logs, deps = _plan_env(monkeypatch, issues)
    plan._depend_on_in_flight("db", "ex-2", ["ex-2.1"], state())
    assert deps == ([("ex-2.1", "db-1.1", "blocks")] if shared else [])
    waits = [x for x in logs if "waits for in-flight change db-1" in x]
    assert len(waits) == bool(shared)
    assert all(shared in x and "ticket db-1.1 shares" in x for x in waits)


def test_plan_ticket_does_not_wait_for_a_closed_member(monkeypatch):
    # the only member touching the path is closed: merged into the integration branch
    issues = {
        "db-1.1": {**_issue("db-1.1", "src/beads_orch/gitops.py"), "status": "closed"},
        "ex-2.1": _issue("ex-2.1", "src/beads_orch/gitops.py"),
    }
    _kinds, _logs, deps = _plan_env(monkeypatch, issues)
    plan._depend_on_in_flight("db", "ex-2", ["ex-2.1"], state())
    assert deps == []


def test_plan_ticket_of_the_change_itself_gets_no_dependency(monkeypatch):
    issues = {"db-1.1": _issue("db-1.1", "a.py"), "db-1.2": _issue("db-1.2", "a.py")}
    kinds, _logs, deps = _plan_env(monkeypatch, issues)
    plan._depend_on_in_flight("db", "db-1", ["db-1.2"], state())
    assert deps == []


def _epics(monkeypatch, created: dict[str, str], failing: tuple[str, ...] = ()) -> None:
    def fake_issue(_db: str, e: str) -> dict:
        if e in failing:
            raise RuntimeError("bd failed")
        return {"created_at": created.get(e, "")}

    monkeypatch.setattr(plan, "issue", fake_issue)


@pytest.mark.parametrize(
    ("mine", "other", "created", "failing", "expected"),
    [
        ("db-1", "db-2", {"db-1": "2026-01-01", "db-2": "2026-01-02"}, (), True),
        ("db-1", "db-2", {"db-1": "2026-01-02", "db-2": "2026-01-01"}, (), False),
        ("db-9", "db-10", {"db-9": "t", "db-10": "t"}, (), True),
        ("db-10", "db-9", {"db-9": "t", "db-10": "t"}, (), False),
        ("db-a", "db-b", {"db-a": "t", "db-b": "t"}, (), True),
        ("db-b", "db-a", {"db-a": "t", "db-b": "t"}, (), False),
        (None, "db-2", {}, (), False),
        ("", "db-2", {}, (), False),
        ("db-1", "db-1", {}, (), False),
        # an unreadable or missing start time leaves the order unknown, never a guess
        ("db-1", "db-2", {"db-2": "2026-01-01"}, ("db-1",), None),
        ("db-1", "db-2", {"db-1": "2026-01-01"}, ("db-2",), None),
        ("db-1", "db-2", {"db-1": "2026-01-01"}, (), None),
        ("db-1", "db-2", {"db-2": "2026-01-01"}, (), None),
    ],
)
def test_started_first_orders_by_created_at_then_length_and_id(
    monkeypatch, mine, other, created, failing, expected
):
    _epics(monkeypatch, created, failing)
    assert plan._started_first("db", mine, other) is expected


@pytest.mark.parametrize("broken", ["missing", "unreadable"])
def test_plan_defers_the_wait_when_the_start_order_is_unknown(monkeypatch, broken):
    # the planned ticket's change (ex-2) and the in-flight change (db-1) share a path, but the
    # start time of ex-2 is missing or unreadable: no wait is added, and the reason is logged
    s = {
        "specs": {
            KEY: state()["specs"][KEY],
            "db:openspec/changes/y": {
                "integration": True,
                "epic": "ex-2",
                "tickets": {"ex-2.1": []},
            },
        }
    }
    issues = {
        "db-1": {"id": "db-1", "status": "open", "issue_type": "epic", "created_at": "2026-01-01"},
        "db-1.1": _issue("db-1.1", "src/beads_orch/gitops.py"),
        "ex-2": {"id": "ex-2", "status": "open", "issue_type": "epic"},
        "ex-2.1": _issue("ex-2.1", "src/beads_orch/gitops.py"),
    }
    _kinds, logs, deps = _plan_env(monkeypatch, issues)
    if broken == "unreadable":

        def failing(db, x):
            if x == "ex-2":
                raise RuntimeError("bd failed")
            return issues.get(x, {})

        monkeypatch.setattr(plan, "issue", failing)
    plan._depend_on_in_flight("db", "ex-2", ["ex-2.1"], s)
    assert deps == []
    assert any("ex-2.1: does not wait for db-1.1" in x and "start order" in x for x in logs)


def test_cycle_log_texts_sanitize_hostile_graph_ids():
    from beads_orch.adapters.beads.bd import BlocksGraphIncomplete

    bad = "x\nFORGED line\x1b[31m"
    chain = plan._chain_text(["a", bad, "b"])
    assert chain == "a -> x -> b"
    assert "\n" not in chain
    err = plan._incomplete_text(BlocksGraphIncomplete("a", "b", [bad, "\x1b[2Jz"]))
    assert "\n" not in err
    assert "\x1b" not in err
    assert "FORGED" not in err


def test_reparented_ticket_is_adopted_by_parent_or_label(monkeypatch):
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    s = state()
    row = {"id": "db-77", "parent": "db-1"}
    assert gitops.change_of("db", "db-77", s) is None
    assert gitops.ticket_base("db", row, s) == "feature/x"
    assert gitops.change_of("db", "db-77", s) == record(s)  # stored: later id lookups find it
    s = state()
    assert gitops.ticket_base("db", {"id": "db-78", "labels": ["change:x"]}, s) == "feature/x"
    s = state()
    assert gitops.ticket_base("db", {"id": "db-79", "parent": "db-5"}, s) == "develop"


def test_reparented_ticket_deep_under_the_epic_is_adopted_and_a_cycle_is_not(monkeypatch):
    chain = {f"db-{n}": {"id": f"db-{n}", "parent": f"db-{n + 1}"} for n in range(10, 40)}
    chain["db-40"] = {"id": "db-40", "parent": "db-1"}  # 30 levels below the epic
    monkeypatch.setattr(gitops, "issue", lambda db, tid: chain.get(tid, {"id": tid}))
    s = state()
    assert gitops.ticket_base("db", chain["db-10"], s) == "feature/x"
    loop = {
        "db-50": {"id": "db-50", "parent": "db-51"},
        "db-51": {"id": "db-51", "parent": "db-50"},
    }
    monkeypatch.setattr(gitops, "issue", lambda db, tid: loop.get(tid, {"id": tid}))
    rec, problem = gitops.adopt_member("db", loop["db-50"], state())
    assert rec is None and problem is not None and "cannot be resolved" in problem


def _two(monkeypatch):
    s = state()
    s["specs"]["db:openspec/changes/y"] = {"integration": True, "epic": "db-2", "tickets": {}}
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    return s


def test_prefix_member_reparented_to_another_change_resolves_there(monkeypatch):
    s = _two(monkeypatch)
    row = {"id": "db-1.4", "parent": "db-2"}
    assert gitops.change_of("db", "db-1.4", s) == record(s)  # by id prefix today
    assert gitops.ticket_base("db", row, s) == "feature/y"
    assert gitops.change_of("db", "db-1.4", s) == record(s, "db:openspec/changes/y")
    assert "db-1.4" not in record(s).tickets


def test_parent_chain_beats_a_conflicting_change_label(monkeypatch):
    s = _two(monkeypatch)
    row = {"id": "db-77", "parent": "db-2", "labels": ["change:x"]}
    assert gitops.ticket_base("db", row, s) == "feature/y"


def test_merge_of_an_adopted_member_goes_to_the_integration_branch(monkeypatch):
    from beads_orch.app import merge as app_merge

    s = state()
    row = {"id": "db-77", "parent": "db-1"}
    monkeypatch.setattr(gitops, "issue", lambda db, tid: row if tid == "db-77" else {"id": tid})
    monkeypatch.setattr(gitops, "movable", lambda db, target, s: True)
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(
        gitops, "ticket_repo", lambda s: type("R", (), {"ticket": lambda *a: None})()
    )
    seen = []
    monkeypatch.setattr(
        app_merge,
        "merge_ticket",
        lambda db, tid, s, target, **kw: seen.append(target) or (True, "", ""),
    )
    gitops.do_merge("db", "db-77", s, "develop")
    assert seen == ["feature/x"]


@pytest.mark.parametrize("bad", ["empty", "raises", "other-id"])
def test_unresolvable_parent_is_a_problem_not_a_label_fallback(monkeypatch, bad):
    def show(db, tid):
        if tid == "db-60":
            if bad == "raises":
                raise RuntimeError("bd failed")
            return {} if bad == "empty" else {"id": "db-99"}
        return {"id": tid}

    monkeypatch.setattr(gitops, "issue", show)
    row = {"id": "db-61", "parent": "db-60", "labels": ["change:x"]}
    rec, problem = gitops.adopt_member("db", row, state())
    assert rec is None and problem is not None and "cannot be resolved" in problem


def test_parent_id_with_a_dash_prefix_is_not_shown(monkeypatch):
    monkeypatch.setattr(gitops, "issue", lambda db, tid: pytest.fail("bd show called"))
    assert gitops._parent_chain("db", {"id": "db-5", "parent": "--all"}, {"db-1"}) == ([], False)


def test_reconcile_adopts_label_only_member_but_not_the_changes_own_tickets(monkeypatch):
    s = state()
    own = [
        {"id": "db-79", "labels": ["change:x", "role:security-review"]},
        {"id": "db-80", "labels": ["change:x", "role:plan"]},
        {
            "id": "db-81",
            "labels": ["change:x"],
            "description": "d\n\norch-key: security-fixes:db:x:1",
        },
    ]
    row = {"id": "db-78", "labels": ["change:x"]}
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "open_issues", lambda db: [row, *own])
    gitops.reconcile_members("db", s)
    assert "db-78" in record(s).tickets
    assert not {"db-79", "db-80", "db-81"} & set(record(s).tickets)
    assert gitops.ticket_base("db", row, s) == "feature/x"


def test_prefix_inferred_open_member_is_added_to_the_record(monkeypatch):
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    s = state()
    row = {"id": "db-1.9", "parent": "db-1"}
    assert gitops.change_of("db", "db-1.9", s) is not None  # inferred from the epic prefix
    assert "db-1.9" not in record(s).tickets
    gitops.adopt_member("db", row, s)
    assert "db-1.9" in record(s).tickets
    own = {"id": "db-1.10", "parent": "db-1", "labels": ["role:plan"]}
    gitops.adopt_member("db", own, s)
    assert "db-1.10" not in record(s).tickets


def test_queued_merge_of_a_label_only_member_goes_to_the_integration_branch(monkeypatch):
    from beads_orch.app import merge as app_merge

    s = state()
    row = {"id": "db-77", "labels": ["change:x"]}
    monkeypatch.setattr(gitops, "issue", lambda db, tid: row if tid == "db-77" else {"id": tid})
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "movable", lambda db, target, s: True)
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(
        gitops, "ticket_repo", lambda s: type("R", (), {"ticket": lambda *a: None})()
    )
    seen = []
    monkeypatch.setattr(
        app_merge,
        "merge_ticket",
        lambda db, tid, s, target, **kw: seen.append(target) or (True, "", ""),
    )
    gitops.do_merge("db", "db-77", s, "develop")
    assert seen == ["feature/x"]


def test_undispatched_label_only_member_holds_completion_and_joins_the_review(monkeypatch):
    from beads_orch.app import specs
    from beads_orch.app.specs import changesecurity

    s = {
        "specs": {
            "db:openspec/changes/x": {
                "integration": True,
                "integration_branch": "feature/x",
                "epic": "e",
                "format": "speckit",
                "tickets": {"t1": []},
            }
        },
        "tickets": {},
    }
    row = {"id": "db-90", "title": "adopted by label", "labels": ["change:x"]}
    closed = {"t1"}
    filed: list[str] = []
    monkeypatch.setattr(specs, "_closed", lambda repo, tid: tid in closed)
    monkeypatch.setattr(specs, "_late_children", lambda *a: [])
    monkeypatch.setattr(specs.pool, "slot0_leased", lambda: False)
    monkeypatch.setattr(specs, "_security_role", lambda: "security-review")
    monkeypatch.setattr(specs, "all_issues", lambda db: [])
    monkeypatch.setattr(specs, "_folder_texts", lambda *a: [])
    monkeypatch.setattr(specs, "_archive_priority", lambda *a: 2)
    monkeypatch.setattr(specs, "issue", lambda db, tid: {"id": tid, "title": f"title of {tid}"})
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "open_issues", lambda db: [row])
    monkeypatch.setattr(gitops, "finish_closed_replans", lambda *a: None)
    monkeypatch.setattr(changesecurity, "keyed_row_ok", lambda *a, **k: True)

    def ensure(repo, key, title, desc, *a, **k):
        filed.append(desc)
        return "rv-1"

    monkeypatch.setattr(specs, "ensure_ticket", ensure)
    specs.sync_specs(s)
    assert "db-90" in record(s).tickets and filed == []  # held while the member is open
    closed.add("db-90")
    specs.sync_specs(s)
    assert len(filed) == 1 and "db-90" in filed[0] and "t1" in filed[0]
