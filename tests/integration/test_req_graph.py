"""orch graph over the fake bd: a change, its child, a review and a finding (ADR-0085)."""

from __future__ import annotations

import json

import pytest

from beads_orch.core import flowdef as core_flowdef
from tests.integration.test_req_approval_head import DB, _change, env  # noqa: F401
from tests.integration.test_req_merge_mechanics import g

pytestmark = pytest.mark.component("ops")

REPO = "csaf-toolkit"


def test_req430_graph_json_with_fake_bd(workspace):
    ws = workspace()
    change = ws.bd(REPO, "create", "Change", "-t", "epic", "-l", "change:demo")["id"]
    child = ws.bd(REPO, "create", "Child", "-t", "task", "-l", "role:impl-simple",
                  "--parent", change)["id"]  # fmt: skip
    review = ws.bd(REPO, "create", "Review", "-t", "task", "-l", "role:review",
                   "--parent", child)["id"]  # fmt: skip
    # the fake bd lists rows without dependencies, so only a selected row shows its links
    finding = ws.bd(REPO, "create", "Finding", "-t", "task", "-l", "backlog,change:demo",
                    "-p", "4")["id"]  # fmt: skip
    ws.bd(REPO, "dep", "add", finding, child, "--type", "discovered-from")
    doc = json.loads(ws.orch("graph", "--change", "demo", "--format", "json"))
    assert core_flowdef.validate(doc) == []
    kinds = {i["id"]: i["kind"] for i in doc["instances"]}
    assert kinds[f"{REPO}:{change}"] == "change"
    assert kinds[f"{REPO}:{child}"] == "ticket"
    assert kinds[f"{REPO}:{review}"] == "review"
    assert kinds[f"{REPO}:{finding}"] == "ticket"
    assert {"from": f"{REPO}:{finding}", "to": f"{REPO}:{child}", "rel": "discovered-from"} in (
        doc["relations"]
    )


def test_req659_same_document(workspace):
    ws = workspace()
    change = ws.bd(REPO, "create", "Change", "-t", "epic", "-l", "change:demo")["id"]
    child = ws.bd(REPO, "create", "Child", "-t", "task", "-l", "role:impl-simple",
                  "--parent", change)["id"]  # fmt: skip
    review = ws.bd(REPO, "create", "Review", "-t", "task", "-l", "role:review",
                   "--parent", child)["id"]  # fmt: skip
    first = json.loads(ws.orch("graph", "--change", "demo", "--format", "json"))
    again = json.loads(ws.orch("graph", "--change", "demo", "--format", "json"))
    assert first == again
    assert first["schema"] == "orch-flow" and first["repo"]
    by_id = {i["id"]: i for i in first["instances"]}
    assert [i["id"] for i in first["instances"]] == sorted(by_id)
    for tid, kind, role in ((change, "change", None), (child, "ticket", "impl-simple"),
                            (review, "review", "review")):  # fmt: skip
        inst = by_id[f"{REPO}:{tid}"]
        assert (inst["kind"], inst["repo"], inst["role"]) == (kind, REPO, role)
        assert inst["title"] and inst["status"] and inst["step"]
    rels = first["relations"]
    assert rels == sorted(rels, key=lambda r: (r["from"], r["rel"], r["to"]))


def test_req660_change_member(env, monkeypatch, capsys):  # noqa: F811
    from beads_orch.app.cli import main
    from beads_orch.store.tickets import tickets as ticket_repo

    eid, branch, _ = _change(env)
    member = env.ws.bd(DB, "create", "Member", "-t", "task", "-l", "role:impl-simple,ready-to-merge",
                       "--parent", eid)["id"]  # fmt: skip
    g(env.repo, "branch", "feature/m", branch)
    repo = ticket_repo(env.s)
    repo.put(repo.ticket(DB, member).evolve(branch="feature/m"))
    monkeypatch.setattr("beads_orch.store.state.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.state_text.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: env.s)
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: env.s)

    main.main(["--config", str(env.ws.sys / "orch.toml"), "graph", "--format", "json"])
    doc = json.loads(capsys.readouterr().out)
    steps = {i["id"]: i["step"] for i in doc["instances"]}
    assert steps[f"{DB}:{member}"] == "ticket:merge"

    main.main(["--config", str(env.ws.sys / "orch.toml"), "pending"])
    assert "no approval needed: merges into its change branch" in capsys.readouterr().out
