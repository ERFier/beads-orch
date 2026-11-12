"""Instance fields, status and hold order of orch-flow instances (REQ-431).

The kind, step, loop, path and queue cases moved to test_flowview.py (ADR-0143). The renderer
`graph.collect` is tested over a stubbed read model (REQ-661).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import graph
from beads_orch.app.graph import Mode
from beads_orch.services.flowview import GraphView, InstanceView, RowFacts, status_of
from beads_orch.services.readmodel import Need


def view(db="app", tid="app-1", **kwargs):
    fields = {
        "id": f"{db}:{tid}",
        "kind": "ticket",
        "repo": db,
        "title": "Example",
        "status": "open",
        "step": "ticket:start",
        "role": None,
        "loops": None,
        "path": None,
        "queue": None,
    }
    return InstanceView(**{**fields, **kwargs})


@pytest.fixture
def render(monkeypatch):
    """`graph.collect` over a read model that holds the given instances and relations."""

    def run(instances, relations=(), problems=()):
        model = SimpleNamespace(
            graph=GraphView(tuple(instances), tuple(relations)), problems=problems
        )
        seen = []

        def build(s, need, *, repo=None, scope=None):
            seen.append((s, need, scope))
            return model

        monkeypatch.setattr(graph, "build", build)
        monkeypatch.setattr(graph.flowdef, "build", lambda c, system: {"levels": []})
        monkeypatch.setattr(graph.C, "system", "s", raising=False)
        out = graph.collect(Mode())
        assert seen[0][0] is None
        assert seen[0][1] == Need.GRAPH | Need.FLOW
        return out

    return run


def test_req431_review_ticket(render):
    doc, _ = render([view("app", "app-4.2.1", kind="review", role="reviewer")])
    assert doc["instances"][0]["role"] == "reviewer"


def test_req431_same_id_two_repos(render):
    doc, _ = render([view("b", "x-1"), view("a", "x-1")])
    assert [i["id"] for i in doc["instances"]] == ["a:x-1", "b:x-1"]


def test_req431_instance_fields(render):
    v = view(
        title="Line one\nline two",
        status="needs-human",
        step="ticket:needs-human",
        role="worker",
    )
    doc, _ = render([v, view("app", "app-2")])
    assert doc["instances"][0] == {
        "id": "app:app-1",
        "kind": "ticket",
        "repo": "app",
        "title": "Line one",
        "status": "needs-human",
        "step": "ticket:needs-human",
        "role": "worker",
    }
    assert doc["instances"][1]["role"] is None


def test_overlays_only_when_set(render):
    v = view(loops={"attempts": 2}, path=({"step": "ticket:start"},), queue=3)
    doc, _ = render([v])
    inst = doc["instances"][0]
    assert (inst["loops"], inst["path"], inst["queue"]) == (
        {"attempts": 2},
        [{"step": "ticket:start"}],
        3,
    )


def test_status_is_cut_to_one_line(render):
    doc, _ = render([view(status="in\nprogress" + "x" * 100)])
    assert "\n" not in doc["instances"][0]["status"]
    assert len(doc["instances"][0]["status"]) <= 80


def row(**kwargs):
    return RowFacts("app", "app-1", **kwargs)


@pytest.mark.parametrize(
    ("r", "expected"),
    [
        pytest.param(row(labels=("needs-human",)), "needs-human", id="req431_hold_label_status"),
        pytest.param(row(labels=("awaiting-repo", "ready-to-merge")), "ready-to-merge", id="order"),
        pytest.param(
            row(labels=("awaiting-repo", "awaiting-review", "needs-human")),
            "needs-human",
            id="first",
        ),
        pytest.param(row(status="in_progress"), "in_progress", id="no-hold"),
        pytest.param(
            row(status="closed", labels=("awaiting-review",)), "awaiting-review", id="closed"
        ),
    ],
)
def test_status_of(r, expected):
    assert status_of(r) == expected


def test_hold_order_matches_beads():
    from beads_orch.services.flowview import HOLD_ORDER

    assert set(HOLD_ORDER) == beads.HOLD_LABELS
