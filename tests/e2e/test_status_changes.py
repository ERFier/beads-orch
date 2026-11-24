"""`orch status` Changes block (ADR-0019 Decision 6)."""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"


def _epic(ws, title, labels="", children=0):
    epic = ws.bd(REPO, "create", title, "-t", "epic", "-l", labels)["id"]
    for n in range(children):
        ws.bd(REPO, "create", f"Child {n}", "-t", "task", "--parent", epic)
    return epic


def _specs(ws, specs):
    state = ws.sys / ".orchestra" / "state.json"
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps({"specs": specs}), encoding="utf-8")


def _changes(out):
    lines = out.splitlines()
    if "Changes:" not in lines:
        return None
    block = []
    for line in lines[lines.index("Changes:") + 1 :]:
        if not line.startswith("  "):
            break
        block.append(line)
    return block


def test_open_tickets(workspace):
    ws = workspace()
    epic = _epic(ws, "x", children=2)
    one = _epic(ws, "y", children=1)
    _specs(
        ws,
        {
            f"{REPO}:openspec/changes/x": {"integration_branch": "feature/x", "epic": epic},
            f"{REPO}:openspec/changes/y": {"integration_branch": "feature/y", "epic": one},
        },
    )
    assert _changes(ws.orch("status")) == [
        f"  feature/x  change x (epic {epic}): 2 open tickets",
        f"  feature/y  change y (epic {one}): 1 open ticket",
    ]


def test_waiting_for_approval(workspace):
    ws = workspace()
    epic = _epic(ws, "x", labels="ready-to-merge")
    _specs(
        ws,
        {
            f"{REPO}:openspec/changes/x": {
                "integration_branch": "feature/x",
                "epic": epic,
                "change_merge": "pending",
            }
        },
    )
    assert _changes(ws.orch("status")) == [
        f"  feature/x  change x (epic {epic}): needs your approval → orch approve {epic}"
    ]


def test_held_conflict_needs_human_and_blocked(workspace):
    ws = workspace()
    a = _epic(ws, "a")
    b = _epic(ws, "b", labels="needs-human")
    c = _epic(ws, "c")
    _specs(
        ws,
        {
            f"{REPO}:changes/a": {
                "integration_branch": "feature/a",
                "epic": a,
                "conflict": ["a.py", "b.py"],
            },
            f"{REPO}:changes/b": {
                "integration_branch": "feature/b",
                "epic": b,
                "change_merge": "pending",
            },
            f"{REPO}:changes/c": {"epic": c, "blocked": "branch exists"},
        },
    )
    assert _changes(ws.orch("status")) == [
        f"  feature/a  change a (epic {a}): held — base conflict in a.py, b.py",
        f"  feature/b  change b (epic {b}): held — needs human",
        f"  feature/c  change c (epic {c}): held — branch exists",
    ]


def test_status_during_a_resolution(workspace):
    ws = workspace()
    a = _epic(ws, "a")
    b = _epic(ws, "b")
    _specs(
        ws,
        {
            f"{REPO}:changes/a": {
                "integration_branch": "feature/a",
                "epic": a,
                "conflict": ["a.py"],
                "conflict_ticket": "t-1",
            },
            f"{REPO}:changes/b": {
                "integration_branch": "feature/b",
                "epic": b,
                "conflict": ["b.py"],
                "conflict_ticket": "",
            },
        },
    )
    assert _changes(ws.orch("status")) == [
        f"  feature/a  change a (epic {a}): held — base conflict in a.py; resolving in t-1",
        f"  feature/b  change b (epic {b}): held — base conflict in b.py",
    ]


def test_parts_joined(workspace):
    ws = workspace()
    epic = _epic(ws, "x", children=3)
    _specs(
        ws,
        {
            f"{REPO}:changes/x": {
                "integration_branch": "feature/x",
                "epic": epic,
                "conflict": ["a.py"],
            }
        },
    )
    assert _changes(ws.orch("status")) == [
        f"  feature/x  change x (epic {epic}): 3 open tickets; held — base conflict in a.py"
    ]


def test_no_open_records_no_block(workspace):
    ws = workspace()
    assert "Changes:" not in ws.orch("status")
    epic = _epic(ws, "x")
    _specs(
        ws,
        {
            f"{REPO}:changes/x": {"integration_branch": "feature/x", "epic": epic, "done": True},
            f"{REPO}:changes/y": {"epic": epic},
        },
    )
    assert "Changes:" not in ws.orch("status")


NOT_STARTED = "not started (branch created with the first ticket)"


@pytest.mark.parametrize(
    "key, rec, branch, name, with_epic",
    [
        (
            "openspec/changes/bd-maintenance",
            {"integration": True, "integration_branch": None},
            "feature/bd-maintenance",
            "bd-maintenance",
            True,
        ),
        (
            "openspec/changes/bd-maintenance",
            {"integration": True, "integration_branch": None},
            "feature/bd-maintenance",
            "bd-maintenance",
            False,
        ),
        (
            "bug-batch/b1",
            {"integration": True, "integration_branch": None},
            "fix/bugs-b1",
            "b1",
            True,
        ),
        (
            "replan/t-9",
            {"integration": True, "integration_branch": None, "branch_prefix": "fix"},
            "fix/replan-t-9",
            "t-9",
            True,
        ),
    ],
)
def test_planned_change_before_its_branch_is_listed(workspace, key, rec, branch, name, with_epic):
    ws = workspace()
    epic = _epic(ws, name, children=10) if with_epic else ""
    _specs(
        ws,
        {
            f"{REPO}:{key}": {**rec, "epic": epic},
            f"{REPO}:openspec/changes/unplanned": {"epic": epic},
        },
    )
    tickets = "10 open tickets; " if with_epic else ""
    assert _changes(ws.orch("status")) == [
        f"  {branch}  change {name} (epic {epic}): {tickets}{NOT_STARTED}"
    ]


def test_records_without_text(workspace):
    ws = workspace()
    closed = _epic(ws, "d")
    ws.bd(REPO, "close", closed)
    plain = _epic(ws, "p")
    _specs(
        ws,
        {
            f"{REPO}:changes/n": {"integration_branch": "feature/n"},
            f"{REPO}:changes/d": {"integration_branch": "feature/d", "epic": closed},
            f"{REPO}:changes/p": {
                "integration_branch": "feature/p",
                "epic": plain,
                "change_merge": "pending",
            },
        },
    )
    assert _changes(ws.orch("status")) == [
        f"  feature/d  change d (epic {closed})",
        "  feature/n  change n (epic )",
        f"  feature/p  change p (epic {plain})",
    ]


def _pipeline_ws(ws, state, integration_branches):
    """A csaf-toolkit pipeline with one change slot and the given state (REQ-619)."""
    toml = ws.sys / "orch.toml"
    flag = "integration_branches = true\n" if integration_branches else ""
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(f"[repos.{REPO}]", f"[repos.{REPO}]\n{flag}")
        + f'\n[repos.{REPO}.pipeline]\nsteps = ["propose", "plan"]\npropose_role = "impl-complex"\n',
        encoding="utf-8",
    )
    path = ws.sys / ".orchestra" / "state.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def _in_flight(name):
    return {
        "name": name,
        "key": f"{REPO}:openspec/changes/{name}",
        "change_ticket": f"c-{name}",
        "plan": f"p-{name}",
        "run": "123456789abc",
    }


def test_req619_unit_without_a_plan_record(workspace):
    ws = workspace()
    _pipeline_ws(ws, {"pipeline": {REPO: {"v": 1, "in_flight": [_in_flight("y")]}}}, True)
    out = ws.orch("status")
    assert f"Changes in flight: {REPO} 1/1 (y)" in out.splitlines()
    assert _changes(out) == ["  feature/y  change y: not planned yet"]


def test_req619_repo_without_integration_branches(workspace):
    ws = workspace()
    epic = _epic(ws, "y", children=2)
    state = {
        "pipeline": {REPO: {"v": 1, "in_flight": [_in_flight("y")]}},
        "specs": {f"{REPO}:openspec/changes/y": {"epic": epic}},
    }
    _pipeline_ws(ws, state, False)
    out = ws.orch("status")
    assert f"Changes in flight: {REPO} 1/1 (y)" in out.splitlines()
    assert _changes(out) == [f"  -  change y (epic {epic}): 2 open tickets"]


def test_req619_planned_change_before_its_branch(workspace):
    ws = workspace()
    epic = _epic(ws, "x", children=10)
    state = {"specs": {f"{REPO}:openspec/changes/x": {"epic": epic, "integration": True}}}
    _pipeline_ws(ws, state, True)
    assert _changes(ws.orch("status")) == [
        f"  feature/x  change x (epic {epic}): 10 open tickets; {NOT_STARTED}"
    ]


def test_req619_no_change_units_no_section(workspace):
    ws = workspace()
    _pipeline_ws(ws, {}, True)
    out = ws.orch("status")
    assert "Changes:" not in out.splitlines()
    assert not any(line.startswith("Changes in flight:") for line in out.splitlines())
