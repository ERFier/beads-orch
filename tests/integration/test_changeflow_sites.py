"""The flow engine makes the change-level transitions of the legacy sites (ADR-0161, REQ-688).

`specs.sync_specs`, `specs.plan_change`, `gitops.finish_closed_replans` and the merge service
report outcomes to `app.changeflow.fire`; the finishes, the archive filing and the change merge
start are the registered effects of the edges. The `bd` calls are stand-ins, git is real.
"""

from __future__ import annotations

import itertools

import pytest

from beads_orch.app import changeflow, gitops, specs, ticketflow
from beads_orch.app import propagation as flag_worker
from beads_orch.core import flowdef as core_flowdef
from beads_orch.core.flow import FlowState, Transition
from beads_orch.core.units import ChangeRecord, UnitKind, UnitRef
from beads_orch.platform.config import C
from beads_orch.services import flowengine
from beads_orch.store.changes import changes
from tests.integration.test_change_merge import env, g, replan  # noqa: F401
from tests.integration.test_change_merge import env as change_env  # noqa: F401
from tests.integration.test_merge_service import published  # noqa: F401

pytestmark = pytest.mark.component("change")

K = "db:x"
CHANGE = UnitRef(UnitKind.CHANGE, "db", "x")


def _moves(seen, key="x"):
    return [
        f"{e.before}>{e.after}" for e in seen if e.NAME == "UnitTransitioned" and e.unit.key == key
    ]


@pytest.fixture
def folder(change_env, published, monkeypatch):  # noqa: F811
    """A change `db:x` (Spec Kit, tickets closed) and the `bd` stand-ins of `sync_specs`."""
    e = change_env
    ticketflow.reset()
    e.published = published
    e.created = []
    e.rec.clear()  # no integration branch and no change merge until a test asks for them
    e.rec.update(
        epic="epic", format="speckit", tickets={"epic.1": [], "epic.2": []}, node="tickets"
    )
    prios = {"epic": 2, "epic.1": 1, "epic.2": 3}
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr(
        "beads_orch.app.specs._closed", lambda repo, tid: tid not in ("epic", "epic.9")
    )
    monkeypatch.setattr("beads_orch.app.specs._late_children", lambda repo, r, cache: [])
    monkeypatch.setattr("beads_orch.adapters.specs._late_children", lambda repo, r, cache: [])
    monkeypatch.setattr("beads_orch.app.specs.all_issues", lambda repo: [])
    monkeypatch.setattr("beads_orch.adapters.specs.all_issues", lambda repo: [])
    monkeypatch.setattr("beads_orch.app.specs.level_of", lambda repo: "repo")
    monkeypatch.setattr("beads_orch.app.specs.change_label", lambda ref: None)
    monkeypatch.setattr("beads_orch.adapters.specs.change_label", lambda ref: None)
    monkeypatch.setattr(
        "beads_orch.app.specs.issue",
        lambda db, tid: {"id": tid, "status": "open", "priority": prios[tid]},
    )
    monkeypatch.setattr(
        "beads_orch.adapters.specs.issue",
        lambda db, tid: {"id": tid, "status": "open", "priority": prios[tid]},
    )
    monkeypatch.setattr(flag_worker, "issue", lambda db, tid: {"id": tid, "priority": prios[tid]})
    monkeypatch.setattr(flag_worker, "publish_created", lambda *a, **k: None)
    monkeypatch.setattr(
        "beads_orch.app.specs.bd_close", lambda db, tid, why: e.closed.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.specs.ensure_ticket",
        lambda db, key, title, desc, lbls, prio, *a, **k: e.created.append(prio) or "epic.9",
    )
    e.s["specs"] = {K: e.rec}
    return e


def _unit(e):
    return changes(e.s).get("db", "x")


def test_req688_tickets_done_without_archive_or_integration(folder):
    e = folder
    specs.sync_specs(e.s)
    assert _moves(e.published) == ["tickets>done"]
    assert e.closed == [("epic", "All tickets of the spec folder are merged")]
    assert _unit(e).node == "done" and e.rec["done"] is True
    closed = [x for x in e.published if x.NAME == "UnitClosed"]
    assert [(str(x.unit), x.outcome) for x in closed] == [("change:db:x", "finished")]
    specs.sync_specs(e.s)  # a finished change is not picked again
    assert _moves(e.published) == ["tickets>done"] and len(e.closed) == 1


def test_req688_openspec_change_files_its_archive(folder):
    e = folder
    e.rec["format"] = "openspec"
    specs.sync_specs(e.s)
    assert e.created == [1]  # the change merge priority: the highest of the change
    assert _moves(e.published) == ["tickets>archive"]
    unit = _unit(e)
    assert unit.node == "archive"
    assert (unit.archive.ticket, unit.archive.node) == ("epic.9", "start")
    specs.sync_specs(e.s)  # the archive ticket is still open: nothing moves, nothing is filed
    assert e.created == [1] and _moves(e.published) == ["tickets>archive"]


def test_req688_archived_change_with_an_integration_branch(folder, monkeypatch):
    e = folder
    e.rec.update(format="openspec", node="archive", archive_ticket="a-1", integration=True)
    e.rec["integration_branch"] = "feature/x"
    monkeypatch.setattr(
        "beads_orch.app.specs._closed", lambda repo, tid: tid not in ("epic", "epic.9")
    )
    started = []
    monkeypatch.setattr(
        "beads_orch.app.gitops.merge_or_hold", lambda db, i, s: started.append(i["id"])
    )
    specs.sync_specs(e.s)
    assert started == ["epic"] and _moves(e.published) == ["archive>change-merge"]
    assert _unit(e).node == "change-merge" and e.rec["change_merge"] == "pending"
    specs.sync_specs(e.s)  # a change merge that waits starts no second one
    assert started == ["epic"] and _moves(e.published) == ["archive>change-merge"]


def test_req688_change_merge_done(folder):
    e = folder
    e.rec.update(node="change-merge", integration=True, integration_branch="feature/x")
    e.rec["change_merge"] = "pending"
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert _moves(e.published) == ["change-merge>done"]
    assert _unit(e).node == "done" and e.rec["done"] is True
    assert g(e.repo, "branch", "--list", "feature/x") == ""


def test_req688_late_child(folder, monkeypatch):
    e = folder
    monkeypatch.setattr("beads_orch.app.specs._late_children", lambda repo, r, cache: ["epic.5"])
    monkeypatch.setattr(
        "beads_orch.adapters.specs._late_children", lambda repo, r, cache: ["epic.5"]
    )
    specs.sync_specs(e.s)
    unit = _unit(e)
    assert unit.node == "tickets" and unit.archive.waiting_for == ("epic.5",)
    assert _moves(e.published) == [] and e.closed == []


def test_req688_mini_change_closed_without_a_merge(replan, published, monkeypatch):  # noqa: F811
    e = replan
    ticketflow.reset()
    e.s["tickets"]["db:x-7"]["node"] = "replan"
    gitops.finish_closed_replans("db", e.s, lambda t: t == "x-7")
    assert _moves(published, "replan/x-7") == ["tickets>done"]
    assert _moves(published, "x-7") == ["replan>closed"]  # the epic's `replan-done` stays
    assert e.rec["done"] is True and g(e.repo, "branch", "--list", "fix/replan-x-7")
    assert "db:replan/x-7: x-7 closed without a merge; fix/replan-x-7 kept" in e.logs


def _eid(edge):
    return f"{edge.frm}>{edge.to}:{edge.label}"


def _taking_flags(edge, rule):
    """The flags with which the engine takes `edge` for its outcome."""
    machine = ticketflow.engine("change")
    for n in range(4):
        for combo in itertools.combinations(("openspec", "integration", "security-review"), n):
            got = machine.fire(FlowState("change", edge.frm, {}), rule.outcome, frozenset(combo))
            if isinstance(got, Transition) and got.edge.id == _eid(edge):
                return combo
    raise AssertionError(f"no flags take {edge.frm}>{edge.to}:{edge.label}")


@pytest.mark.parametrize(
    "edge", core_flowdef.engine_edges("change"), ids=lambda e: f"{e.frm}>{e.to}"
)
def test_req688_every_change_edge_is_taken_once(edge, monkeypatch, tmp_path):
    from beads_orch.app import events
    from beads_orch.store import state

    seen: list = []
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    monkeypatch.setattr(events, "publish", lambda *x: seen.extend(x))
    ticketflow.reset()
    for key in [k for k in changeflow.EFFECTS if k[0] == "change"]:
        monkeypatch.setitem(changeflow.EFFECTS, key, changeflow.NONE)  # the sites are tested above
    rule = flowengine._CHANGE_RULES[_eid(edge)]
    flags = _taking_flags(edge, rule)
    s = state.load_state()
    changes(s).put(ChangeRecord(CHANGE, node=edge.frm, epic="e-1"))
    moved = changeflow.fire(s, CHANGE, rule.outcome, flags=flags)
    assert moved is not None and moved.edge.id == _eid(edge)
    assert [(e.before, e.after) for e in seen] == [(edge.frm, edge.to)]
    assert changes(s).get("db", "x").node == edge.to
