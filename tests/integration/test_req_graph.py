"""orch graph over the fake bd: a change, its child, a review and a finding (ADR-0085)."""

from __future__ import annotations

import json

from beads_orch import flowdef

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
    assert flowdef.validate(doc) == []
    kinds = {i["id"]: i["kind"] for i in doc["instances"]}
    assert kinds[f"{REPO}:{change}"] == "change"
    assert kinds[f"{REPO}:{child}"] == "ticket"
    assert kinds[f"{REPO}:{review}"] == "review"
    assert kinds[f"{REPO}:{finding}"] == "ticket"
    assert {"from": f"{REPO}:{finding}", "to": f"{REPO}:{child}", "rel": "discovered-from"} in (
        doc["relations"]
    )
