"""REQ-108 (c) and (d), unit part: the pure dispatch order never raises and only reorders."""

from __future__ import annotations

import random
from unittest.mock import Mock

import pytest

from beads_orch import flow
from beads_orch.flow import Candidate, expedite_rank, order, prune, stage

NO_HOLD = Mock(return_value=False)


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
    kept, removed = prune(marks, {}, {}, lambda db, name: True)
    assert kept == []
    assert removed == marks


@pytest.mark.parametrize("expedited", ["x", None, 7])
def test_req108_c_prune_of_a_non_list_removes_it(expedited):
    kept, removed = prune(expedited, {}, {}, lambda db, name: True)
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
    kept, removed = prune([mark], {"a": [{"id": "t"}]}, {}, lambda db, name: True)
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
            result = order(list(rows), s, open_rows, marks, Mock(return_value=hold))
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
    result = order(rows, {}, [], marks, Mock(return_value=True))
    assert [c.issue["id"] for c in result] == ["t2"]
    assert flow.expedite_rank(rows[1], marks, {}) == 0


@pytest.fixture
def serial_loop(monkeypatch, tmp_path):
    """`loop.run` with every pass step replaced by a recorder, at the default max_parallel = 1."""
    import signal

    from beads_orch import loop
    from beads_orch import preflight as pf
    from beads_orch.config import C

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
    monkeypatch.setattr(loop, "KINDS", {"k": proc})
    monkeypatch.setattr(loop, "log", lambda m: None)
    monkeypatch.setattr(pf, "check", lambda c: None)
    monkeypatch.setattr(loop.secrets, "unresolved", lambda raw, service: [])
    monkeypatch.setattr(loop, "write_agent_wrapper", lambda p: None)
    monkeypatch.setattr(loop, "load_plugins", lambda: None)
    monkeypatch.setattr(loop, "ensure_excludes", lambda: None)
    monkeypatch.setattr(loop, "_orphaned_in_progress", lambda skip_tid=None: [])
    monkeypatch.setattr(loop, "load_state", lambda: st)
    monkeypatch.setattr(loop, "save_state", lambda s: None)
    monkeypatch.setattr(loop, "_expire_pauses", lambda s, n: None)
    monkeypatch.setattr(loop, "pause_entries", lambda s, n: {})
    monkeypatch.setattr(loop, "_log_dispatch_hold", lambda *a, **k: None)
    for name in ("sync_work_packages", "check_changes", "_prune_expedited", "_rank_triggers"):
        monkeypatch.setattr(loop, name, lambda *a, **k: None)
    monkeypatch.setattr(loop, "_merge_queues", lambda s: queues.pop(0) if queues else [])
    monkeypatch.setattr(loop, "_merge_queue", lambda s, db, t, r: calls.append(f"merge {db}:{t}"))
    monkeypatch.setattr(loop, "_gate_debt", lambda s: calls.append("gate-debt"))
    monkeypatch.setattr(loop, "_summarize_waiting", lambda *a, **k: calls.append("summary"))
    monkeypatch.setattr(loop.specs, "sync_specs", lambda s: None)
    monkeypatch.setattr(
        loop, "read_ready", lambda: {"a": [dict(r) for r in rows.values() if r["status"] == "open"]}
    )
    monkeypatch.setattr(loop, "notify_human_tasks", lambda *a: None)
    monkeypatch.setattr(loop, "issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr(
        loop,
        "next_ticket",
        lambda *a, **k: next((("a", r, "r") for r in a[3]["a"]), (None, None, None)),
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
    loop.run(once=True)
    first_pass = calls[: calls.index("ticket a-9") + 1]
    assert first_pass == [
        "merge a:develop",
        "merge a:main",
        "gate-debt",
        "summary",
        "pipeline a",
        "ticket a-9",
    ]
