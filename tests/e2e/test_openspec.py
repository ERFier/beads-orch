"""OpenSpec changes: planning, deterministic archiving, and delta plans for revised folders."""

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch.adapters import openspec, speckit

pytestmark = pytest.mark.component("change")

LIVING = "# export\n\n### Requirement: CSV export\nThe system SHALL export cases as CSV.\n"
PROPOSAL = "# Proposal: Add JSON export\n\n## Why\nConsumers need JSON.\n\n## Out of scope\nXML.\n"
DELTA = (
    "## ADDED Requirements\n\n### Requirement: JSON export\nThe system SHALL export cases "
    "as JSON.\n\n#### Scenario: export one case\n- WHEN a case is exported with --format json\n"
    "- THEN the output is valid JSON\n"
)
TASKS = """# Tasks

## 1. Writer
- [ ] 1.1 Add a JSON writer
- [ ] 1.2 Register the --format option

## 2. Tests
- [ ] 2.1 Add scenario tests for JSON export
"""
CHANGE = "openspec/changes/add-json-export"
CHANGE_NAME = "add-json-export"


def git(ws, repo, *args):
    return subprocess.run(
        ["git", *args],
        cwd=ws.root / repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout


def add_change(ws, repo="csaf-toolkit"):
    d = ws.root / repo
    (d / "openspec/specs/export").mkdir(parents=True)
    (d / "openspec/specs/export/spec.md").write_text(LIVING)
    c = d / CHANGE
    (c / "specs/export").mkdir(parents=True)
    (c / "proposal.md").write_text(PROPOSAL)
    (c / "design.md").write_text("# Design\nReuse the CSV writer's structure.\n")
    (c / "tasks.md").write_text(TASKS)
    (c / "specs/export/spec.md").write_text(DELTA)
    how = d / "docs/guide/how/json-export.md"
    how.parent.mkdir(parents=True)
    how.write_text(
        "# JSON export\n\nSee [the delta spec](../../../" + CHANGE + "/specs/export/spec.md).\n"
    )
    git(ws, repo, "add", ".")
    git(ws, repo, "commit", "-qm", "Propose JSON export")


def change_tickets(ws, repo="csaf-toolkit"):
    return {
        x["title"]: x
        for x in ws.issues(repo).values()
        if x["title"].startswith(("Implement spec task", "Implement revised spec task"))
    }


def test_change_is_planned_built_and_archived(workspace):
    ws = workspace()
    add_change(ws)
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    plan = ws.issues("csaf-toolkit")[tid]
    assert (
        plan["title"] == "Plan: add-json-export: Add JSON export"
        and "spec:openspec" in plan["labels"]
    )

    ws.cycle(6)
    assert sorted(change_tickets(ws)) == [f"Implement spec task {t}" for t in ("1.1", "1.2", "2.1")]
    archive = [x for x in ws.issues("csaf-toolkit").values() if x["title"].startswith("Archive")]
    assert len(archive) == 1 and archive[0]["status"] == "closed"
    assert ws.open_ids("csaf-toolkit") == []

    tree = git(ws, "csaf-toolkit", "ls-tree", "-r", "--name-only", "develop")
    assert f"{CHANGE}/proposal.md" not in tree
    assert "-add-json-export/proposal.md" in tree  # moved to openspec/changes/archive/
    living = git(ws, "csaf-toolkit", "show", "develop:openspec/specs/export/spec.md")
    assert "Requirement: CSV export" in living and "Requirement: JSON export" in living
    how = git(ws, "csaf-toolkit", "show", "develop:docs/guide/how/json-export.md")
    assert "(../../../openspec/specs/export/spec.md)" in how and "openspec/changes/" not in how
    subjects = git(ws, "csaf-toolkit", "log", "--no-merges", "--format=%s", "develop")
    assert "Archive OpenSpec change add-json-export" in subjects

    labelled = ws.bd("csaf-toolkit", "list", "--all", "--label", "change:add-json-export")
    ids = {x["id"] for x in labelled}
    assert tid in ids
    assert {x["id"] for x in change_tickets(ws).values()} <= ids
    assert all(x["id"] in ids for x in archives(ws))


def test_archive_that_drops_the_delta_specs_is_refused(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_OPENSPEC_DROP", "1")  # reproduces the reported OpenSpec bug
    ws = workspace()
    add_change(ws)
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    ws.cycle(6)
    archive = next(
        x for x in ws.issues("csaf-toolkit").values() if x["title"].startswith("Archive")
    )
    assert "needs-human" in archive["labels"]
    tree = git(ws, "csaf-toolkit", "ls-tree", "-r", "--name-only", "develop")
    assert f"{CHANGE}/proposal.md" in tree  # nothing was archived on develop


def test_archive_that_leaves_its_lock_behind_is_refused(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_OPENSPEC_LOCK", "1")
    ws = workspace()
    add_change(ws)
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    ws.cycle(6)
    archive = next(
        x for x in ws.issues("csaf-toolkit").values() if x["title"].startswith("Archive")
    )
    assert "needs-human" in archive["labels"]
    tree = git(ws, "csaf-toolkit", "ls-tree", "-r", "--name-only", "develop")
    assert ".openspec-archive.lock" not in tree
    assert f"{CHANGE}/proposal.md" in tree  # nothing was archived on develop


def archive_of(ws):
    return next(x for x in ws.issues("csaf-toolkit").values() if x["title"].startswith("Archive"))


def change_epic(ws):
    """The change's epic: the ticket titled `Change <name>` that orch files for the change."""
    issues = ws.issues("csaf-toolkit").items()
    return next(k for k, x in issues if x["title"] == f"Change {CHANGE_NAME}")


def test_archive_ticket_takes_the_priority_of_its_change(workspace):
    ws = workspace()
    add_change(ws)
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", CHANGE_NAME)
    ws.bd("csaf-toolkit", "update", change_epic(ws), "--priority", "1")  # more urgent than P2
    ws.cycle(6)
    assert archive_of(ws)["status"] == "closed" and archive_of(ws)["priority"] == 1


def test_open_archive_ticket_is_raised_when_its_change_rises(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_OPENSPEC_DROP", "1")  # the archive stays open (needs-human)
    ws = workspace()
    add_change(ws)
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", CHANGE_NAME)
    ws.cycle(6)
    before = archive_of(ws)
    assert before["status"] != "closed" and before["priority"] > 0
    ws.bd("csaf-toolkit", "update", change_epic(ws), "--priority", "0")
    ws.orch("run", "--once")  # a later sync pass raises the open archive ticket
    assert archive_of(ws)["priority"] == 0


def test_revised_change_is_planned_as_a_delta(workspace):
    ws = workspace()
    add_change(ws)
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    ws.orch("run", "--max", "1")  # plan only; the three tickets stay open
    first = change_tickets(ws)
    assert sorted(first) == [f"Implement spec task {t}" for t in ("1.1", "1.2", "2.1")]

    out = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export", check=False)
    assert "has not changed since it was planned" in out

    revised = (
        TASKS.replace("- [ ] 1.1 Add a JSON writer\n", "")
        .replace("Register the --format option", "Register the --format and --pretty options")
        .replace(
            "- [ ] 2.1 Add scenario tests for JSON export\n",
            "- [ ] 2.1 Add scenario tests for JSON export\n- [ ] 2.2 Document JSON export\n",
        )
    )
    (ws.root / "csaf-toolkit" / CHANGE / "tasks.md").write_text(revised)
    git(ws, "csaf-toolkit", "commit", "-qam", "Revise the JSON export change")

    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    replan = ws.issues("csaf-toolkit")[tid]
    assert (
        replan["title"] == "Replan: add-json-export: Add JSON export"
        and "spec-delta" in replan["labels"]
    )
    out = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export", check=False)
    assert "already has an open planning ticket" in out

    ws.orch("run", "--max", "1")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    now = change_tickets(ws)
    assert now["Implement spec task 1.1"]["status"] == "closed"  # withdrawn
    old = now["Implement spec task 1.2"]
    assert old["status"] == "closed"  # superseded, and the lifecycle guard left it closed
    new_id = next(
        i
        for i, x in ws.issues("csaf-toolkit").items()
        if x["title"] == "Implement revised spec task 1.2"
    )
    assert [new_id, "supersedes"] in old["links"]
    assert now["Implement spec task 2.1"]["status"] == "open"  # unchanged, untouched
    assert {"Implement revised spec task 1.2", "Implement revised spec task 2.2"} <= set(now)
    assert sum(t.startswith("Implement spec task 2.1") for t in now) == 1  # nothing duplicated


def test_unknown_folder_is_refused(workspace):
    ws = workspace()
    out = ws.orch("plan", "--repo", "csaf-toolkit", "--spec", "docs", check=False)
    assert "has no proposal.md or spec.md" in out
    assert ws.issues("csaf-toolkit") == {}


def test_task_parsing_ignores_the_checkbox_state(tmp_path):
    (tmp_path / "tasks.md").write_text("- [x] 1.1 Done thing\n- [ ] 1.2. Open thing\n## 2. X\n")
    assert openspec.tasks(tmp_path) == {"1.1": "Done thing", "1.2": "Open thing"}
    (tmp_path / "tasks.md").write_text("- [X] T001 [P] Setup\n- [ ] T002 Core\nT003 not a task\n")
    assert speckit.tasks(tmp_path) == {"T001": "[P] Setup", "T002": "Core"}


def plan_state(ws, tid):
    state = json.loads((ws.root / "sys" / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    return state["tickets"][f"csaf-toolkit:{tid}"], state["specs"]


def test_openspec_epic_spec_tasks_line_sends_the_plan_back(workspace, monkeypatch):
    """A Spec tasks line on an epic is invalid: the plan is sent back, nothing is recorded."""
    monkeypatch.setenv("FAKE_EPIC_SPEC_TASKS", "1")
    ws = workspace()
    add_change(ws)
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    epic = ws.issues("csaf-toolkit")[tid.split(".")[0]]  # the change ticket is the plan's epic
    db = ws.root / "csaf-toolkit" / ".beads" / "db.json"
    data = json.loads(db.read_text(encoding="utf-8"))
    data["i"][epic["id"]]["description"] += "\nSpec tasks: 1.1, 1.2, 2.1"
    db.write_text(json.dumps(data), encoding="utf-8")
    ws.orch("run", "--max", "1")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"
    st, specs_state = plan_state(ws, tid)
    assert (
        epic["id"] in st["findings"]
        and "(an epic gets no Spec tasks line)" not in ""
        and "1.1, 1.2, 2.1" in st["findings"]
    )
    assert "an epic gets no Spec tasks line" in st["findings"]
    assert not specs_state.get(f"csaf-toolkit:{CHANGE}", {}).get("commit")


def test_claim_without_a_ticket_is_sent_back_and_fixed_on_retry(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_PLAN_CLAIM_ONLY", "2.1")
    ws = workspace()
    add_change(ws)
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    ws.orch("run", "--max", "1")
    st, _ = plan_state(ws, tid)
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open" and st["attempts"] == 1
    assert "tasks of tasks.md: 2.1." in st["findings"]
    assert "lists 2.1 as covered, but no ticket names it" in st["findings"]
    ws.orch("run", "--max", "1")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    assert sorted(change_tickets(ws)) == [f"Implement spec task {t}" for t in ("1.1", "1.2", "2.1")]


def test_followup_ticket_with_a_spec_tasks_line_covers_its_tasks(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_PLAN_FOLLOWUP", "1")
    ws = workspace()
    add_change(ws)
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    ws.orch("run", "--max", "1")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    _, specs_state = plan_state(ws, tid)
    followup = next(
        x for x in ws.issues("csaf-toolkit").values() if x["title"] == "Follow-up spec tasks"
    )
    assert specs_state[f"csaf-toolkit:{CHANGE}"]["tickets"][followup["id"]] == ["2.1"]


@pytest.mark.parametrize("scenario", ["epic-in-tickets", "stale-open-plan"])
def test_openspec_epic_in_state_tickets_backwards_compat(workspace, scenario):
    """Old or damaged state.json does not deadlock the change.

    epic-in-tickets: sync_specs must exclude rec['epic'] from the closed check even when it
    appears in rec['tickets'] (written by an older dispatcher that did not have the
    record_plan fix). stale-open-plan: a lost update restored open_plan of a finished planning
    ticket; sync_specs clears it and the archive ticket is created.
    """
    ws = workspace()
    add_change(ws)
    plan_tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    ws.orch("run", "--max", "1")  # dispatch planning ticket; work tickets are now in Beads

    state_file = ws.root / "sys" / ".orchestra" / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    rec = state["specs"]["csaf-toolkit:openspec/changes/add-json-export"]
    if scenario == "epic-in-tickets":
        # inject the epic into rec["tickets"] to simulate an old state.json
        rec["tickets"][rec["epic"]] = ["1.1"]  # any non-empty task list triggers the old bug
    else:
        assert ws.issues("csaf-toolkit")[plan_tid]["status"] == "closed"
        rec["open_plan"] = plan_tid
    state_file.write_text(json.dumps(state), encoding="utf-8")

    ws.cycle(6)  # work tickets run + merged; archive created + closed; epic closed
    archive = [x for x in ws.issues("csaf-toolkit").values() if x["title"].startswith("Archive")]
    assert len(archive) == 1 and archive[0]["status"] == "closed"
    assert ws.open_ids("csaf-toolkit") == []
    assert "open_plan" not in plan_state_record(ws)


def test_change_names_are_safe_for_the_command_line():
    assert openspec.change_name("openspec/changes/add-json-export") == "add-json-export"
    for bad in ("openspec/changes/x;rm -rf", "openspec/changes/-flag", "openspec/changes/Ü"):
        try:
            openspec.change_name(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_template_heading_plan_is_named_after_folder(workspace):
    ws = workspace()
    add_change(ws)
    c = ws.root / "csaf-toolkit/openspec/changes/plan-integrity"
    (c / "specs").mkdir(parents=True)
    (c / "proposal.md").write_text("# Proposal\n\n## Why\nIntegrity.\n")
    (c / "tasks.md").write_text(TASKS)
    git(ws, "csaf-toolkit", "add", ".")
    git(ws, "csaf-toolkit", "commit", "-qm", "Propose plan-integrity")
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "plan-integrity").strip()
    assert ws.issues("csaf-toolkit")[tid]["title"] == "Plan: plan-integrity"


def planned_epic(ws):
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    ws.orch("run", "--max", "1")
    return plan_state_record(ws)["epic"]


def plan_state_record(ws):
    state = json.loads((ws.root / "sys" / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    return state["specs"][f"csaf-toolkit:{CHANGE}"]


def add_late(ws, epic):
    out = ws.bd("csaf-toolkit", "create", "Late", "-t", "task", "--parent", epic, "-d", "x")
    return out["id"]


def archives(ws):
    return [x for x in ws.issues("csaf-toolkit").values() if x["title"].startswith("Archive")]


def test_failing_label_add_is_logged_and_the_plan_still_closes(workspace, monkeypatch):
    ws = workspace()
    add_change(ws)
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    monkeypatch.setenv("FAKE_BD_FAIL", f"label add {tid} change:add-json-export")
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: could not add label change:add-json-export" in out, out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    assert "Traceback" not in out


def test_sent_back_archive_ticket_retries_from_the_fixed_integration_branch(workspace, tmp_path):
    ws = workspace()
    add_change(ws)
    repo, branch = ws.root / "csaf-toolkit", "feature/add-json-export"
    marker = tmp_path / "failed-once"
    # The first archived candidate fails the merge gate and, as the fix made in between, commits
    # FIX.md to the integration branch; a candidate without FIX.md can never pass afterwards.
    fixer = tmp_path / "fix.sh"
    fixer.write_text(
        f"set -e; export GIT_INDEX_FILE={tmp_path}/idx; cd {repo}\n"
        f"git read-tree refs/heads/{branch}\n"
        "blob=$(echo fix | git hash-object -w --stdin)\n"
        "git update-index --add --cacheinfo 100644,$blob,FIX.md\n"
        'commit=$(git commit-tree "$(git write-tree)" -p refs/heads/' + branch + " -m Fix)\n"
        f"git update-ref refs/heads/{branch} $commit\n",
        encoding="utf-8",
    )
    gate = (
        "if ls openspec/changes/archive/*-add-json-export >/dev/null 2>&1; then "
        f"test -f FIX.md || {{ test -f {marker} || {{ touch {marker}; bash {fixer}; }}; exit 1; }}; "
        "fi"
    )
    config = ws.root / "sys" / "orch.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            'test_command = "true"', f"integration_branches = true\ntest_command = '{gate}'"
        ),
        encoding="utf-8",
    )
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    out = ""
    for _ in range(10):
        out += ws.orch("run", "--once")
        # the members merge in the merge queue, so the archive ticket and the change merge
        # come a pass later than the review
        approved = ws.approve_all(merge=True)
        if not approved and "FIX.md" in git(
            ws, "csaf-toolkit", "ls-tree", "-r", "--name-only", "develop"
        ):
            break
    assert marker.exists()
    assert "sent back — After merging" in out, out
    assert "sent back, archiving again" in out, out
    archive = archives(ws)[0]
    assert archive["status"] == "closed" and "needs-human" not in archive["labels"]
    tree = git(ws, "csaf-toolkit", "ls-tree", "-r", "--name-only", "develop")
    assert "-add-json-export/proposal.md" in tree and "FIX.md" in tree


@pytest.mark.parametrize("status", ["open", "closed"])
def test_unrecorded_archive_child_is_adopted_after_a_crash_before_the_state_write(
    workspace, status
):
    """A crash between creating the archive ticket and recording it must not make a second one."""
    ws = workspace()
    add_change(ws)
    config = ws.root / "sys" / "orch.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            'test_command = "true"', 'integration_branches = true\ntest_command = "true"'
        ),
        encoding="utf-8",
    )
    epic = planned_epic(ws)
    orphan = ws.bd(
        "csaf-toolkit",
        "create",
        "Archive OpenSpec change add-json-export",
        "-t",
        "task",
        "--parent",
        epic,
        "-d",
        "x",
        "-l",
        "role:spec-archive",
    )["id"]
    if status == "closed":
        ws.bd("csaf-toolkit", "close", orphan)
    assert "archive_ticket" not in plan_state_record(ws)
    for _ in range(15):
        ws.orch("run", "--once")
        ws.approve_all(merge=True)
        if status == "open" and plan_state_record(ws).get("archive_ticket"):
            break  # the hand-made ticket lacks the archive details; adoption is what counts
        if ws.issues("csaf-toolkit")[epic]["status"] == "closed":
            break
    assert [x["id"] for x in archives(ws)] == [orphan]
    state = json.loads((ws.root / "sys" / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    rec = state["specs"].get(f"csaf-toolkit:{CHANGE}", {})
    if status == "open":
        assert rec.get("archive_ticket") == orphan
    else:
        assert ws.issues("csaf-toolkit")[epic]["status"] == "closed"
        assert rec.get("archive_ticket") in (None, orphan)
