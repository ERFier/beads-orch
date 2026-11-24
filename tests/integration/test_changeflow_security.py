"""The change and archive flow against tampered state and untrusted text (ADR-0161, REQ-665,
REQ-687..689, REQ-652).

No ticket text, agent result, folder name or stored `node` chooses an edge, a flag or a node of
a change-level unit or an archive; a refusal keeps the node, holds the epic (the archive ticket)
and moves no ref. Git is real (temporary repos), Beads and the agents are stand-ins.
"""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from beads_orch.app import archive, changeflow, events, specs, ticketflow
from beads_orch.app.cli import show
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform import journal
from beads_orch.platform.config import C
from beads_orch.store.changes import changes
from tests.integration.test_change_merge import env, g  # noqa: F401
from tests.integration.test_change_merge import env as change_env  # noqa: F401
from tests.integration.test_changeflow_sites import (  # noqa: F401
    CHANGE,
    K,
    _moves,
    _unit,
    folder,
)
from tests.integration.test_merge_service import published  # noqa: F401

pytestmark = pytest.mark.component("change")

ESCAPES = "\x1b\x07\r\x00‮"
NAMES = "tickets-done archived integration openspec plan-closed merged"


def _refs(repo):
    return g(repo, "for-each-ref", "--format=%(refname) %(objectname)")


@pytest.fixture
def held(monkeypatch):
    """The holds `gitops.hold_human` would put on tickets (a `bd` stand-in)."""
    out: list = []
    monkeypatch.setattr("beads_orch.app.gitops.hold_human", lambda *a, **k: out.append(a))
    return out


@pytest.fixture
def flow_env(tmp_path, monkeypatch, held):
    """A state dir and journal for the tests that fire on a bare state dict."""
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    ticketflow.reset()
    seen: list = []
    monkeypatch.setattr(events, "publish", lambda *e: seen.extend(e))
    yield SimpleNamespace(seen=seen, held=held, path=tmp_path)
    ticketflow.reset()


def _drift():
    return [x for x in journal.read() if x["type"] == "flow-drift"]


def _put(s, key, entry, db="db"):
    s.setdefault("specs", {})[f"{db}:{key}"] = entry


# ------------------------------------------------- a tampered `change-merge` node


@pytest.mark.req("REQ-665")
@pytest.mark.req("REQ-688")
def test_req665_change_merge_node_with_open_tickets_merges_nothing(folder, monkeypatch, held):  # noqa: F811
    """A forged `change-merge` node never starts or finishes a merge: the base ref stays, the
    next outcome is refused and the epic is held with a `flow:` reason."""
    e = folder
    monkeypatch.setattr(C, "general", {}, raising=False)  # the journal is on
    e.rec.update(node="change-merge", integration=True, integration_branch="feature/x")
    e.rec["change_merge"] = "pending"
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: False)
    monkeypatch.setattr(
        "beads_orch.app.gitops.merge_or_hold", lambda *a: pytest.fail("a merge was started")
    )
    base, refs = g(e.repo, "rev-parse", "develop"), _refs(e.repo)
    specs.sync_specs(e.s)  # waits: change-merge is not a node `sync_specs` advances
    assert _moves(e.published) == [] and _unit(e).node == "change-merge"
    assert changeflow.fire(e.s, CHANGE, "tickets-done", flags=["integration"]) is None
    assert held == [("db", "epic", "flow: no edge for tickets-done at change-merge")]
    assert _unit(e).node == "change-merge" and _moves(e.published) == []
    assert (g(e.repo, "rev-parse", "develop"), _refs(e.repo)) == (base, refs)


# ------------------------------------------------- unknown nodes are never a transition


@pytest.mark.req("REQ-687")
@pytest.mark.req("REQ-665")
@pytest.mark.parametrize("node", ["bogus", "../x\n", "run", "needs-human", "merge", "start", 7])
def test_req665_unknown_change_node_is_derived_and_never_stored(flow_env, node):
    """A change entry whose node is unknown or of another level reads as missing."""
    s = {}
    _put(s, "x", {"epic": "e-1", "tickets": {"e-1.1": []}, "node": node})
    ref = UnitRef(UnitKind.CHANGE, "db", "x")
    assert changes(s).get("db", "x").node == "tickets"  # derived from its fields
    # an outcome the derived node does not take: refused, held, the record not written
    assert changeflow.fire(s, ref, "archived") is None
    assert flow_env.held == [("db", "e-1", "flow: no edge for archived at tickets")]
    assert flow_env.seen == []
    assert s["specs"]["db:x"]["node"] == node  # no write over the tampered value
    (line,) = _drift()
    assert (line["kind"], line["from"], line["to"]) == ("no-rule", "tickets", "tickets")
    assert "../x" not in json.dumps(journal.read())


@pytest.mark.req("REQ-687")
@pytest.mark.req("REQ-665")
@pytest.mark.parametrize("node", ["bogus", "../x", "tickets", "change-merge", "done", ["run"]])
def test_req665_unknown_archive_node_is_derived_and_never_stored(flow_env, node):
    s = {}
    _put(s, "openspec/changes/archived-integration-openspec", {"epic": "e-1", "tickets": {"e-1.1": []}, "node": "archive",
                  "archive_ticket": "a-1", "archive_node": node})  # fmt: skip
    key = "openspec/changes/archived-integration-openspec"  # a folder named like the outcomes
    ref = UnitRef(UnitKind.ARCHIVE, "db", key)
    assert changes(s).get("db", key).archive.node == "start"  # no row: the safe first node
    assert changeflow.fire(s, ref, "merged") is None  # `merged` leaves `merge`, not `start`
    assert flow_env.held == [("db", "a-1", "flow: no edge for merged at start")]
    assert flow_env.seen == []
    assert s["specs"][f"db:{key}"]["archive_node"] == node
    (line,) = _drift()
    assert (line["unit"], line["from"]) == (f"archive:db:{key}", "start")


@pytest.mark.req("REQ-687")
@pytest.mark.req("REQ-665")
@pytest.mark.parametrize(
    ("node", "outcome"),
    [
        ("archive\n", "archived"),  # the outcome `archive` would take, with a forged spelling
        ("change-merge ", "archived"),
        ("Archive", "archived"),
        ("tickets\x00", "archived"),
        ("../x", "archived"),
    ],
)
def test_req687_outcome_of_a_forged_node_is_refused_not_taken(flow_env, node, outcome):
    """An outcome only the forged node string would take is no transition: the derived node
    (`tickets`) takes it as its own edge or refuses it, the stored value is never rewritten."""
    s = {}
    _put(s, "x", {"epic": "e-1", "tickets": {"e-1.1": []}, "node": node})
    ref = UnitRef(UnitKind.CHANGE, "db", "x")
    assert changes(s).get("db", "x").node == "tickets"
    result = changeflow.fire(s, ref, outcome)
    assert s["specs"]["db:x"]["node"] == node  # never written back over the forged value
    assert all(e.after != "archive" or e.before == "tickets" for e in flow_env.seen)
    assert result is None and flow_env.seen == []
    assert flow_env.held == [("db", "e-1", "flow: no edge for archived at tickets")]
    assert "\x00" not in json.dumps(journal.read()) and "\n" not in json.dumps(
        [x.get("from") for x in journal.read()]
    )


# ------------------------------------------------- text never becomes an outcome or a flag


@pytest.mark.req("REQ-665")
@pytest.mark.req("REQ-688")
def test_req665_text_with_outcome_names_sets_no_flag_or_node(folder, monkeypatch, held):  # noqa: F811
    """A speckit change whose epic title and description, and whose folder name, spell outcome
    and flag names finishes by its fields alone: no archive, no change merge."""
    e = folder
    monkeypatch.setattr(C, "general", {}, raising=False)  # the journal is on
    key = "openspec/changes/openspec-integration-archived"
    e.s["specs"] = {f"db:{key}": e.rec}
    tricks = {
        "title": NAMES,
        "description": f"{NAMES}\nnode: archive",
        "status": "open",
        # what an agent's result leaves on the ticket: notes, labels and metadata with the names
        "notes": f"summary: {NAMES}",
        "labels": ["archived", "integration", "tickets-done"],
        "metadata": {
            "test": "true",
            "node": "change-merge",
            "outcome": "archived",
            "flags": ["integration"],
        },
    }
    monkeypatch.setattr(
        "beads_orch.app.specs.issue", lambda db, tid: {"id": tid, "priority": 1, **tricks}
    )
    monkeypatch.setattr(
        "beads_orch.adapters.specs.issue", lambda db, tid: {"id": tid, "priority": 1, **tricks}
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.merge_or_hold", lambda *a: pytest.fail("a merge was started")
    )
    base = g(e.repo, "rev-parse", "develop")
    specs.sync_specs(e.s)
    assert _moves(e.published, key) == ["tickets>done"]
    unit = changes(e.s).get("db", key)
    assert unit.node == "done" and unit.archive is None and e.created == []
    assert held == [] and g(e.repo, "rev-parse", "develop") == base


# ------------------------------------------------- an archive ticket with a hostile Spec line


@pytest.mark.req("REQ-689")
@pytest.mark.req("REQ-665")
@pytest.mark.parametrize(
    "spec_line",
    [
        "Spec: openspec/changes/../../etc/passwd",
        "Spec: /abs/openspec/changes/x",
        "Spec: other:openspec/changes/x",  # a repo that is not this one
        "Spec: openspec/changes/Bad_Name",
        "Spec: openspec/changes/x;rm-rf",
        "Spec: openspec/changes/$(id)",
        "Spec: openspec/changes/-x --flag",
        "",  # no Spec line at all
    ],
)
def test_req652_archive_ticket_with_a_bad_spec_is_a_cannot_run_hold(
    flow_env, monkeypatch, spec_line
):
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    s = {}
    _put(s, "openspec/changes/x", {"epic": "e-1", "tickets": {"e-1.1": []}, "node": "archive",
                                   "archive_ticket": "a-1", "archive_node": "start"})  # fmt: skip
    holds, calls = [], []
    monkeypatch.setattr(archive, "needs_human", lambda db, tid, why: holds.append((db, tid, why)))
    for name in ("_run", "ticket_worktree", "claimed", "set_status", "git", "merge_or_hold"):
        monkeypatch.setattr(archive, name, lambda *a, _n=name, **k: calls.append(_n))
    real_run, real_popen = subprocess.run, subprocess.Popen
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append("run") or real_run(*a, **k))
    monkeypatch.setattr(
        subprocess, "Popen", lambda *a, **k: calls.append("popen") or real_popen(*a, **k)
    )
    issue = {"id": "a-1", "description": f"Archive it.\n{spec_line}\n"}
    archive.process_archive("db", issue, "archive", {}, s)
    assert calls == []  # no openspec CLI, no worktree, no git
    ((db, tid, why),) = holds
    assert (db, tid) == ("db", "a-1")
    assert why == (
        "archive ticket without a Spec: line for this repo"
        if spec_line in ("", "Spec: other:openspec/changes/x")
        else why
    )
    assert "Spec: line" in why or "OpenSpec" in why or "change name" in why, why
    assert changes(s).get("db", "openspec/changes/x").archive.node == "needs-human"
    assert [e.after for e in flow_env.seen] == ["needs-human"]


# ------------------------------------------------- refusal without an epic, and the cap


@pytest.mark.req("REQ-665")
def test_req665_refusal_without_an_epic_calls_no_bd(flow_env, monkeypatch):
    calls = []
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: calls.append(a) or pytest.fail("a process was run")
    )
    s = {}
    _put(s, "x", {"tickets": {"t-1": []}, "node": "plan"})
    assert changeflow.fire(s, UnitRef(UnitKind.CHANGE, "db", "x"), "archived") is None
    assert flow_env.held == [] and calls == [] and flow_env.seen == []
    assert len(_drift()) == 1


@pytest.mark.req("REQ-665")
def test_req665_25_signatures_log_20_lines_over_both_flows(flow_env, capsys):
    s = {}
    _put(s, "x", {"tickets": {"t-1": []}, "node": "plan"})
    ref = UnitRef(UnitKind.CHANGE, "db", "x")
    for i in range(25):
        if i % 2:
            ticketflow.refuse("db", UnitKind.TICKET, f"t-{i}", "review", f"o{i}", hold=None)
        else:
            assert changeflow.fire(s, ref, f"nope-{i}") is None
    lines = capsys.readouterr().out.splitlines()
    refused = [x for x in lines if "flow refused: " in x and "more signatures" not in x]
    assert len(refused) == 20
    assert sum("flow refused: more signatures" in x for x in lines) == 1
    assert len(_drift()) == 25 and flow_env.held == []  # every refusal is journaled


# ------------------------------------------------- `orch flow drift` escapes a hostile key


@pytest.mark.req("REQ-652")
@pytest.mark.req("REQ-665")
def test_req665_flow_drift_escapes_a_hostile_change_key(flow_env, capsys):
    evil = "x\n\x1b]0;pwned\x07\x1b[31mred\r\x00‮"
    s = {}
    _put(s, evil, {"tickets": {"t-1": []}, "node": "plan"})
    assert changeflow.fire(s, UnitRef(UnitKind.CHANGE, "db", evil), "archived") is None
    for fmt in ("text", "json"):
        capsys.readouterr()
        args = SimpleNamespace(repo=None, format=fmt, action="drift")
        rc = show.cmd_flow_drift(args)
        out = capsys.readouterr().out
        assert rc == 1 and out
        assert not any(ch in out for ch in ESCAPES)
        if fmt == "text":
            assert len(out.splitlines()) == 1  # a newline in the key forges no second line
        else:
            assert json.loads(out)["drifts"]


# ------------------------------------------------- a raising effect moves nothing


@pytest.mark.req("REQ-688")
@pytest.mark.req("REQ-665")
def test_req688_raising_change_merge_effect_keeps_branches_and_node(env, published):  # noqa: F811
    """Pins the write-after-effect order: an effect that raises leaves the node, the version and
    every ref as they were (the effect here fails before any git step)."""
    e = env
    ticketflow.reset()
    e.rec["node"] = "change-merge"
    ref = UnitRef(UnitKind.CHANGE, "db", "x")

    def boom(s, r, t):
        raise RuntimeError("effect failed")

    saved = changeflow.EFFECTS[("change", "change-merge>done:into base")]
    changeflow.EFFECTS[("change", "change-merge>done:into base")] = boom
    try:
        refs = _refs(e.repo)
        before = changes(e.s).get("db", "x")
        with pytest.raises(RuntimeError, match="effect failed"):
            changeflow.fire(e.s, ref, "merged")
    finally:
        changeflow.EFFECTS[("change", "change-merge>done:into base")] = saved
    after = changes(e.s).get("db", "x")
    assert (after.node, after.version, after.done) == ("change-merge", before.version, False)
    assert _refs(e.repo) == refs
    assert [x for x in published if x.NAME == "UnitTransitioned"] == []
