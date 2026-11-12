"""app/changeflow: fire, the effect registry and the refusal hold (REQ-687, REQ-688, REQ-665)."""

from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.app import changeflow, events, ticketflow
from beads_orch.core.events import UnitTransitioned
from beads_orch.core.units import ArchiveRecord, ChangeRecord, UnitKind, UnitRef
from beads_orch.platform import journal
from beads_orch.platform.config import C
from beads_orch.store import state
from beads_orch.store.changes import changes

KEY = "openspec/changes/x"
CHANGE = UnitRef(UnitKind.CHANGE, "db", KEY)
ARCHIVE = UnitRef(UnitKind.ARCHIVE, "db", KEY)
TO_ARCHIVE = ("change", "tickets>archive:done")

published: list = []
held: list = []


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    ticketflow.reset()
    monkeypatch.setattr(events, "publish", lambda *e: published.extend(e))
    monkeypatch.setattr(gitops, "hold_human", lambda *a, **k: held.append(a))
    published.clear()
    held.clear()
    yield tmp_path
    ticketflow.reset()


def seed(node, epic="e-1", key=KEY, archive=None):
    s = state.load_state()
    changes(s).put(ChangeRecord(UnitRef(UnitKind.CHANGE, "db", key), node=node, epic=epic,
                                archive=archive))  # fmt: skip
    return s


def drift_lines():
    return [x for x in journal.read() if x["type"] == "flow-drift"]


def logs(capsys):
    return [x for x in capsys.readouterr().out.splitlines() if "flow refused:" in x]


@pytest.mark.req("REQ-687")
def test_req687_transition_event(monkeypatch):
    # the registered effect files an archive ticket (bd); this test is about the event only
    monkeypatch.setitem(changeflow.EFFECTS, TO_ARCHIVE, changeflow.NONE)
    s = seed("tickets")
    t = changeflow.fire(s, CHANGE, "tickets-done", flags=["openspec"])
    assert t is not None and t.edge.id == "tickets>archive:done" and t.after == "archive"
    rec = changes(s).get("db", KEY)
    assert rec.node == "archive"
    (event,) = published
    assert isinstance(event, UnitTransitioned) and event.unit == CHANGE
    assert (event.before, event.after, event.version) == ("tickets", "archive", rec.version)
    assert held == []


def test_archive_unit_runs_the_archive_level():
    s = seed("archive", archive=ArchiveRecord(ARCHIVE, ticket="a-1", node="start"))
    t = changeflow.fire(s, ARCHIVE, "dispatched")
    assert t is not None and t.after == "run"
    rec = changes(s).get("db", KEY)
    assert rec.archive.node == "run" and rec.node == "archive"
    (event,) = published
    assert event.unit == ARCHIVE and (event.before, event.after) == ("start", "run")


@pytest.mark.req("REQ-665")
def test_req665_change_refused():
    s = seed("plan")
    before = changes(s).get("db", KEY)
    assert changeflow.fire(s, CHANGE, "archived") is None
    after = changes(s).get("db", KEY)
    assert (after.node, after.version) == ("plan", before.version)
    assert held == [("db", "e-1", "flow: no edge for archived at plan")]
    (line,) = drift_lines()
    assert (line["kind"], line["unit"]) == ("no-rule", f"change:db:{KEY}")
    assert published == []


def test_archive_refusal_holds_the_archive_ticket(capsys):
    s = seed("archive", archive=ArchiveRecord(ARCHIVE, ticket="a-1", node="start"))
    assert changeflow.fire(s, ARCHIVE, "merged") is None
    assert held == [("db", "a-1", "flow: no edge for merged at start")]
    assert len(logs(capsys)) == 1


def test_refusal_without_an_epic_is_journaled_not_held(capsys):
    s = seed("plan", epic=None)
    assert changeflow.fire(s, CHANGE, "archived") is None
    assert held == [] and len(drift_lines()) == 1 and len(logs(capsys)) == 1


def test_signature_limit_is_shared_with_ticketflow(capsys):
    # 19 ticket signatures, then change-level ones share the one cap of 20
    for i in range(19):
        ticketflow.refuse("db", UnitKind.TICKET, f"t-{i}", f"n{i}", "o", hold=None)
    s = seed("plan")
    assert changeflow.fire(s, CHANGE, "archived") is None
    s = seed("plan", key="openspec/changes/y")
    assert (
        changeflow.fire(s, UnitRef(UnitKind.CHANGE, "db", "openspec/changes/y"), "closed") is None
    )
    out = capsys.readouterr().out
    assert out.count("flow refused: change:db:") == 1
    assert out.count("flow refused: more signatures") == 1
    assert len(drift_lines()) == 21


@pytest.mark.req("REQ-688")
def test_req688_effect_fails(monkeypatch):
    def boom(s, ref, transition):
        raise RuntimeError("effect failed")

    monkeypatch.setitem(changeflow.EFFECTS, TO_ARCHIVE, boom)
    s = seed("tickets")
    before = changes(s).get("db", KEY)
    with pytest.raises(RuntimeError, match="effect failed"):
        changeflow.fire(s, CHANGE, "tickets-done", flags=["openspec"])
    after = changes(s).get("db", KEY)
    assert (after.node, after.version) == (before.node, before.version)
    assert published == []


def test_effect_changes_survive_the_save(monkeypatch):
    def write(s, ref, transition):
        rec = changes(s).get(ref.db, ref.key)
        changes(s).put(rec.evolve(blocked="why"))

    monkeypatch.setitem(changeflow.EFFECTS, TO_ARCHIVE, write)
    s = seed("tickets")
    changeflow.fire(s, CHANGE, "tickets-done", flags=["openspec"])
    rec = changes(s).get("db", KEY)
    assert (rec.node, rec.blocked, rec.version) == ("archive", "why", 3)
    assert published[0].version == 3


def test_effect_registry(monkeypatch):
    monkeypatch.setitem(changeflow.EFFECTS, TO_ARCHIVE, changeflow.NONE)

    def fn(s, ref, t):
        return None

    changeflow.effect(*TO_ARCHIVE)(fn)
    with pytest.raises(ValueError, match="already"):
        changeflow.effect(*TO_ARCHIVE)(lambda s, ref, t: None)
    with pytest.raises(ValueError, match="unknown"):
        changeflow.effect("change", "plan>done:nope")(fn)


def test_unknown_flag_raises_and_the_version_stays():
    s = seed("tickets")
    with pytest.raises(ValueError, match="bogus"):
        changeflow.fire(s, CHANGE, "tickets-done", flags=["bogus"])
    assert changes(s).get("db", KEY).version == 1


def test_changeflow_imports_no_effect_module():
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(changeflow))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not (names | mods) & {"specs", "archive", "gitops", "merge", "kinds", "pipeline"}


@pytest.mark.req("REQ-688")
def test_req688_every_edge_has_an_effect():
    import importlib

    from beads_orch.core import flowdef as core_flowdef

    for module in ("app.specs", "gitops", "archive", "app.merge"):
        importlib.import_module(f"beads_orch.{module}")  # effects register on import
    ids = {
        (level, f"{e.frm}>{e.to}:{e.label}")
        for level in ("change", "archive")
        for e in core_flowdef.engine_edges(level)
    }
    assert set(changeflow.EFFECTS) == ids
    for key, fn in changeflow.EFFECTS.items():
        assert fn is changeflow.NONE or callable(fn), key
    for node in core_flowdef.CHANGE.nodes:
        if node.code is not None:
            module, _, name = node.code.rpartition(".")
            mod = importlib.import_module(f"beads_orch.{module}")
            assert callable(getattr(mod, name)), node.code
