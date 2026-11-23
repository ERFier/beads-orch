"""REQ-614, REQ-615: the read model builder gathers every fact once and writes nothing.

In-process on real temporary repositories with the fake `bd` (ADR-0132). Reads are counted at
`beads.bd`, the one door of every `bd` call, and at the tip reader the builder calls.
"""

# ruff: noqa: F811  (the `env` fixture is imported, then requested by name)

from __future__ import annotations

import copy
import json
from collections import Counter

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.beads.bd import label_add
from beads_orch.app import approval
from beads_orch.app import readmodel as builder
from beads_orch.app.admission import set_drain
from beads_orch.app.kinds import common as kinds
from beads_orch.platform.config import C
from beads_orch.services.readmodel import Need, WaitReason
from beads_orch.store.state import load_state
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_req_approval_head import (  # noqa: F401
    DB,
    SPEC,
    _change,
    _ticket,
    env,
)

pytestmark = pytest.mark.component("dispatch")


@pytest.fixture
def bd_calls(monkeypatch):
    """Every `bd` call as (db, argv), counted before the pass cache."""
    calls: list[tuple[str, tuple]] = []
    real = beads.bd

    def spy(db, *args, **kw):
        calls.append((db, args))
        return real(db, *args, **kw)

    monkeypatch.setattr(beads, "bd", spy)
    return calls


def _view(model, tid):
    return next(t for t in model.repo(DB).tickets if t.id == tid)


def test_req614_marker_computed_once(env, monkeypatch):  # noqa: F811
    """A ready change epic that is a ticket row and the epic of a change reads its tip once."""
    C.repos[DB]["require_approval"] = True
    eid, _, tip = _change(env)
    label_add(DB, eid, "ready-to-merge")
    tips: list[str] = []
    real = builder.approval_tip

    def spy(db, tid, x, s):
        tips.append(tid)
        return real(db, tid, x, s)

    monkeypatch.setattr(builder, "approval_tip", spy)

    model = builder.build(env.s, Need.CLOSED, repo=DB)

    assert tips == [eid]
    change = next(c for c in model.repo(DB).changes if c.epic == eid)
    assert change.epic_approval == _view(model, eid).approval
    assert change.epic_approval.tip == tip and change.epic_approval.needs_human is True


@pytest.mark.parametrize(
    ("need", "shows", "tools"),
    [(Need.CLOSED, 0, 0), (Need.TOOLS, 0, 1), (Need.WAITING, 1, 0)],
)
def test_req614_reads_each_repo_once_and_gathers_extras_only_when_asked(
    env,
    monkeypatch,
    bd_calls,
    need,
    shows,
    tools,  # noqa: F811
):
    """Open, ready and closed rows are read once per repo; `bd show` for blockers only with
    `Need.WAITING`; a tool choice only with `Need.TOOLS` (status needs neither)."""
    blocked, _ = _ticket(env, branch="feature/a")
    blocker, _ = _ticket(env, branch="feature/b")
    beads.dep_add(DB, blocked, blocker, "blocks")
    picked: list[str] = []
    real = kinds.pick_tool
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.pick_tool",
        lambda *a, **k: picked.append(a[2]) or real(*a, **k),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.pick_tool",
        lambda *a, **k: picked.append(a[2]) or real(*a, **k),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.pick_tool",
        lambda *a, **k: picked.append(a[2]) or real(*a, **k),
    )
    bd_calls.clear()

    model = builder.build(env.s, need)

    reads = Counter((db, args) for db, args in bd_calls)
    assert reads and set(reads.values()) == {1}
    assert sum(1 for _, a in bd_calls if a[:1] == ("show",)) == shows
    assert len(picked) == tools
    assert model.repo(DB) is not None


def test_req615_a_slot_unit_without_a_record_is_an_unplanned_change_holding_its_slot(  # noqa: F811
    env, monkeypatch
):
    monkeypatch.setattr(C, "pipelines", {DB: {"max_changes": 2}}, raising=False)
    name = "y"
    env.s["pipeline"] = {
        DB: {
            "in_flight": [
                {
                    "name": name,
                    "key": f"{DB}:openspec/changes/{name}",
                    "change_ticket": None,
                    "plan": "plan-1",
                    "run": "0123456789ab",
                }
            ]
        }
    }

    model = builder.build(env.s, Need.NONE, repo=DB)

    (view,) = [c for c in model.repo(DB).changes if c.name == name]
    assert (view.state, view.slot, view.epic) == ("unplanned", "holding", "")


def test_req615_a_change_record_gives_its_state_epic_and_members(env):  # noqa: F811
    eid, name, _ = _change(env)
    env.s["specs"][SPEC]["change_merge"] = "pending"

    model = builder.build(env.s, Need.NONE, repo=DB)

    (view,) = [c for c in model.repo(DB).changes if c.epic == eid]
    assert (view.state, view.branch, view.slot) == ("merge-pending", name, "none")
    assert view.open_members == ()


def test_req618_build_carries_stored_decision(env):  # noqa: F811
    C.repos[DB]["require_approval"] = "policy"
    tid, tip = _ticket(env)
    label_add(DB, tid, "ready-to-merge")
    entry = {
        "v": 1,
        "human": True,
        "score": 3,
        "threshold": 2,
        "rules": [],
        "contributions": [],
        "fingerprint": {"tip": tip, "config": "c"},
    }
    repo = ticket_repo(env.s)
    repo.put(repo.ticket(DB, tid).evolve(approval=entry))
    stored = approval.stored(env.s, DB, tid)
    assert stored is not None

    model = builder.build(env.s, Need.CLOSED, repo=DB)

    assert _view(model, tid).approval.decision == stored
    assert _view(model, tid).approval.decision["score"] == 3


def test_req614_build_leaves_state_json_byte_identical(env):  # noqa: F811
    C.repos[DB]["require_approval"] = "policy"
    tid, _ = _ticket(env)
    eid, _, _ = _change(env)
    for t in (tid, eid):
        label_add(DB, t, "ready-to-merge")
    env.s["expedited"] = [{"kind": "ticket", "db": DB, "id": tid}]
    C.state_file.parent.mkdir(parents=True, exist_ok=True)
    C.state_file.write_text(json.dumps(env.s, indent=2), encoding="utf-8")
    before = C.state_file.read_bytes()
    s = load_state()
    snapshot = copy.deepcopy(dict(s))

    builder.build(s, Need.CLOSED | Need.WAITING | Need.TOOLS)

    assert C.state_file.read_bytes() == before
    assert dict(s) == snapshot


def test_req615_build_names_slot_units_and_keeps_the_slot_order(env, monkeypatch):  # noqa: F811
    from beads_orch.app import admission as slots

    monkeypatch.setattr(C, "pipelines", {DB: {"max_changes": 2}}, raising=False)
    env.s["specs"] = {
        f"{DB}:replan/app-7": {"format": "replan", "epic": "app-8"},
        f"{DB}:bug-batch/gate-output": {
            "format": "bugs",
            "epic": "app-3",
            "tickets": {},
            "slot": "waiting",
            "slot_since": "2026-11-01T10:00:00Z",
        },
        f"{DB}:bug-batch/late": {
            "format": "bugs",
            "epic": "app-4",
            "tickets": {},
            "slot": "waiting",
            "slot_since": "2026-11-01T09:00:00Z",
        },
    }

    repo = builder.build(env.s, Need.NONE, repo=DB).repo(DB)

    name_of = {c.ref: c.slot_name for c in repo.changes}
    held = [u.name for u in slots.units(env.s, DB)]
    queue = [u.name for u in sorted(slots.waiting(env.s, DB), key=slots._rank)]
    assert [name_of[r] for r in repo.holding] == held == ["replan-app-7"]
    assert [name_of[r] for r in repo.waiting] == queue == ["bugs-late", "bugs-gate-output"]


def _waiting(model, tid):
    return _view(model, tid).waiting


def test_req616_drain_refusal_is_the_skip_reason_before_wip(env):  # noqa: F811
    """With a drain set, a new ticket reports the drain refusal, not the WIP wait."""
    tid, _ = _ticket(env, branch="feature/d")
    set_drain(env.s, "me", "going down")

    model = builder.build(env.s, Need.WAITING, repo=DB)

    assert _waiting(model, tid) == WaitReason("drain", "drain")


def test_req616_wip_detail_counts_review_and_running_new(env):  # noqa: F811
    """The WIP wait names the counted work: 1 in review, 1 new running, wip_limit 2."""
    reviewed, _ = _ticket(env, branch="feature/r")
    running, _ = _ticket(env, branch="feature/n")
    waiting, _ = _ticket(env, branch="feature/w")
    label_add(DB, reviewed, "awaiting-review")
    env.s["runs"] = {"j": {"kind": "ticket", "db": DB, "tid": running, "new": True}}
    C.general["wip_limit"] = 2

    model = builder.build(env.s, Need.WAITING, repo=DB)

    assert _waiting(model, waiting) == WaitReason(
        "wip", "1 in review, 0 queued for merge, 1 new running, wip_limit 2"
    )
