"""The WIP hold counts running new work and spends free places per pass (REQ-109, REQ-548)."""

from __future__ import annotations

import copy

import pytest

from beads_orch.app import admission
from beads_orch.app import dispatch as app_dispatch
from beads_orch.app.loop import jobs, order
from beads_orch.app.loop import jobs as app_loop_jobs
from beads_orch.core import dispatch
from beads_orch.platform.config import C
from beads_orch.platform.config import key as config_key
from beads_orch.services.admission import AdmissionFacts
from beads_orch.store.state import is_new
from beads_orch.store.state import runs as state_runs

DB = "db"
HOLD_LINE = "new work waits: {} in review, 0 queued for merge, {} new running, wip_limit {}"


class World:
    def __init__(self) -> None:
        self.labels: dict[str, set[str]] = {}
        self.state_runs: dict = {}
        self.logs: list[str] = []
        self.kinds: dict[str, str] = {}

    def add(self, tid: str, *labels: str, kind: str = "work") -> None:
        self.labels[tid] = set(labels)
        self.kinds[tid] = kind

    def order(self, ready: list[str], s=None, started=frozenset()):
        rows = {DB: [{"id": t} for t in ready]}
        return [
            c.issue["id"]
            for _, c in order.dispatch_order(
                frozenset(), None, s, rows, open_by_db={}, started=started
            )
        ]


@pytest.fixture
def world(monkeypatch):
    w = World()
    monkeypatch.setattr(C, "general", {"wip_limit": 2}, raising=False)
    monkeypatch.setattr(order, "_WIP", None)
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: [DB])
    monkeypatch.setattr(
        "beads_orch.app.loop.order.open_issues", lambda db: [{"id": t} for t in w.labels]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.open_issues", lambda db: [{"id": t} for t in w.labels]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.open_issues", lambda db: [{"id": t} for t in w.labels]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.open_issues", lambda db: [{"id": t} for t in w.labels]
    )
    monkeypatch.setattr("beads_orch.app.loop.order.log", w.logs.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", w.logs.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", w.logs.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", w.logs.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", w.logs.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", w.logs.append)
    monkeypatch.setattr(
        "beads_orch.app.loop.order.load_state", lambda: {"runs": copy.deepcopy(w.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.load_state", lambda: {"runs": copy.deepcopy(w.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.load_state", lambda: {"runs": copy.deepcopy(w.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.load_state", lambda: {"runs": copy.deepcopy(w.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.load_state", lambda: {"runs": copy.deepcopy(w.state_runs)}
    )
    monkeypatch.setattr(
        admission, "has_label", lambda db, x, lb: lb in w.labels.get(x["id"], set())
    )

    def facts(s, now, **k):
        """The facts of the world: its labels and runs, the configured limit."""
        rows = {DB: [{"id": t} for t in w.labels]}
        return AdmissionFacts(
            wip_limit=C.general.get("wip_limit", 2),
            wip=lambda: admission.count_wip(rows, copy.deepcopy(w.state_runs)),
        )

    monkeypatch.setattr("beads_orch.app.loop.order.admission_facts", facts)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.admission_facts", facts)
    monkeypatch.setattr("beads_orch.app.loop.run.admission_facts", facts)

    def dispatchable(db, rows, *a, **k):
        return [
            dispatch.Candidate(db, {"id": r["id"]}, "r", w.kinds[r["id"]], n, None)
            for n, r in enumerate(rows)
        ]

    monkeypatch.setattr(order, "dispatchable", dispatchable)
    monkeypatch.setattr("beads_orch.app.loop.order.is_epic", lambda i: False)
    return w


def _reviews(w: World, n: int, label: str = "awaiting-review") -> None:
    for k in range(n):
        w.add(f"r{k}", label, kind="none")


def test_req109_new_work_waits_for_reviews(world):
    _reviews(world, 3)
    world.add("n1")
    assert world.order(["n1"]) == []
    assert world.logs == [HOLD_LINE.format(3, 0, 2)]


def test_req109_limit_reached_by_waiting_tickets(world):
    _reviews(world, 2)
    world.add("n1")
    world.add("n2")
    assert world.order(["n1"]) == []
    assert world.order(["n1", "n2"]) == []


def test_req109_burst_after_a_merge_starts_one_per_pass(world):
    _reviews(world, 1, "ready-to-merge")
    for t in ("n1", "n2", "n3"):
        world.add(t)
    started: set[str] = set()
    picked = []
    while True:  # the scheduler asks once per start
        got = world.order(["n1", "n2", "n3"], started=frozenset(started))
        if not got:
            break
        picked.append(got[0])
        started.add(config_key(DB, got[0]))
        assert len(picked) < 5
    assert len(picked) == 1
    # the next pass: the started ticket runs with new set, so nothing else starts
    world.state_runs = {"j1": {"kind": "ticket", "db": DB, "tid": picked[0], "new": True}}
    assert world.order(["n2", "n3"]) == []


def test_req109_rework_still_runs_while_held(world):
    _reviews(world, 3)
    world.add("n1")
    world.add("w1")
    s = {"tickets": {f"{DB}:w1": {"attempts": 1}}}
    assert world.order(["n1", "w1"], s=s) == ["w1"]


def test_req109_limit_off_starts_new_work(world):
    C.general["wip_limit"] = 0
    _reviews(world, 5)
    world.add("n1")
    assert world.order(["n1"]) == ["n1"]
    world.add("n2")
    assert world.order(["n1", "n2"]) == ["n1", "n2"]


def test_req109_hold_is_logged_once_per_change_of_the_counted_set(world):
    _reviews(world, 2)
    world.add("n1")
    world.order(["n1"])
    world.order(["n1"])
    assert world.logs == [HOLD_LINE.format(2, 0, 2)]
    world.state_runs = {"j1": {"kind": "ticket", "db": DB, "tid": "x", "new": True}}
    world.order(["n1"])
    assert world.logs[-1] == HOLD_LINE.format(2, 1, 2)
    assert len(world.logs) == 2


def test_req548_counted_once_as_waiting(world):
    _reviews(world, 1)
    world.state_runs = {"j1": {"kind": "ticket", "db": DB, "tid": "r0", "new": True}}
    got = admission.count_wip({DB: [{"id": "r0"}]}, state_runs({"runs": world.state_runs}))
    assert got == admission.Wip(review=(f"{DB}:r0",))
    world.add("n1")
    assert world.order(["n1"]) == ["n1"]  # 1 of 2 places used, not 2


def test_req548_older_state_entry_is_not_new(world):
    entry = {"kind": "ticket", "db": DB, "tid": "x", "pid": 1, "started": "t", "merging": None}
    assert not is_new(entry)
    assert "j" in state_runs({"runs": {"j": entry}})
    world.state_runs = {"j": entry}
    _reviews(world, 1)
    world.add("n1")
    assert world.order(["n1"]) == ["n1"]


@pytest.fixture
def job(monkeypatch):
    seen: list[dict] = []
    st: dict = {}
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
    monkeypatch.setattr("beads_orch.app.loop.jobs.adopt", lambda *a: None)
    monkeypatch.setattr(C, "roles", {"r": {"kind": "k"}}, raising=False)

    def proc(db, i, role, rc, s):
        seen.append(copy.deepcopy(s["runs"]["j1"]))

    monkeypatch.setitem(app_loop_jobs.KINDS, "k", proc)
    return seen, st


@pytest.mark.parametrize(
    ("kind", "rework", "expect_new"),
    [
        ("work", False, True),
        ("review", False, False),
        ("answer", False, False),
        ("work", True, False),
    ],
)
def test_req548_job_marks_only_stage_four_starts(job, kind, rework, expect_new):
    seen, st = job
    s = {"tickets": {f"{DB}:t1": {"sendbacks": 1}}} if rework else {}
    cand = dispatch.Candidate(DB, {"id": "t1"}, "r", kind, 0, None)
    new = app_dispatch.stage(cand, s, []) == 4
    jobs._run_ticket_job(DB, {"id": "t1"}, "r", "j1", new=new)
    assert ("new" in seen[0]) is expect_new
    assert (seen[0].get("new") is True) is expect_new
    assert "j1" not in st["runs"]  # removed at the end


def test_req548_expedited_new_work_counts(world, job, monkeypatch):
    _reviews(world, 1)
    world.add("e1")
    world.add("n1")
    s = {"expedited": [{"db": DB, "kind": "ticket", "id": "e1", "since": "now"}]}
    monkeypatch.setattr(
        "beads_orch.app.loop.order.load_state", lambda: {"runs": copy.deepcopy(world.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.load_state",
        lambda: {"runs": copy.deepcopy(world.state_runs)},
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.load_state", lambda: {"runs": copy.deepcopy(world.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.load_state", lambda: {"runs": copy.deepcopy(world.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.load_state", lambda: {"runs": copy.deepcopy(world.state_runs)}
    )
    rows = {DB: [{"id": "e1"}]}
    db, issue, role, new = order.pick_ticket(None, None, s, rows, open_by_db={})
    assert (db, issue["id"], new) == (DB, "e1", True)  # expedited start is marked
    live: dict = {}
    run_state = {"runs": {}}

    def proc(db, i, role, rc, st):
        live.update(copy.deepcopy(st["runs"]["j1"]))

    monkeypatch.setitem(app_loop_jobs.KINDS, "k", proc)
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: run_state)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: run_state)
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: run_state)
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: run_state)
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: run_state)
    jobs._run_ticket_job(db, issue, role, "j1", new=new)
    assert live["new"] is True
    # while e1 runs: 1 waiting + 1 running new = limit 2, an unrelated new ticket waits
    world.state_runs = {"j1": live}
    monkeypatch.setattr(
        "beads_orch.app.loop.order.load_state", lambda: {"runs": copy.deepcopy(world.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.load_state",
        lambda: {"runs": copy.deepcopy(world.state_runs)},
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.load_state", lambda: {"runs": copy.deepcopy(world.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.load_state", lambda: {"runs": copy.deepcopy(world.state_runs)}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.load_state", lambda: {"runs": copy.deepcopy(world.state_runs)}
    )
    assert world.order(["n1"]) == []
    assert world.logs[-1] == HOLD_LINE.format(1, 1, 2)


QUEUED = "new work waits: {} in review, {} queued for merge{}, 0 new running, wip_limit 2"


def _merging(world, tid):
    world.state_runs = {"m1": {"kind": "merge", "db": DB, "tid": tid, "merging": tid}}


def test_req576_queued_merge_counts(world):
    _reviews(world, 1)
    world.add("u", "ready-to-merge", kind="none")
    world.add("v", "ready-to-merge", kind="none")
    world.add("n1")
    _merging(world, "u")
    assert world.order(["n1"]) == []
    assert world.logs == [QUEUED.format(1, 1, " (+1 merging, not counted)")]


def test_req576_human_wait_counts(world):
    world.add("u", "ready-to-merge", kind="none")
    world.add("v", "ready-to-merge", kind="none")
    world.add("n1")
    assert world.order(["n1"]) == []
    assert world.logs == [QUEUED.format(0, 2, "")]


def test_req576_merging_ticket_not_counted(world):
    _reviews(world, 1)
    world.add("t", "ready-to-merge", kind="none")
    world.add("n1")
    _merging(world, "t")
    assert world.order(["n1"]) == ["n1"]
    assert world.logs == []


def test_req576_hold_logged_again_when_the_merging_set_changes(world):
    _reviews(world, 1)
    world.add("u", "ready-to-merge", kind="none")
    world.add("v", "ready-to-merge", kind="none")
    world.add("n1")
    world.order(["n1"])
    world.order(["n1"])
    assert world.logs == [QUEUED.format(1, 2, "")]
    _merging(world, "u")
    world.order(["n1"])
    assert world.logs[-1] == QUEUED.format(1, 1, " (+1 merging, not counted)")
    assert len(world.logs) == 2
