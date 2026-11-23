"""A decision ticket from a general answer joins the tree of the ticket the question blocks."""

from __future__ import annotations

import pytest

from beads_orch.app import state_text
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("tracker")

REPO = "csaf-toolkit"


def _q(ws, db, blocks, **extra):
    return {"id": "q-1", "db": db, "blocks": blocks, "question": "Q?", **extra}


def _decisions(ws, repo):
    return [x for x in ws.issues(repo).values() if x["title"].startswith("Document decision")]


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def test_decision_joins_epic_and_change_of_blocked_member(workspace):
    ws = workspace()
    _load(ws)
    epic = ws.bd(REPO, "create", "Epic", "-t", "epic", "-d", "x")["id"]
    kid = ws.bd(REPO, "create", "Kid", "-t", "task", "--parent", epic, "-d", "x", "-l", "change:x")[
        "id"
    ]
    state_text.add_pending_decision(_q(ws, REPO, kid), "A) go")
    (doc,) = _decisions(ws, REPO)
    assert doc["id"].startswith(epic + ".")
    assert "change:x" in doc["labels"]
    assert "branch:docs" in doc["labels"]


def test_decision_joins_epic_without_change_label(workspace):
    ws = workspace()
    _load(ws)
    epic = ws.bd(REPO, "create", "Epic", "-t", "epic", "-d", "x")["id"]
    kid = ws.bd(REPO, "create", "Kid", "-t", "task", "--parent", epic, "-d", "x")["id"]
    state_text.add_pending_decision(_q(ws, REPO, kid), "A) go")
    (doc,) = _decisions(ws, REPO)
    assert doc["id"].startswith(epic + ".")
    assert not any(lb.startswith("change:") for lb in doc["labels"])


def test_decision_without_blocked_ticket_is_standalone(workspace):
    ws = workspace()
    _load(ws)
    state_text.add_pending_decision(_q(ws, REPO, None), "A) go")
    (doc,) = _decisions(ws, REPO)
    assert "." not in doc["id"]


def test_decision_for_ticket_outside_a_tree_is_standalone(workspace):
    ws = workspace()
    _load(ws)
    top = ws.bd(REPO, "create", "Top", "-t", "task", "-d", "x", "-l", "change:x")["id"]
    state_text.add_pending_decision(_q(ws, REPO, top), "A) go")
    (doc,) = _decisions(ws, REPO)
    assert "." not in doc["id"]
    assert not any(lb.startswith("change:") for lb in doc["labels"])


def test_system_level_decision_is_unchanged(workspace):
    ws = workspace()
    _load(ws)
    epic = ws.bd(REPO, "create", "Epic", "-t", "epic", "-d", "x")["id"]
    kid = ws.bd(REPO, "create", "Kid", "-t", "task", "--parent", epic, "-d", "x", "-l", "change:x")[
        "id"
    ]
    mirror = {"db": C.system, "id": "sys-1"}
    state_text.add_pending_decision(_q(ws, REPO, kid, mirror=mirror), "A) go")
    assert not _decisions(ws, REPO)
    (doc,) = _decisions(ws, C.system)
    assert "." not in doc["id"]
    assert not any(lb.startswith("change:") for lb in doc["labels"])


@pytest.mark.req("REQ-366")
def test_req366_document_decision_ticket(workspace):
    ws = workspace()
    _load(ws)
    epic = ws.bd(REPO, "create", "Epic", "-t", "epic", "-d", "x")["id"]
    kid = ws.bd(REPO, "create", "Kid", "-t", "task", "--parent", epic, "-d", "x", "-l", "change:x")[
        "id"
    ]
    state_text.add_pending_decision(_q(ws, REPO, kid), "A) go")
    (doc,) = _decisions(ws, REPO)
    assert "result field `decision`" in doc["description"]
    assert "decisions file" not in doc["description"]
    assert doc["title"] == "Document decision from q-1"
    assert {"role:arch", "branch:docs", "change:x"} <= set(doc["labels"])
    assert doc["id"].startswith(epic + ".")
