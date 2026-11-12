"""REQ-108 (c) and (d), unit part: the pure dispatch order never raises and only reorders."""

from __future__ import annotations

import random
from unittest.mock import Mock

import pytest

from beads_orch.app import dispatch as app_dispatch
from beads_orch.app.dispatch import expedite_rank, order, prune, stage
from beads_orch.app.loop import order as app_loop_order
from beads_orch.app.loop import order as loop_order
from beads_orch.app.loop import run
from beads_orch.core.dispatch import Candidate
from beads_orch.store.changes import changes as change_repo
from tests.loop_modules import patch_loop

NO_HOLD = Mock(return_value=99)


def cand(tid, index=0, kind="work", **fields):
    return Candidate("a", {"id": tid, **fields}, "role", kind, index, None)


MALFORMED = [
    pytest.param("x", id="string"),
    pytest.param([1, {}, {"db": "a"}], id="invalid-entries"),
    pytest.param(None, id="none"),
    pytest.param({"db": "a", "kind": "ticket", "id": "t", "since": "s"}, id="dict-not-list"),
    pytest.param(7, id="int"),
]


@pytest.mark.parametrize("expedited", MALFORMED)
def test_req108_c_order_and_rank_do_not_raise(expedited):
    rows = [cand("t1", 0), cand("t2", 1), cand("t3", 2, "review")]
    result = order(rows, {}, [], expedited, NO_HOLD)
    assert [c.issue["id"] for c in result] == ["t3", "t1", "t2"]
    for c in rows:
        assert expedite_rank(c, expedited, {}) == (
            len(expedited) if isinstance(expedited, list) else 0
        )


def test_req108_c_invalid_entries_rank_nothing_among_valid_marks():
    marks = [1, {}, {"db": "a"}, {"db": "a", "kind": "ticket", "id": "t2", "since": "s"}]
    rows = [cand("t1", 0), cand("t2", 1)]
    assert [c.issue["id"] for c in order(rows, {}, [], marks, NO_HOLD)] == ["t2", "t1"]
    assert expedite_rank(rows[0], marks, {}) == len(marks)
    assert expedite_rank(rows[1], marks, {}) == 3


def test_req108_c_prune_removes_invalid_entries():
    marks = [1, {}, {"db": "a"}]
    kept, removed = prune(marks, {}, change_repo({}), lambda db, name: True)
    assert kept == []
    assert removed == marks


@pytest.mark.parametrize("expedited", ["x", None, 7])
def test_req108_c_prune_of_a_non_list_removes_it(expedited):
    kept, removed = prune(expedited, {}, change_repo({}), lambda db, name: True)
    assert kept == []
    assert removed == [expedited]


@pytest.mark.parametrize(
    "mark",
    [
        {"db": "a", "kind": "ticket", "id": 1, "since": "s"},
        {"db": "a", "kind": "other", "id": "t", "since": "s"},
        {"db": "a", "kind": "ticket", "id": "t"},
        {"db": None, "kind": "change", "id": "c", "since": "s"},
    ],
)
def test_req108_c_wrong_field_types_are_invalid(mark):
    kept, removed = prune([mark], {"a": [{"id": "t"}]}, change_repo({}), lambda db, name: True)
    assert (kept, removed) == ([], [mark])
    assert expedite_rank(cand("t"), [mark], {}) == 1


def test_req108_c_malformed_state_records_do_not_raise():
    mark = {"db": "a", "kind": "change", "id": "c", "since": "s"}
    for specs in (
        "x",
        None,
        {"a:openspec/changes/c": "bad"},
        {"a:openspec/changes/c": {"tickets": 3}},
    ):
        s = {"specs": specs}
        assert expedite_rank(cand("t1"), [mark], s) == 1
        assert order([cand("t1")], s, [], [mark], NO_HOLD)


def test_req108_d_order_is_a_subset_of_rows_for_random_permutations():
    rng = random.Random(108)  # noqa: S311
    marks = [
        {"db": "a", "kind": "ticket", "id": "t3", "since": "s"},
        {"db": "a", "kind": "ticket", "id": "t5", "since": "s"},
        "junk",
    ]
    s = {"tickets": {"a:t2": {"attempts": 1}, "a:t4": {"branch": "b"}}}
    kinds = ["work", "review"]
    for _ in range(50):
        rows = [cand(f"t{n}", n, rng.choice(kinds)) for n in range(1, 9)]
        rng.shuffle(rows)
        open_rows = [{"id": f"t{n}"} for n in range(1, 9)]
        for hold in (False, True):
            result = order(list(rows), s, open_rows, marks, Mock(return_value=0 if hold else 99))
            assert all(c in rows for c in result)
            assert len({c.issue["id"] for c in result}) == len(result)
            if not hold:
                assert sorted(c.issue["id"] for c in result) == sorted(c.issue["id"] for c in rows)


def test_req108_d_order_does_not_mutate_its_input():
    rows = [cand("t1", 1), cand("t2", 0, "review")]
    before = list(rows)
    order(rows, {}, [], [], NO_HOLD)
    assert rows == before


@pytest.mark.parametrize("label", ["stage:review", "awaiting-review"])
def test_req108_d_labels_do_not_make_a_non_review_kind_stage_review(label):
    c = cand("t1", labels=[label, "stage:review", "awaiting-review"])
    assert stage(c, {}, []) == 4
    assert stage(c._replace(kind="review"), {}, []) == 1


def test_req108_d_expedite_does_not_skip_a_hold_for_other_rows():
    """The hold drops only unmarked stage 4; a marked row stays and ranks first."""
    marks = [{"db": "a", "kind": "ticket", "id": "t2", "since": "s"}]
    rows = [cand("t1", 0), cand("t2", 1)]
    result = order(rows, {}, [], marks, Mock(return_value=0))
    assert [c.issue["id"] for c in result] == ["t2"]
    assert app_dispatch.expedite_rank(rows[1], marks, {}) == 0


@pytest.fixture
def serial_loop(monkeypatch, tmp_path):
    """`loop.run` with every pass step replaced by a recorder, at the default max_parallel = 1."""
    import signal

    from beads_orch.app import debt as app_debt
    from beads_orch.app import preflight as pf
    from beads_orch.app.loop import common as loop
    from beads_orch.platform.config import C

    calls: list[str] = []
    st: dict = {"tickets": {}}
    rows = {"a-9": {"id": "a-9", "status": "open", "labels": ["role:r"], "issue_type": "task"}}
    queues = [
        [("a", "develop", [{"id": "a-1"}]), ("a", "main", [{"id": "a-2"}])],
    ]

    def proc(db, i, role, rc, s):
        calls.append(f"ticket {i['id']}")
        rows[i["id"]]["status"] = "closed"

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "reload_if_changed", lambda: None, raising=False)
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "raw", {}, raising=False)
    monkeypatch.setattr(C, "roles", {"r": {"kind": "k"}}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.jobs.KINDS", {"k": proc})
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: None)
    monkeypatch.setattr(pf, "check", lambda c: None)
    monkeypatch.setattr(loop.secrets, "unresolved", lambda raw, service: [])
    monkeypatch.setattr("beads_orch.app.loop.run.write_agent_wrapper", lambda p: None)
    monkeypatch.setattr("beads_orch.app.loop.run.load_plugins", lambda: None)
    monkeypatch.setattr("beads_orch.app.loop.run.ensure_excludes", lambda: None)
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._orphaned_in_progress", lambda skip_tid=None: []
    )
    monkeypatch.setattr("beads_orch.app.loop.run._orphaned_in_progress", lambda skip_tid=None: [])
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._claimed_in_progress", lambda open_by_db=None: []
    )
    monkeypatch.setattr("beads_orch.app.loop.run._claimed_in_progress", lambda open_by_db=None: [])
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._expire_pauses", lambda s, n: None)
    monkeypatch.setattr("beads_orch.app.loop.run._expire_pauses", lambda s, n: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.pause_entries", lambda s, n: {})
    monkeypatch.setattr("beads_orch.app.loop.run.pause_entries", lambda s, n: {})
    monkeypatch.setattr("beads_orch.app.loop.merges._sync_review_requests", lambda s: False)
    monkeypatch.setattr("beads_orch.app.loop.run._sync_review_requests", lambda s: False)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._log_dispatch_hold", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.run._log_dispatch_hold", lambda *a, **k: None)
    for name in ("sync_work_packages", "check_changes", "_prune_expedited", "_rank_triggers"):
        patch_loop(monkeypatch, name, lambda *a, **k: None)
    monkeypatch.setattr(
        "beads_orch.app.loop.merges._merge_queues", lambda s: queues.pop(0) if queues else []
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run._merge_queues", lambda s: queues.pop(0) if queues else []
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges._merge_queue",
        lambda s, db, t, r: calls.append(f"merge {db}:{t}"),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs._merge_queue", lambda s, db, t, r: calls.append(f"merge {db}:{t}")
    )
    monkeypatch.setattr(app_debt, "run_pass", lambda s: calls.append("gate-debt"))
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping._summarize_waiting",
        lambda *a, **k: calls.append("summary"),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs._summarize_waiting", lambda *a, **k: calls.append("summary")
    )
    monkeypatch.setattr("beads_orch.app.specs.sync_specs", lambda s: None)
    monkeypatch.setattr(
        "beads_orch.app.loop.order.read_ready",
        lambda: {"a": [dict(r) for r in rows.values() if r["status"] == "open"]},
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.read_ready",
        lambda: {"a": [dict(r) for r in rows.values() if r["status"] == "open"]},
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.read_ready",
        lambda: {"a": [dict(r) for r in rows.values() if r["status"] == "open"]},
    )
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.notify_human_tasks", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.run.notify_human_tasks", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.order.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.run.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr(
        "beads_orch.app.loop.order.pick_ticket",
        lambda *a, **k: next((("a", r, "r", False) for r in a[3]["a"]), (None,) * 4),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.pick_ticket",
        lambda *a, **k: next((("a", r, "r", False) for r in a[3]["a"]), (None,) * 4),
    )
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: ["a"])
    monkeypatch.setattr(
        loop.pipeline, "tick_repo", lambda s, db, now, **k: calls.append(f"pipeline {db}")
    )
    monkeypatch.setattr(loop.pipeline, "note_start", lambda s: None)
    old = signal.getsignal(signal.SIGINT)
    yield loop, calls
    signal.signal(signal.SIGINT, old)


def test_req263_serial_pass_offers_jobs_in_the_serial_loops_order(serial_loop):
    loop, calls = serial_loop
    run.run(once=True)
    first_pass = calls[: calls.index("ticket a-9") + 1]
    assert first_pass == [
        "merge a:develop",
        "merge a:main",
        "gate-debt",
        "summary",
        "pipeline a",
        "ticket a-9",
    ]


@pytest.fixture
def order_loop(monkeypatch):
    """`loop.dispatch_order` over two repos with stand-ins for config, bd and the memos."""
    from beads_orch.app.loop import common as loop
    from beads_orch.app.loop import order as loop_order
    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "roles", {"r": {"level": "repo", "kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 1}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["a", "b"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["a", "b"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["a", "b"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["a", "b"])
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.order.level_of", lambda db: "repo")
    monkeypatch.setattr("beads_orch.app.loop.order.role_of", lambda i: i.get("role", "r"))
    monkeypatch.setattr("beads_orch.app.loop.recovery.role_of", lambda i: i.get("role", "r"))
    monkeypatch.setattr("beads_orch.app.loop.order.is_epic", lambda i: False)
    monkeypatch.setattr("beads_orch.app.loop.order.held_change", lambda db, tid, s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.held_change", lambda db, tid, s: None)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: logged.append(m))
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: logged.append(m))
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: logged.append(m))
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: logged.append(m))
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: logged.append(m))
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: logged.append(m))
    logged: list[str] = []
    opened: list[str] = []

    def open_issues(db):
        opened.append(db)
        return []

    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", open_issues)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", open_issues)
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", open_issues)
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", open_issues)
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._HELD", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._HELD", _patched)
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._CHANGE_HELD", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._CHANGE_HELD", _patched)
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._WAITING", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._WAITING", _patched)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._WAITING", _patched)
    monkeypatch.setattr(loop_order, "_WIP", None)
    return loop, logged, opened


def row(tid, status="open", labels=(), **fields):
    return {
        "id": tid,
        "status": status,
        "labels": list(labels),
        "issue_type": "task",
        **fields,
    }


def test_req300_dispatch_order_lazy(order_loop):
    loop, _, opened = order_loop
    app_loop_order.C.general["wip_limit"] = (
        0  # a WIP check would read every repo, in next_ticket too
    )
    ready = {"a": [row("a-1"), row("a-2")], "b": [row("b-1")]}
    first = next(loop_order.dispatch_order(frozenset(), None, {}, ready, open_by_db={}))
    assert (first[0], first[1].issue["id"]) == ("a", "a-1")
    assert opened == ["a"]  # same as next_ticket: the second repo is never read
    opened.clear()
    assert loop_order.next_ticket(ready_by_db=ready, s={})[:2] == ("a", ready["a"][0])
    assert opened == ["a"]


def test_req300_quiet_order(order_loop):
    loop, logged, _ = order_loop
    ready = {"a": [row("a-1"), row("a-2")], "b": [row("b-1")]}
    loop._HELD[("a", "x")] = ("k",)
    loop._CHANGE_HELD[("a", "y")] = "c"
    loop._WAITING[("p",)] = ("1",)
    loop_order._WIP = ("w",)
    before = (dict(loop._HELD), dict(loop._CHANGE_HELD), dict(loop._WAITING), loop_order._WIP)
    list(loop_order.dispatch_order(frozenset(), None, {}, ready, open_by_db={}, quiet=True))
    assert logged == []
    assert (loop._HELD, loop._CHANGE_HELD, loop._WAITING, loop_order._WIP) == before


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("label", ("t", "label", "needs-human")),
        ("not-open", ("t", "not-open", "closed")),
        ("provider-paused", ("t", "provider-paused", "pa until 10:00, pb until 11:00")),
        ("sub-tickets", ("t", "sub-tickets", ", ".join(f"t.{n}" for n in range(1, 21)))),
        ("label-and-closed", ("t", "label", "needs-human")),
        (
            "change-blocked",
            ("t", "change-held", "a:chg: branch x exists and orch did not create it"),
        ),
        ("change-conflict", ("t", "change-held", "a:chg: base conflict in a.py, b/c.py")),
    ],
)
def test_req301_skipped_reasons(order_loop, monkeypatch, case, expected):
    loop, _, _ = order_loop
    extra = {
        "label": {"labels": ["needs-human"]},
        "not-open": {"status": "closed"},
        "label-and-closed": {"labels": ["needs-human"], "status": "closed"},
    }
    monkeypatch.setattr("beads_orch.app.loop.order.labels", lambda i: i["labels"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.labels", lambda i: i["labels"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.labels", lambda i: i["labels"])
    monkeypatch.setattr("beads_orch.app.loop.merges.labels", lambda i: i["labels"])
    monkeypatch.setattr("beads_orch.app.loop.run.labels", lambda i: i["labels"])
    if case == "provider-paused":
        monkeypatch.setitem(app_loop_order.C.roles["r"], "tools", ["x", "y"])
        monkeypatch.setattr("beads_orch.app.loop.order.role_tools", lambda rc: rc["tools"])
        monkeypatch.setattr(
            "beads_orch.app.loop.order.provider_of", lambda name: {"x": "pa", "y": "pb"}[name]
        )
    if case == "sub-tickets":
        monkeypatch.setattr(
            "beads_orch.app.loop.order.open_descendants",
            lambda tid, rows: [f"t.{n}" for n in range(1, 26)],
        )
    recs = {
        "change-blocked": {"blocked": "branch x exists and orch did not create it"},
        "change-conflict": {"conflict": ["a.py", "b/c.py"], "blocked": "ignored"},
    }
    if case in recs:
        monkeypatch.setattr(
            "beads_orch.app.loop.order.held_change",
            lambda db, tid, s: change_repo({"specs": {"a:chg": recs[case]}}).get("a", "chg"),
        )
        monkeypatch.setattr(
            "beads_orch.app.loop.merges.held_change",
            lambda db, tid, s: change_repo({"specs": {"a:chg": recs[case]}}).get("a", "chg"),
        )
    rows = [row("t", **extra.get(case, {})), row("n", role="none", status="closed")]
    skipped: list[tuple[str, str, str]] = []
    cands = loop_order.dispatchable(
        "a",
        rows,
        frozenset({"pa", "pb"}),
        {"pa": "10:00", "pb": "11:00"},
        {},
        lambda: [],
        quiet=True,
        skipped=skipped,
    )
    assert cands == []
    assert skipped == [expected]  # the row without a role of this level appends nothing


def test_answer_ticket_goes_ahead_of_older_new_work_and_past_the_wip_hold():
    rows = [cand("t1", 0), cand("t2", 1), cand("q1", 2, "answer")]
    hold = Mock(return_value=0)
    assert [c.issue["id"] for c in order(rows, {}, [], [], hold)] == ["q1"]
    assert [c.issue["id"] for c in order(rows, {}, [], [], NO_HOLD)] == ["q1", "t1", "t2"]


@pytest.mark.parametrize(
    ("marks", "limit", "review"),
    [
        pytest.param([], 2, [], id="no-marks"),
        pytest.param(
            [{"db": "a", "kind": "ticket", "id": "t2", "since": "s"}], 2, [], id="expedite-marks"
        ),
        pytest.param([], 1, ["r1"], id="full-wip-limit"),
    ],
)
def test_order_ready_after_dispatchable_matches_dispatch_order(monkeypatch, marks, limit, review):
    from beads_orch.app.loop import order as loop_order
    from beads_orch.services.admission import AdmissionFacts, Wip

    rows = [cand("t1", 0), cand("t2", 1), cand("t3", 2, "review")]
    monkeypatch.setattr(loop_order, "dispatchable", lambda *a, **k: list(rows))
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: {})
    facts = AdmissionFacts(wip_limit=limit, wip=lambda: Wip(review=tuple(review)))
    monkeypatch.setattr("beads_orch.app.loop.order.admission_facts", lambda s, now, **k: facts)
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.admission_facts", lambda s, now, **k: facts
    )
    monkeypatch.setattr("beads_orch.app.loop.run.admission_facts", lambda s, now, **k: facts)
    s = {"expedited": marks} if marks else {}
    via_loop = [
        c.issue["id"]
        for _, c in loop_order.dispatch_order(
            frozenset(), None, s, {"a": []}, open_by_db={}, quiet=True
        )
    ]
    direct = loop_order.order_ready("a", list(rows), s, [], marks, facts)
    assert via_loop == [c.issue["id"] for c in direct]
