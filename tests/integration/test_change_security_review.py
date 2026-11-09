"""The change node `security-review`: due, filed once, state from older orch, errors (ADR-0165).

`specs.sync_specs` reports `tickets-done` with the flag `security-review`; the effect of the edge
files the review ticket before the save. The `bd` calls are stand-ins, as in
`test_changeflow_sites`.
"""

from __future__ import annotations

import pytest

from beads_orch import specs
from beads_orch.config import C
from tests.integration.test_changeflow_sites import (  # noqa: F401
    _moves,
    _unit,
    change_env,
    env,
    folder,
    published,
)

REAL_LATE_CHILDREN = specs._late_children


@pytest.fixture
def review(folder, monkeypatch, tmp_path):  # noqa: F811
    """`folder` as an OpenSpec change with an integration branch and a labelled ticket."""
    e = folder
    e.rec.update(format="openspec", integration_branch="feature/x")
    e.calls = []
    e.logs = []
    e.fail = None
    e.adopt = None
    e.role = "security-review"
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "snap", tmp_path / "snap", raising=False)
    monkeypatch.setattr(specs, "log", e.logs.append)
    monkeypatch.setattr(specs, "base_of", lambda db: "develop")
    monkeypatch.setattr(specs, "change_label", lambda ref: "change:x")
    sensitive = {"epic.1"}

    def issue(db, tid):
        if tid not in ("epic", "epic.1", "epic.2"):  # a ticket the stand-in filed or adopted
            return {"id": tid, "status": "open", "labels": [f"role:{e.role}"]}
        return {
            "id": tid,
            "status": "open",
            "priority": {"epic": 2, "epic.1": 1, "epic.2": 3}[tid],
            "title": f"Title of {tid}",
            "description": "Covers REQ-704 and SREQ-3." if tid == "epic.1" else "",
            "labels": ["security-sensitive"] if tid in sensitive else [],
        }

    def ensure(db, key, title, desc, lbls, prio, parent=None, *a, **k):
        if e.fail:
            raise e.fail
        e.calls.append((key, title, desc, lbls, prio, parent, k))
        return e.adopt or f"epic.{8 + len(e.calls)}"

    monkeypatch.setattr(specs, "issue", issue)
    monkeypatch.setattr(specs, "ensure_ticket", ensure)
    e.sensitive = sensitive
    return e


def _created(e):
    return [c for c in e.calls if c[0].startswith("security-review:")]


@pytest.mark.req("REQ-704")
@pytest.mark.parametrize(
    ("sensitive", "general", "node"),
    [
        ({"epic.1"}, {}, "security-review"),
        (set(), {}, "archive"),
        ({"epic.1"}, {"security_review_role": ""}, "archive"),
    ],
    ids=["labelled", "unlabelled", "role-empty"],
)
def test_req704_due_change_goes_to_the_review(review, monkeypatch, sensitive, general, node):
    e = review
    e.sensitive.clear()
    e.sensitive.update(sensitive)
    monkeypatch.setattr(C, "general", general, raising=False)
    specs.sync_specs(e.s)
    unit = _unit(e)
    assert unit.node == node
    if node == "security-review":
        assert _moves(e.published) == ["tickets>security-review"]
        assert len(_created(e)) == 1 and unit.archive is None  # no archive ticket yet
        assert unit.change_merge is None  # no ready-to-merge
    else:
        assert _moves(e.published) == ["tickets>archive"]
        assert _created(e) == [] and unit.archive.ticket


@pytest.mark.req("REQ-706")
def test_req706_first_round_filed(review):
    e = review
    specs.sync_specs(e.s)
    [(key, title, desc, lbls, prio, parent, kw)] = _created(e)
    assert key == "security-review:db:x:1"
    assert title == "Security review of change x (round 1)"
    assert lbls == ["role:security-review", "change:x"] and parent == "epic"
    assert kw.get("inherit_labels") is False and prio == 1
    assert "REQ-704" in desc and "SREQ-3" in desc and "epic.1 Title of epic.1" in desc
    assert _unit(e).security_review == {
        "round": 1,
        "ticket": "epic.9",
        "plan": None,
        "status": "open",
        "rejected": 0,
    }


@pytest.mark.req("REQ-706")
def test_req706_filed_once(review, monkeypatch):
    e = review
    specs.sync_specs(e.s)
    monkeypatch.setattr(specs, "_late_children", REAL_LATE_CHILDREN)
    monkeypatch.setattr(
        specs, "open_issues", lambda repo: [{"id": "epic.9", "status": "open", "parent": "epic"}]
    )
    specs.sync_specs(e.s)
    assert len(_created(e)) == 1 and _moves(e.published) == ["tickets>security-review"]
    unit = _unit(e)
    assert unit.node == "security-review"
    assert not (unit.archive and unit.archive.waiting_for)


@pytest.mark.req("REQ-711")
def test_req711_state_from_older_orch(review):
    e = review
    e.rec.update(node="archive", archive_ticket="a-1", format="speckit")
    specs.sync_specs(e.s)
    assert _moves(e.published) == ["archive>change-merge"]
    assert _unit(e).security_review is None and _created(e) == []


@pytest.mark.req("REQ-711")
def test_req711_filing_fails(review):
    e = review
    e.fail = RuntimeError("bd create failed")
    specs.sync_specs(e.s)
    assert _unit(e).node == "tickets" and _moves(e.published) == []
    assert any("x" in m and "bd create failed" in str(m) for m in e.logs)
    e.fail = None
    specs.sync_specs(e.s)
    assert _unit(e).node == "security-review" and len(_created(e)) == 1


@pytest.mark.req("REQ-688")
def test_req688_security_review_filed_by_its_edge(review):
    e = review
    specs.sync_specs(e.s)
    # the record holds the review the effect stored, saved together with the node
    unit = _unit(e)
    assert (unit.node, unit.security_review["ticket"]) == ("security-review", "epic.9")
    assert [m for m in _moves(e.published)] == ["tickets>security-review"]


@pytest.mark.req("REQ-706")
@pytest.mark.parametrize(
    ("adopt", "role"),
    [("other.5", "security-review"), ("epic.5", "review")],
    ids=["outside-the-epic", "wrong-role"],
)
def test_req706_decoy_with_the_key_is_not_the_review(review, adopt, role):
    e = review
    e.adopt, e.role = adopt, role
    specs.sync_specs(e.s)
    unit = _unit(e)
    assert unit.node == "tickets" and unit.security_review is None
    assert any("is not one orch filed" in str(m) for m in e.logs)
