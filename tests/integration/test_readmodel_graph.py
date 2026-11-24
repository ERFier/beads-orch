"""REQ-658: the read model builder gathers the graph facts with one list per repo (ADR-0143).

In-process on real temporary repositories with the fake `bd`. Calls are counted at `beads.bd`,
the one door of every `bd` call.
"""

# ruff: noqa: F811  (the `env` fixture is imported, then requested by name)

from __future__ import annotations

import copy
import json

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import readmodel as builder
from beads_orch.platform.config import all_dbs
from beads_orch.services.flowview import Scope
from beads_orch.services.readmodel import Need
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_req_approval_head import DB, _ticket, env  # noqa: F401
from tests.integration.test_req_merge_mechanics import g

pytestmark = pytest.mark.component("ops")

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
    from beads_orch.platform import util
    from beads_orch.store import state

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


def test_req658_graph_makes_only_reading_calls(env, bd_calls, monkeypatch):  # noqa: F811
    import subprocess

    git_cmds: list[list[str]] = []
    real_run, real_popen = subprocess.run, subprocess.Popen

    def note(cmd):
        if isinstance(cmd, (list, tuple)) and cmd and str(cmd[0]).rsplit("/", 1)[-1] == "git":
            git_cmds.append([str(c) for c in cmd[1:]])

    def run(cmd, *a, **k):
        note(cmd)
        return real_run(cmd, *a, **k)

    class Popen(real_popen):  # type: ignore[misc, valid-type]
        def __init__(self, cmd, *a, **k):
            note(cmd)
            super().__init__(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", Popen)
    tid = env.ws.bd(DB, "create", "Ready", "-t", "task", "-l", "role:impl-simple,ready-to-merge")[
        "id"
    ]
    g(env.repo, "branch", "feature/a", "develop")
    repo = ticket_repo(env.s)
    repo.put(repo.ticket(DB, tid).evolve(branch="feature/a"))
    bd_calls.clear()
    env.rec.calls.clear()
    git_cmds.clear()

    model = builder.build(env.s, Need.GRAPH | Need.FLOW, scope=Scope())

    assert {i.id for i in model.graph.instances} >= {f"{DB}:{tid}"}
    assert {a[0] for _, a in bd_calls} <= {"list", "ready", "show"}
    assert all("--all" in a for _, a in bd_calls if a[0] == "list")
    assert git_cmds and {c[0] for c in git_cmds} == {"rev-parse"}
    assert {args[0] for args, _ in env.rec.calls} <= {"rev-parse"}


def test_req434_malformed_journal_lines_are_dropped_from_path(env):  # noqa: F811
    from beads_orch.platform import journal

    tid, _ = _ticket(env, branch="feature/a")
    good = {
        "v": journal.SCHEMA_VERSION,
        "type": "agent",
        "ticket": tid,
        "repo": DB,
        "kind": "work",
        "start": "2026-10-31T01:00:00Z",
        "end": "2026-10-31T01:02:00Z",
        "duration_s": 120,
        "outcome": "done",
    }
    bad = [
        {**good, "duration_s": -5},
        {**good, "duration_s": "120"},
        {**good, "duration_s": True},
        {**good, "ticket": 7},
        {**good, "start": ["x"]},
        {**good, "repo": {"a": 1}},
        [1, 2],
    ]
    p = journal.path()
    p.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(
        [json.dumps(b) for b in bad]
        + [
            "{not json",
            '{"duration_s": NaN, "type": "agent"}',
            json.dumps({**good, "duration_s": 1e999}),
        ]
        + [json.dumps(good)]
    )
    p.write_text(text + "\n", encoding="utf-8")

    model = builder.build(env.s, Need.GRAPH | Need.FLOW, scope=Scope())

    inst = next(i for i in model.graph.instances if i.id == f"{DB}:{tid}")
    assert inst.path is not None and len(inst.path) == 1
    assert dict(inst.path[0])["duration_s"] == 120


def test_req666_builder_passes_the_record_node(env):  # noqa: F811
    tid, _ = _ticket(env, branch="feature/a")
    repo = ticket_repo(env.s)
    repo.put(repo.ticket(DB, tid).evolve(node="human-approval"))
    env.ws.bd(OTHER, "create", "Other", "-t", "task", "-l", "role:impl-simple")

    model = builder.build(env.s, Need.GRAPH, scope=Scope())

    steps = {i.id: i.step for i in model.graph.instances}
    assert steps[f"{DB}:{tid}"] == "ticket:human-approval"
    assert [s for i, s in steps.items() if i.startswith(f"{OTHER}:")] == ["ticket:start"]


def test_req690_builder_passes_change_and_archive_nodes(env):  # noqa: F811
    tid, _ = _ticket(env, branch="feature/a")
    arc = env.ws.bd(DB, "create", "Archive x", "-t", "task", "-l", "role:spec-archive")["id"]
    epic = env.ws.bd(DB, "create", "Change x", "-t", "epic", "-l", "change:x")["id"]
    env.s["specs"] = {
        f"{DB}:openspec/changes/x": {
            "change_ticket": epic,
            "node": "change-merge",
            "archive_ticket": arc,
            "archive_node": "run",
        }
    }
    model = builder.build(env.s, Need.GRAPH, scope=Scope())

    steps = {i.id: i.step for i in model.graph.instances}
    assert steps[f"{DB}:{arc}"] == "archive:run"
    assert steps[f"{DB}:{epic}"] == "change:change-merge"
    assert steps[f"{DB}:{tid}"] == "ticket:start"  # not an archive role row
