"""REQ-658: the read model builder gathers the graph facts with one list per repo (ADR-0143).

In-process on real temporary repositories with the fake `bd`. Calls are counted at `beads.bd`,
the one door of every `bd` call.
"""

# ruff: noqa: F811  (the `env` fixture is imported, then requested by name)

from __future__ import annotations

import copy
import json

import pytest

from beads_orch import beads
from beads_orch.app import readmodel as builder
from beads_orch.config import all_dbs
from beads_orch.services.flowview import Scope
from beads_orch.services.readmodel import Need
from tests.integration.test_req_approval_head import DB, _ticket, env  # noqa: F401

OTHER = "csaf-pipeline"


@pytest.fixture
def bd_calls(monkeypatch):
    calls: list[tuple[str, tuple]] = []
    real = beads.bd

    def spy(db, *args, **kw):
        calls.append((db, args))
        return real(db, *args, **kw)

    monkeypatch.setattr(beads, "bd", spy)
    return calls


def _of(calls, db, verb):
    return [a for d, a in calls if d == db and a[:1] == (verb,)]


def test_req658_one_list_per_repo(env, bd_calls):  # noqa: F811
    _ticket(env, branch="feature/a")
    env.ws.bd(OTHER, "create", "Other", "-t", "task", "-l", "role:impl-simple")
    bd_calls.clear()

    model = builder.build(env.s, Need.GRAPH | Need.FLOW)

    for db in (DB, OTHER):
        lists = _of(bd_calls, db, "list")
        assert len(lists) == 1 and "--all" in lists[0]
        assert len(_of(bd_calls, db, "show")) <= 1
    assert {i.repo for i in model.graph.instances} >= {DB, OTHER}


def test_req658_failing_repo(env, monkeypatch):  # noqa: F811
    tid, _ = _ticket(env, branch="feature/a")
    real = beads.bd

    def failing(db, *args, **kw):
        if db == OTHER and args[:2] == ("list", "--all"):
            raise RuntimeError("fake bd: forced failure")
        return real(db, *args, **kw)

    monkeypatch.setattr(beads, "bd", failing)

    model = builder.build(env.s, Need.GRAPH | Need.FLOW)

    assert [i.id for i in model.graph.instances if i.repo == DB] == [f"{DB}:{tid}"]
    assert len(model.problems) == 1 and model.problems[0].startswith(f"graph: {OTHER}:")
    assert model.repo(OTHER) is None


def test_req658_unsafe_ids_never_reach_bd_show(env, monkeypatch, bd_calls):  # noqa: F811
    tid, _ = _ticket(env, branch="feature/a")
    real = beads.all_issues

    def rows(db):
        out = copy.deepcopy(real(db))
        if db == DB:
            for tmpl in list(out):
                for bad in ("-evil", "bad id;rm"):
                    out.append({**tmpl, "id": bad})
        return out

    monkeypatch.setattr(beads, "all_issues", rows)
    monkeypatch.setattr(builder, "all_issues", rows)
    bd_calls.clear()

    builder.build(env.s, Need.GRAPH)

    shown = [a for _, a in bd_calls if a[:1] == ("show",)]
    assert all("-evil" not in a and "bad id;rm" not in a for a in shown)
    assert all(not str(x).startswith("-") for a in shown for x in a[1:])
    assert shown and any(tid in a for a in shown)


def test_req658_same_order_and_stages_with_and_without_graph(env):  # noqa: F811
    _ticket(env, branch="feature/a")
    _ticket(env, branch="feature/b")
    env.ws.bd(OTHER, "create", "Other", "-t", "task", "-l", "role:impl-simple")

    plain = builder.build(env.s, Need.FLOW)
    graph = builder.build(env.s, Need.GRAPH | Need.FLOW)

    for db in all_dbs():
        a, b = plain.repo(db), graph.repo(db)
        assert (a.order, a.stages) == (b.order, b.stages)
    assert plain.stages == graph.stages


def test_req658_graph_build_writes_nothing_and_takes_no_lock(env, monkeypatch):  # noqa: F811
    _ticket(env, branch="feature/a")
    before = json.dumps(env.s, sort_keys=True, default=str)
    files = sorted(p for p in env.ws.root.rglob("*") if p.is_file() and ".beads" not in p.parts)
    stamps = {p: p.stat().st_mtime_ns for p in files}
    from beads_orch import state, util

    def refuse(*a, **k):
        raise AssertionError("a lock was taken")

    for mod in (state, util):
        for name in ("lock", "locked", "state_lock", "flock"):
            if hasattr(mod, name):
                monkeypatch.setattr(mod, name, refuse)

    builder.build(env.s, Need.GRAPH | Need.FLOW, scope=Scope())

    assert json.dumps(env.s, sort_keys=True, default=str) == before
    assert {p: p.stat().st_mtime_ns for p in files if p.exists()} == stamps
    assert (
        sorted(p for p in env.ws.root.rglob("*") if p.is_file() and ".beads" not in p.parts)
        == files
    )
