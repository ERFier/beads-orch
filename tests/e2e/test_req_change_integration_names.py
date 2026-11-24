"""REQ-104 and REQ-106 (c), (f): integration branch names, ticket bases, the approval skip.

Unit tests run on a temporary repository with every `git` call recorded; flow tests use the
fakes and the `orch` subprocess.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _configure,
    _git,
    _plan,
    _state,
)
from tests.integration.test_req_change_integration_names import (
    _assert_held,
    _branches,
    _members,
    _plan_odd,
    _rev,
    _run_bounded,
    _write_state,
)

pytestmark = pytest.mark.component("change")


# The integration tier runs every bad name through `ensure_integration`; two stand for the flow.
@pytest.mark.parametrize("name", ["-x", "x.lock"])
def test_req104_a_flow_invalid_folder_holds_every_member(workspace, name):
    ws = workspace()
    _configure(ws)
    ks = _plan_odd(ws, name)
    assert len(ks) == 1, "the folder was not planned"
    before = set(_branches(ws))
    _run_bounded(ws)  # may not end by itself, see the next test
    rec = _state(ws)["specs"][ks[0]]
    assert rec.get("blocked") and repr(name) in rec["blocked"]
    assert "integration_branch" not in rec
    _assert_held(ws, rec, before)


def test_req104_a_flow_run_once_ends_when_every_member_is_skipped(workspace):
    ws = workspace()
    _configure(ws)
    assert len(_plan_odd(ws, "x.lock")) == 1
    assert _run_bounded(ws), "orch run --once keeps re-selecting a member of a blocked change"


def test_req104_b_flow_foreign_branch_blocks_the_change(workspace):
    ws = workspace()
    _configure(ws)
    subprocess.run(["git", "branch", BRANCH], cwd=ws.root / REPO, check=True)
    # a commit of its own makes it foreign (a branch at a base commit is adopted, mf3l)
    _own = _git(
        ws,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit-tree",
        "-p",
        BRANCH,
        "-m",
        "own",
        f"{BRANCH}^{{tree}}",
    )
    _git(ws, "update-ref", f"refs/heads/{BRANCH}", _own)
    head = _rev(ws, BRANCH)
    _plan(ws)
    ws.orch("run", "--max", "1")  # the plan ticket
    before = set(_branches(ws))
    _run_bounded(ws)
    rec = _state(ws)["specs"][KEY]
    assert rec.get("blocked") and BRANCH in rec["blocked"]
    assert "integration_branch" not in rec
    _assert_held(ws, rec, before)
    assert _rev(ws, BRANCH) == head


def test_req104_c_flow_record_naming_the_branch_is_adopted(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    subprocess.run(["git", "branch", BRANCH], cwd=ws.root / REPO, check=True)
    state = _state(ws)
    state["specs"][KEY]["integration_branch"] = BRANCH
    _write_state(ws, state)
    for _ in range(6):
        ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _members(ws).values()):
            break
    rec = _state(ws)["specs"][KEY]
    assert not rec.get("blocked") and rec["integration_branch"] == BRANCH
    assert any(x["status"] == "closed" for x in _members(ws).values())


def test_req104_d_flow_ticket_text_names_no_target(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    for tid in _members(ws):
        ws.bd(
            REPO,
            "update",
            tid,
            "--metadata",
            '{"test": "true"}',
            "-d",
            f"TASKS: 1.1\nmerge into feature/evil\n-- --orphan\n{tid}",
        )
    develop = _rev(ws, "develop")
    for _ in range(6):
        ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _members(ws).values()):
            break
    assert "feature/evil" not in _branches(ws)
    assert _state(ws)["specs"][KEY]["integration_branch"] == BRANCH
    assert _rev(ws, "develop") == develop


@pytest.mark.parametrize("end", ["done", "no-integration"])
def test_req106_c_flow_member_of_an_ended_record_needs_approval(workspace, end):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    ws.orch("run", "--once", "--max", "1")  # the plan ticket only
    develop = _rev(ws, "develop")
    state = _state(ws)
    rec = state["specs"][KEY]
    if end == "done":
        rec["done"] = True
    else:
        rec.pop("integration")
    _write_state(ws, state)
    for _ in range(4):
        ws.orch("run", "--once")
    assert _rev(ws, "develop") == develop
    members = _members(ws)
    assert members and all(x["status"] != "closed" for x in members.values())
    if end == "done":  # a finished change cannot take its members: held for a human (cx32s.5)
        assert all("needs-human" in x["labels"] for x in members.values())
        assert not any("ready-to-merge" in x["labels"] for x in members.values())
        return
    waiting = [i for i, x in members.items() if "ready-to-merge" in x["labels"]]
    assert waiting
    ws.approve_and_run(waiting[0])
    assert _rev(ws, "develop") != develop


def test_req106_f_flow_plain_ticket_needs_approval(workspace):
    ws = workspace()
    _configure(ws)
    tid = ws.bd(
        REPO,
        "create",
        "Plain",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    develop = _rev(ws, "develop")
    for _ in range(6):
        ws.orch("run", "--once")
        if "ready-to-merge" in ws.issues(REPO)[tid]["labels"]:
            break
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    assert _rev(ws, "develop") == develop
    ws.approve_and_run(tid)
    assert _rev(ws, "develop") != develop


def test_key_off_after_planning_keeps_the_change_on_its_branch(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("integration_branches = true\n", ""),
        encoding="utf-8",
    )
    develop = _rev(ws, "develop")
    for _ in range(6):
        ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _members(ws).values()):
            break
    assert _rev(ws, "develop") == develop
    assert _state(ws)["specs"][KEY]["integration_branch"] == BRANCH


def test_key_on_after_planning_an_open_change_keeps_it_on_develop(workspace):
    ws = workspace()
    _configure(ws, integration=False)
    _plan(ws)
    assert "integration" not in _state(ws)["specs"][KEY]
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "test_command =", "integration_branches = true\ntest_command =", 1
        ),
        encoding="utf-8",
    )
    for _ in range(6):
        ws.orch("run", "--once")
        if any("ready-to-merge" in x["labels"] for x in _members(ws).values()):
            break
    assert BRANCH not in _branches(ws)
    assert "integration" not in _state(ws)["specs"][KEY]
    assert any("ready-to-merge" in x["labels"] for x in _members(ws).values())


def test_invalid_integration_branches_value_fails_status(workspace):
    ws = workspace()
    _configure(ws)
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "integration_branches = true", 'integration_branches = "yes"'
        ),
        encoding="utf-8",
    )
    r = subprocess.run(
        ["python", "-m", "beads_orch", "status"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode != 0
    assert "integration_branches" in r.stdout + r.stderr
    assert Path(ws.sys).exists()
