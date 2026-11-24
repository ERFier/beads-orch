"""The flow engine drives archive units: process_archive reports its outcomes (REQ-689).

The archive step runs in this process on a temporary directory; the CLI, the merge queue and the
Beads holds are recorded by stand-ins, the record, the engine and `archive.rewrite_links` are real.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import archive, changeflow, events, ticketflow
from beads_orch.core.units import ArchiveRecord, ChangeRecord, UnitKind, UnitRef
from beads_orch.platform import journal
from beads_orch.platform.config import C
from beads_orch.store import state
from beads_orch.store.changes import changes

pytestmark = pytest.mark.component("change")

DB = "db"
NAME = "add-x"
KEY = f"openspec/changes/{NAME}"
UNIT = UnitRef(UnitKind.ARCHIVE, DB, KEY)
TID = "a-1"
PAGE = "docs/guide/how/x.md"
LINK = f"[spec](../../../{KEY}/specs/cap/spec.md)\n"


class Rig:
    def __init__(self, tmp_path):
        self.path = tmp_path / "wt"
        self.calls: list[tuple] = []
        self.holds: list[str] = []
        self.ok = (True, "")
        (self.path / KEY).mkdir(parents=True)
        (self.path / KEY / "proposal.md").write_text("# p\n")
        (self.path / "docs/guide/how").mkdir(parents=True)
        (self.path / PAGE).write_text(LINK)
        (self.path / "openspec/changes/archive/2026-11-09-add-x").mkdir(parents=True)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {DB: {}}, raising=False)
    ticketflow.reset()
    monkeypatch.setattr(events, "publish", lambda *e: None)
    monkeypatch.setattr("beads_orch.app.gitops.hold_human", lambda *a, **k: None)
    r = Rig(tmp_path)
    monkeypatch.setattr(archive, "ticket_worktree", lambda *a: (r.path, "feature/a-1"))
    monkeypatch.setattr(archive, "claimed", lambda *a: True)
    monkeypatch.setattr(archive, "_run", lambda cmd, cwd: _run(r, cmd))
    monkeypatch.setattr(archive, "_tracked_markdown", lambda p: [PAGE])
    monkeypatch.setattr(archive, "commit_all", lambda *a, **k: r.calls.append(("commit", a[1])))
    monkeypatch.setattr(archive, "merge_or_hold", lambda *a: r.calls.append(("merge",)))
    monkeypatch.setattr(archive, "needs_human", lambda db, tid, why, *a: r.holds.append(why))
    monkeypatch.setattr(archive, "set_status", lambda db, tid, st: r.calls.append(("status", st)))
    monkeypatch.setattr(archive, "log", lambda *a: None)
    monkeypatch.setattr(archive, "git", lambda *a, **k: _git(r, a))
    monkeypatch.setattr(archive, "spec_ref", lambda i, db: SimpleNamespace(repo=DB, path=KEY))
    yield r
    ticketflow.reset()


def _run(r, cmd):
    r.calls.append(("run", cmd[:2]))
    return r.ok if cmd[1] == "validate" else (True, "")


def _git(r, a):
    r.calls.append(("git", a[0]))
    code = 1 if a[0] == "rev-parse" else 0  # the dropped branch is gone
    return SimpleNamespace(returncode=code, stdout="x" if a[0] == "status" else "", stderr="")


def seed(node="start", ticket=TID):
    s = state.load_state()
    arc = ArchiveRecord(UNIT, ticket=ticket, node=node)
    changes(s).put(ChangeRecord(UnitRef(UnitKind.CHANGE, DB, KEY), node="archive", archive=arc))
    return s


def node(s):
    return changes(s).get(DB, KEY).archive.node


def process(s):
    archive.process_archive(DB, {"id": TID}, None, None, s)


@pytest.mark.req("REQ-689")
def test_req689_archived_and_merged(rig):
    s = seed()
    process(s)
    assert node(s) == "merge"
    assert ("commit", f"Archive OpenSpec change {NAME}") in rig.calls and ("merge",) in rig.calls
    page = (rig.path / PAGE).read_text()
    assert "openspec/specs/cap/spec.md" in page and "openspec/changes/" not in page
    assert changeflow.fire(s, UNIT, "merged") is not None  # the merge epilogue's call
    assert node(s) == "archived" and rig.holds == []


@pytest.mark.req("REQ-689")
def test_req689_validation_fails(rig):
    rig.ok = (False, "bad spec")
    s = seed()
    process(s)
    assert node(s) == "needs-human"
    assert rig.holds == [f"archiving {NAME} failed:\nbad spec"]
    assert ("git", "reset") in rig.calls and ("status", "open") in rig.calls
    assert ("commit", f"Archive OpenSpec change {NAME}") not in rig.calls
    assert (rig.path / PAGE).read_text() == LINK  # no link was rewritten


@pytest.mark.req("REQ-689")
def test_req689_link_rewrite_fails(rig, monkeypatch):
    def boom(*a):
        raise OSError("disk full")

    monkeypatch.setattr(archive, "rewrite_links", boom)
    s = seed()
    process(s)
    assert node(s) == "needs-human"
    assert rig.holds == [f"archiving {NAME} failed:\ncould not rewrite the links to {NAME}: "
                         "OSError('disk full')"]  # fmt: skip
    assert not [c for c in rig.calls if c[0] in ("commit", "merge")]  # nothing is committed


@pytest.mark.req("REQ-689")
def test_req689_sent_back(rig, monkeypatch):
    s = seed("merge")
    repo = archive.ticket_repo(s)
    repo.put(
        repo.ticket(DB, TID).evolve(branch="feature/a-1", sent_back={"tree": "t", "base": "b"})
    )
    monkeypatch.setattr(archive, "repo_path", lambda db: Path("/repo"))
    monkeypatch.setattr(archive, "wt_path", lambda db, tid: rig.path / "gone")
    process(s)
    assert ("git", "branch") in rig.calls  # the sent-back branch was dropped
    assert repo.ticket(DB, TID).sent_back is None
    assert ("run", ["openspec", "archive"]) in rig.calls  # archives again
    assert node(s) == "merge"  # sent back to run, archived again


@pytest.mark.parametrize("line", ["none", "bad"])
def test_cannot_run_holds_without_the_cli(rig, monkeypatch, line):
    if line == "none":
        monkeypatch.setattr(archive, "spec_ref", lambda i, db: None)
        why = "archive ticket without a Spec: line for this repo"
    else:
        monkeypatch.setattr(archive.openspec, "change_name", _bad)
        why = "bad name"
    s = seed()
    process(s)
    assert node(s) == "needs-human" and rig.holds == [why]
    assert not [c for c in rig.calls if c[0] == "run"]


def _bad(path):
    raise ValueError("bad name")


def test_needs_human_ticket_restarts_when_unblocked(rig):
    s = seed("needs-human")
    process(s)
    assert node(s) == "merge" and journal.read() is not None
