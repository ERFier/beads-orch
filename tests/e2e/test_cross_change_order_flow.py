"""The change that started first does not wait for a later one over the same files."""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.component("change")


def test_plan_ticket_of_the_older_change_does_not_wait_for_an_in_flight_later_change(
    workspace, monkeypatch
):
    monkeypatch.setenv("FAKE_PLAN_KID_DESC", "\nFiles: src/beads_orch/gitops.py")
    ws = workspace()
    repo = "csaf-toolkit"
    epic = ws.bd(repo, "create", "Other plan", "-t", "epic")["id"]
    flying = ws.bd(repo, "create", "In-flight change", "-t", "epic")["id"]
    member = ws.bd(
        repo,
        "create",
        "Member",
        "-t",
        "task",
        "--parent",
        flying,
        "-d",
        "Files: src/beads_orch/gitops.py, docs/x.md",
    )["id"]
    specs = {
        f"{repo}:openspec/changes/own": {"integration": True, "epic": epic, "tickets": {}},
        f"{repo}:openspec/changes/flying": {
            "integration": True,
            "epic": flying,
            "tickets": {member: ["1.1"]},
        },
    }
    sf = ws.sys / ".orchestra" / "state.json"
    sf.parent.mkdir(exist_ok=True)
    sf.write_text(json.dumps({"specs": specs}), encoding="utf-8")
    ws.bd(repo, "create", "Plan it", "-t", "task", "-l", "role:plan", "--parent", epic, "-p", "1")
    ws.orch("run", "--once")
    kids = [x for x in ws.issues(repo).values() if x["title"].startswith("Add account")]
    assert len(kids) == 1
    shown = ws.bd(repo, "show", kids[0]["id"])[0]
    dep_ids = {d.get("depends_on_id") or d.get("id") for d in shown.get("dependencies") or []}
    assert member not in dep_ids and flying not in dep_ids
    console = (ws.sys / ".orchestra" / "console.log").read_text(encoding="utf-8")
    assert f"{kids[0]['id']}: does not wait for {member} of in-flight change {flying}" in console
    assert "started first" in console
