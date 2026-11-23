"""Spec Kit feature folders as planning input."""

from __future__ import annotations

import subprocess

import pytest

from beads_orch.adapters.specs import SPEC_LINE, check_path

pytestmark = pytest.mark.component("change")

SPEC = "# Feature Specification: Export advisories\n\n## User Scenarios\n- P1: export as JSON\n"
TASKS = """# Tasks: Export advisories

## Phase 3.1: Setup
- [ ] T001 [P] Add export module skeleton in src/export.py
- [ ] T002 [P] Add contract test for the export schema
## Phase 3.3: Core
- [ ] T003 Implement JSON export (depends on T001)
"""


def add_spec(ws, repo, branch=None, path="specs/001-export"):
    d = ws.root / repo
    if branch:
        subprocess.run(["git", "switch", "-qc", branch], cwd=d, check=True)
    f = d / path
    (f / "contracts").mkdir(parents=True)
    (f / "spec.md").write_text(SPEC)
    (f / "plan.md").write_text("# Implementation Plan\n")
    (f / "contracts" / "export.json").write_text("{}\n")
    (f / "tasks.md").write_text(TASKS)
    subprocess.run(["git", "add", "."], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "Add export spec"], cwd=d, check=True)
    if branch:
        subprocess.run(["git", "switch", "-q", "-"], cwd=d, check=True)


def spec_tickets(ws, repo):
    return [x for x in ws.issues(repo).values() if x["title"].startswith("Implement spec task")]


def test_repo_plan_must_account_for_every_task(workspace):
    ws = workspace()
    add_spec(ws, "csaf-toolkit")
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--spec", "specs/001-export").strip()
    plan = ws.issues("csaf-toolkit")[tid]
    assert plan["title"] == "Plan: 001-export: Export advisories" and "spec" in plan["labels"]

    out = ws.orch("run", "--max", "1")  # the fake planner forgets T003 on its first attempt
    assert "plan misses spec tasks T003" in out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"
    assert "needs-human" not in ws.issues("csaf-toolkit")[tid]["labels"]

    ws.orch("run", "--max", "1")  # the retry gets the gap and the already created tickets
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    titles = sorted(x["title"] for x in spec_tickets(ws, "csaf-toolkit"))
    assert titles == [f"Implement spec task T00{n}" for n in (1, 2, 3)]  # nothing twice
    assert all(
        "Spec: csaf-toolkit:specs/001-export" in x["description"]
        for x in spec_tickets(ws, "csaf-toolkit")
    )

    ws.cycle(4)
    assert all(x["status"] == "closed" for x in spec_tickets(ws, "csaf-toolkit"))
    # the planner never touched the frozen feature folder
    show = subprocess.run(
        ["git", "show", "develop:specs/001-export/tasks.md"],
        cwd=ws.root / "csaf-toolkit",
        capture_output=True,
        text=True,
        check=True,
    )
    assert show.stdout == TASKS


def test_system_spec_reaches_the_repo_architect(workspace):
    ws = workspace()
    add_spec(ws, "sys")
    ws.orch("plan", "--spec", "specs/001-export")
    ws.orch("run", "--once")
    tickets = spec_tickets(ws, "csaf-toolkit")
    assert tickets, "the delegated work package was not refined from the system spec"
    assert all("Spec: sys:specs/001-export" in x["description"] for x in tickets)


def test_spec_must_be_on_the_base_branch(workspace):
    ws = workspace()
    add_spec(ws, "csaf-toolkit", branch="001-export")  # Spec Kit's own feature branch
    out = ws.orch("plan", "--repo", "csaf-toolkit", "--spec", "specs/001-export", check=False)
    assert "merge it into develop first" in out
    assert ws.issues("csaf-toolkit") == {}  # refused before any ticket was created


@pytest.mark.parametrize("bad", ["../other/specs/001", "/abs/specs/001", ""])
def test_spec_paths_stay_inside_the_repo(bad):
    with pytest.raises(ValueError):
        check_path(bad)


def test_spec_line_parsing():
    assert SPEC_LINE.search("x\nSpec: specs/001-a\n").group("repo") is None
    m = SPEC_LINE.search("Spec: csaf-system:specs/001-a")
    assert (m.group("repo"), m.group("path")) == ("csaf-system", "specs/001-a")


def test_constitution_points_to_the_binding_rules(workspace):
    ws = workspace()
    out = ws.orch("spec-context", "--repo", "csaf-toolkit", "--format", "speckit")
    assert "# csaf-toolkit Constitution" in out
    assert "`AGENTS.md`" in out and "`docs/adr/`" in out and "`true`" in out


def test_folder_with_a_late_child_is_not_finished_until_it_closes(workspace):
    import json

    ws = workspace()
    add_spec(ws, "csaf-toolkit")
    ws.orch("plan", "--repo", "csaf-toolkit", "--spec", "specs/001-export")
    ws.orch("run", "--max", "1")
    ws.orch("run", "--max", "1")
    state_file = ws.root / "sys" / ".orchestra" / "state.json"

    def rec():
        return json.loads(state_file.read_text(encoding="utf-8"))["specs"][
            "csaf-toolkit:specs/001-export"
        ]

    epic = rec()["epic"]
    late = ws.bd("csaf-toolkit", "create", "Late", "-t", "task", "--parent", epic, "-d", "x")["id"]
    ws.cycle(8)
    assert all(x["status"] == "closed" for x in spec_tickets(ws, "csaf-toolkit"))
    assert not rec().get("done") and ws.issues("csaf-toolkit")[epic]["status"] != "closed"
    assert rec()["waiting_for"] == [late]

    ws.bd("csaf-toolkit", "close", late, "--reason", "x")
    ws.orch("run", "--once")
    assert rec()["done"] and ws.issues("csaf-toolkit")[epic]["status"] == "closed"
