"""Decision records at the merge (ADR-0074, REQ-357, REQ-360..REQ-362)."""

from __future__ import annotations

import pytest

from beads_orch.app import decisions as app_decisions
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.core import decisions as core_decisions
from beads_orch.platform.config import C
from beads_orch.store import decisions
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_change_merge import env as change_env  # noqa: F401
from tests.integration.test_req_merge_mechanics import (  # noqa: F401
    env,
    g,
)

pytestmark = pytest.mark.component("tracker")

SHA = "a" * 64
DEC = {"text": "Imports run in one process", "adr": None, "areas": ["import"], "supersedes": []}


class Fake:
    """Stand-ins for the bd calls of the decision module."""

    def __init__(self, monkeypatch):
        self.created, self.closed, self.deps, self.logs = [], [], [], []
        self.fail_create = False
        monkeypatch.setattr("beads_orch.store.decisions.log", self.logs.append)
        monkeypatch.setattr("beads_orch.app.decisions.log", self.logs.append)
        monkeypatch.setattr(app_decisions, "create", self.create)
        monkeypatch.setattr(
            "beads_orch.adapters.beads.bd.bd_close", lambda db, r, why: self.closed.append(why)
        )
        monkeypatch.setattr(
            "beads_orch.adapters.beads.bd.dep_add",
            lambda db, n, o, t=None: self.deps.append((n, o, t)) or True,
        )

    def create(self, db, text, **kw):
        if self.fail_create:
            raise OSError("bd create failed")
        self.created.append((text, kw))
        return f"rec-{len(self.created)}", SHA


@pytest.fixture
def fake(monkeypatch):
    return Fake(monkeypatch)


def _state(e, decision=DEC):
    repo = ticket_repo(e.s)
    rec = repo.ticket("db", "t-1")
    if decision is not None:
        rec = repo.put(rec.evolve(decision=dict(decision)))
    return rec


@pytest.mark.parametrize("case", ["merged", "not-merged", "gate-fails", "not-created"])
def test_req360_merge(env, fake, monkeypatch, case):  # noqa: F811
    _state(env)
    if case == "not-merged":
        monkeypatch.setattr(gitops, "open_descendants", lambda *a: ["t-1.1"])
        assert gitops.do_merge("db", "t-1", env.s)[2] == "children"
        assert "decisions" not in env.s and fake.created == [] and fake.closed == []
        return
    if case == "gate-fails":
        monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, "red", "code"))
        assert gitops.do_merge("db", "t-1", env.s)[2] == "gate"
        assert len(fake.created) == 1
        assert not decisions.registry(env.s, "db") and fake.closed == []
        monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (True, "", "code"))
        assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
        assert len(fake.created) == 1 and "rec-1" in decisions.registry(env.s, "db")
        return
    if case == "not-created":
        fake.fail_create = True
        before = g(env.repo, "rev-parse", "refs/heads/develop")
        res = gitops.do_merge("db", "t-1", env.s)
        assert res == (False, "decision record not created: OSError", "env")
        assert g(env.repo, "rev-parse", "refs/heads/develop") == before
        assert not decisions.registry(env.s, "db") and env.log.closes == []
        return
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    e = decisions.registry(env.s, "db")["rec-1"]
    assert (e["scope"], e["source"], e["areas"], e["superseded_by"]) == (
        "base",
        "ticket:t-1",
        ["import"],
        None,
    )
    assert fake.closed == ["Recorded at the merge of t-1 into develop"]
    assert ticket_repo(env.s).ticket("db", "t-1").decision["record"] == "rec-1"


def test_no_decision_makes_no_decision_call(env, fake):  # noqa: F811
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    # the merge transition's save adds an empty `decisions` section; no record is registered
    assert fake.created == [] and fake.closed == [] and decisions.registry(env.s, "db") == {}


def test_req360_change_scope(env, fake, monkeypatch):  # noqa: F811
    _state(env)
    g(env.repo, "branch", "feature/chg", "develop")
    env.s["specs"] = {
        "db:chg": {"integration": True, "integration_branch": "feature/chg", "epic": "e"}
    }
    monkeypatch.setattr(gitops, "change_of", lambda *a, **k: change_repo(env.s).get("db", "chg"))
    monkeypatch.setattr(gitops, "sync_integration", lambda *a: ("ok", []))
    assert gitops.do_merge("db", "t-1", env.s, target="feature/chg") == (True, "", "")
    assert decisions.registry(env.s, "db")["rec-1"]["scope"] == "change:chg"
    assert fake.closed == ["Recorded at the merge of t-1 into feature/chg"]


def test_req360_change_scope_invalid_name_holds(env, fake, monkeypatch):  # noqa: F811
    _state(env)
    g(env.repo, "branch", "feature/a,b", "develop")
    env.s["specs"] = {
        "db:a,b": {"integration": True, "integration_branch": "feature/a,b", "epic": "e"}
    }
    monkeypatch.setattr(gitops, "change_of", lambda *a, **k: change_repo(env.s).get("db", "a,b"))
    monkeypatch.setattr(gitops, "sync_integration", lambda *a: ("ok", []))
    before = g(env.repo, "rev-parse", "feature/a,b")
    res = gitops.do_merge("db", "t-1", env.s, target="feature/a,b")
    assert res[0] is False and res[2] == "env" and fake.created == []
    assert g(env.repo, "rev-parse", "feature/a,b") == before


def test_req360_change_merge_moves_entries(change_env, fake):  # noqa: F811
    e = change_env
    for rid, scope in (("r1", "change:x"), ("r2", "change:y")):
        decisions.register(
            e.s, "db", rid, sha=SHA, date="2020-01-01", adr=None, areas=[], change=None,
            scope=scope, source="ticket:t",
        )  # fmt: skip
    assert gitops.do_merge("db", "epic", e.s)[0] is True
    got = decisions.registry(e.s, "db")
    assert got["r1"]["scope"] == "base" and got["r1"]["date"] != "2020-01-01"
    assert got["r2"]["scope"] == "change:y"


def test_req360_dropped_integration_removes_entries(change_env, fake, monkeypatch):  # noqa: F811
    e = change_env
    e.rec.update(blocked="bad name", done=False)
    for rid in ("r1", "r2"):
        decisions.register(
            e.s, "db", rid, sha=SHA, date="2020-01-01", adr=None, areas=[], change=None,
            scope="change:x" if rid == "r1" else "base", source="ticket:t",
        )  # fmt: skip
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.adapters.git.ops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    monkeypatch.setattr(gitops, "labels", lambda i: [])

    def blocked(db, rec, s):
        change_repo(s).put(rec.blocked_by("bad name"))
        return False

    monkeypatch.setattr(gitops, "ensure_integration", blocked)
    gitops.check_changes(e.s)
    assert list(decisions.registry(e.s, "db")) == ["r2"]
    assert any("removed r1" in x for x in fake.logs)


def test_req361_decision_only_merges(env, fake):  # noqa: F811
    g(env.repo, "checkout", "-q", "feature/x")
    g(env.repo, "commit", "-q", "--allow-empty", "-m", "Decide")
    empty = g(env.repo, "rev-parse", "HEAD")
    g(env.repo, "checkout", "-q", "docs/x")
    _state(env)
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    assert "rec-1" in decisions.registry(env.s, "db")
    g(env.repo, "merge-base", "--is-ancestor", empty, "develop")
    assert len(g(env.repo, "rev-list", "--parents", "-1", "develop").split()) == 3


@pytest.mark.parametrize("case", ["supersede", "meanwhile"])
def test_req362_supersede(env, fake, case):  # noqa: F811
    for rid, sup in (("app-1a1", None), ("app-1a2", "app-0")):
        decisions.register(
            env.s, "db", rid, sha=SHA, date="2020-01-01", adr=None, areas=[], change=None,
            scope="base", source="ticket:t",
        )  # fmt: skip
        decisions.registry(env.s, "db")[rid]["superseded_by"] = sup if case == "meanwhile" else None
    _state(env, {**DEC, "supersedes": ["app-1a2"]})
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    reg = decisions.registry(env.s, "db")
    if case == "supersede":
        assert reg["app-1a2"]["superseded_by"] == "rec-1"
        assert fake.deps == [("rec-1", "app-1a2", "supersedes")]
    else:
        assert reg["app-1a2"]["superseded_by"] == "app-0" and fake.deps == []
        assert "decisions db: app-1a2 not superseded: already superseded" in fake.logs


def test_req357_record_of_architect_ticket(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    rec = ticket_repo({}).ticket("csaf-toolkit", "app-7")
    rec = rec.evolve(
        decision={"text": "Import is one process", "adr": "ADR-0012", "areas": ["import"]}
    )
    rec = app_decisions.ensure_record("csaf-toolkit", "app-7", rec, "x")
    rid = rec.decision["record"]
    row = ws.bd("csaf-toolkit", "show", rid)
    row = row[0] if isinstance(row, list) else row
    assert row["issue_type"] == "decision" and not row.get("parent")
    assert sorted(row["labels"]) == ["area:import", "change:x", "decision"]
    assert "\n\nSource: ticket app-7, ADR ADR-0012\n\norch-key: decision:" in row["description"]
    assert rec.decision["sha"] == core_decisions.digest(row["title"], row["description"])
