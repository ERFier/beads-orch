"""Graph safety and instance data in orch-flow documents (REQ-402, REQ-403, REQ-438)."""

from __future__ import annotations

import copy
import json

import pytest

from beads_orch.app.flowdef import build
from beads_orch.core.flowdef import validate
from beads_orch.platform import hooks
from beads_orch.platform.config import Config


def config(tmp_path, steps=None):
    path = tmp_path / "orch.toml"
    pipeline = ""
    if steps is not None:
        pipeline = (
            f"[repos.sys.pipeline]\nsteps = {json.dumps(steps)}\n"
            "commands = {x = 'echo x'}\nhuman = {y = 'Check.'}\n"
        )
    path.write_text(
        "[workspace]\nsystem_repo = 'sys'\n[repos.sys]\npath = 'sys'\n"
        f"base_branch = 'develop'\n{pipeline}"
        "[roles.propose]\nkind = 'work'\nlevel = 'repo'\ntool = 't'\n",
        encoding="utf-8",
    )
    return Config().load(path)


@pytest.fixture
def doc(tmp_path):
    return build(config(tmp_path), "sys")


def ticket(doc):
    return next(level for level in doc["levels"] if level["level"] == "ticket")


def instance():
    return {
        "id": "x-1",
        "kind": "ticket",
        "repo": "sys",
        "title": "Review",
        "status": "open",
        "step": "ticket:review",
    }


@pytest.mark.parametrize("configured", [False, True], ids=["default", "all-step-kinds"])
def test_req402_builtin_flow_is_valid(tmp_path, configured):
    @hooks.step_kind("validate-plugin")
    def plugin(ctx):
        return None

    try:
        steps = (
            [
                "close-candidates",
                "release",
                "propose",
                "approve-proposal",
                "plan",
                "follow-up",
                "restart-self",
                "command:x",
                "human:y",
                "validate-plugin",
            ]
            if configured
            else None
        )
        assert validate(build(config(tmp_path, steps), "sys")) == []
    finally:
        hooks.STEP_KINDS.pop("validate-plugin")


def test_req402_unbounded_loop(doc):
    altered = copy.deepcopy(doc)
    edge = next(
        e
        for e in ticket(altered)["edges"]
        if e["from"] == "attempt-gate" and e["to"] == "implement"
    )
    edge["bound"] = None
    assert any(
        "ticket: cycle" in line and "attempt-gate" in line and "implement" in line
        for line in validate(altered)
    )


def test_req402_escalation_cycle_needs_its_bound(doc):
    edge = next(e for e in ticket(doc)["edges"] if e["id"] == "attempt-gate>implement:escalated")
    assert edge["bound"] == "escalations"
    edge["bound"] = None
    assert any("ticket: cycle" in line and "attempt-gate" in line for line in validate(doc))


def test_req402_unguarded_branch_move(doc):
    edge = next(e for e in ticket(doc)["edges"] if e["moves"] == "base")
    edge["guards"].remove("approval")
    assert validate(doc) == [f"ticket: edge {edge['id']}: moves base needs guard approval"]


def test_req402_dead_end(doc):
    graph = ticket(doc)
    graph["edges"] = [e for e in graph["edges"] if e["from"] != "review"]
    assert any(
        "ticket: node review" in line and "no path to an end" in line for line in validate(doc)
    )


def test_req403_valid_link(doc):
    doc["instances"] = [instance()]
    assert validate(doc) == []


def test_req403_unknown_step(doc):
    doc["instances"] = [{**instance(), "step": "ticket:deploy"}]
    assert validate(doc) == ["instance x-1: unknown step ticket:deploy"]


def test_req403_unknown_relation_end(doc):
    doc["instances"] = [instance()]
    doc["relations"] = [{"from": "x-1", "to": "x-9", "rel": "blocks"}]
    assert validate(doc) == ["relation x-1 -> x-9: unknown instance x-9"]


def path_record(duration_s=1.5):
    return {
        "step": "ticket:implement",
        "start": "2026-10-31T10:00:00Z",
        "end": "2026-10-31T10:00:01.5Z",
        "outcome": "done",
        "duration_s": duration_s,
    }


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {
            "role": None,
            "loops": {"sendbacks": 2},
            "path": [path_record()],
            "queue": 3,
        },
    ],
    ids=["no-optional-keys", "all-optional-keys"],
)
def test_req438_valid_overlay(doc, extra):
    doc["instances"] = [{**instance(), **extra}]
    assert validate(doc) == []


def test_req438_unknown_loop(doc):
    doc["instances"] = [{**instance(), "loops": {"retries": 1}}]
    assert validate(doc) == ["instance x-1: loops: unknown bound retries"]


def test_req438_path_unknown_step(doc):
    doc["instances"] = [{**instance(), "path": [{**path_record(), "step": "ticket:deploy"}]}]
    assert validate(doc) == ["instance x-1: path #1: unknown step ticket:deploy"]


def test_req438_boolean_queue(doc):
    doc["instances"] = [{**instance(), "queue": True}]
    problems = validate(doc)
    assert len(problems) == 1
    assert problems[0].startswith("instance x-1: queue:")


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("loops", {"sendbacks": -1}, "loops: sendbacks:"),
        ("loops", {"sendbacks": True}, "loops: sendbacks:"),
        ("path", [{k: v for k, v in path_record().items() if k != "end"}], "path #1: missing end"),
        ("path", [path_record(float("nan"))], "path #1: duration_s:"),
        ("path", [path_record(-1)], "path #1: duration_s:"),
        ("path", {}, "path:"),
        ("queue", 0, "queue:"),
        ("role", 1, "role:"),
    ],
    ids=[
        "negative-loop",
        "boolean-loop",
        "missing-path-end",
        "nan-duration",
        "negative-duration",
        "non-list-path",
        "zero-queue",
        "non-string-role",
    ],
)
def test_req438_invalid_overlay_shape(doc, key, value, expected):
    doc["instances"] = [{**instance(), key: value}]
    problems = validate(doc)
    assert len(problems) == 1
    assert problems[0].startswith(f"instance x-1: {expected}")


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        ((), None, "document: expected an object"),
        ((), {}, "document: missing schema"),
        (("levels",), {}, "document: invalid levels type"),
        (("levels", 2, "nodes", 0, "type"), "invalid", "ticket: node start: invalid type"),
        (("levels", 2, "nodes", 0, "actor"), "robot", "ticket: node start: invalid actor"),
        (("levels", 2, "nodes", 0, "actor"), [], "ticket: node start: invalid actor type"),
        (
            ("levels", 2, "edges", 0, "moves"),
            "main",
            "ticket: edge start>dispatch:ready: invalid moves",
        ),
        (
            ("levels", 2, "edges", 0, "moves"),
            {},
            "ticket: edge start>dispatch:ready: invalid moves type",
        ),
        (("levels", 2, "nodes", 1, "id"), "start", "ticket: node start: duplicate id"),
        (("levels", 2, "edges", 0, "to"), "missing", "unknown to node missing"),
        (("levels", 2, "edges", 0, "bound"), "missing", "unknown bound missing"),
        (("levels", 2, "edges", 0, "guards"), ["missing"], "unknown guard missing"),
        (("levels", 2, "edges", 0, "guards"), [{}], "invalid guard type"),
        (("instances", 0, "kind"), "agent", "instance x-1: invalid kind"),
        (
            ("levels", 2, "nodes", 1, "type"),
            "start",
            "ticket: expected exactly one start node, found 2",
        ),
        (("levels", 0, "nodes", 1, "type"), "task", "pipeline: no end node"),
        (("levels", 0, "edges"), [], "pipeline: node done is unreachable from start"),
        (("levels", 2, "nodes", 0), {}, "missing id"),
        (("levels", 2, "edges", 0), None, "expected an object"),
        (("levels", 2, "bounds", 0, "value"), [], "invalid value type"),
        (("levels", 2, "guards", 0, "id"), [], "invalid id type"),
        (("instances", 0, "step"), [], "instance x-1: invalid step type"),
        (("relations",), [{"from": [], "to": "x-1", "rel": "blocks"}], "invalid from type"),
    ],
    ids=[
        "bad-document",
        "missing-keys",
        "bad-levels-type",
        "bad-type",
        "bad-actor",
        "bad-actor-type",
        "bad-moves",
        "bad-moves-type",
        "duplicate-id",
        "unknown-node",
        "unknown-bound",
        "unknown-guard",
        "bad-guard-type",
        "unknown-instance-kind",
        "two-starts",
        "no-end",
        "unreachable-node",
        "missing-node-keys",
        "bad-edge-type",
        "bad-bound-type",
        "bad-guard-id-type",
        "bad-step-type",
        "bad-relation-type",
    ],
)
def test_req402_shape(doc, path, value, expected):
    doc["instances"] = [instance()]
    if not path:
        altered = value
    else:
        altered = doc
        target = altered
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    assert any(expected in line for line in validate(altered))


@pytest.mark.parametrize("value", [[], "orch-flow", 1])
def test_req402_validate_empty_and_non_dict_input(value):
    problems = validate(value)
    assert problems and all(isinstance(p, str) for p in problems)


def test_req682_definition_shows_the_bound(doc):
    bounds = {b["id"]: b for b in ticket(doc)["bounds"]}
    assert bounds["conflict-sendbacks"]["key"] == "general.max_conflict_sendbacks"
    assert validate(doc) == []
