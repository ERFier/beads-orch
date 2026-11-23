"""REQ-43 / REQ-44: the completion wait for an epic's descendants and supersede in delta plans.

End to end with the fakes: `FAKE_BD_LOG` records every `bd` call and a `FAKE_HOOK` script plays
a planner that also closes its own plan ticket.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.e2e.test_openspec import CHANGE, TASKS, add_change, archives, git, plan_state_record
from tests.e2e.test_speckit import add_spec

pytestmark = pytest.mark.component("change")

SPEC_KEY = "csaf-toolkit:specs/001-export"
STATE = ("sys", ".orchestra", "state.json")


# ------------------------------------------------------------------ helpers


def _state(ws):
    return json.loads(ws.root.joinpath(*STATE).read_text(encoding="utf-8"))


def _save_state(ws, state):
    ws.root.joinpath(*STATE).write_text(json.dumps(state), encoding="utf-8")


def _openspec_epic(ws):
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    ws.orch("run", "--max", "1")
    return plan_state_record(ws)["epic"]


def _speckit_epic(ws):
    ws.orch("plan", "--repo", "csaf-toolkit", "--spec", "specs/001-export")
    ws.orch("run", "--max", "1")
    ws.orch("run", "--max", "1")
    return _state(ws)["specs"][SPEC_KEY]["epic"]


def _late(ws, epic):
    return ws.bd("csaf-toolkit", "create", "Late", "-t", "task", "--parent", epic, "-d", "x")["id"]


def _calls(path):
    return [json.loads(x)["argv"] for x in path.read_text(encoding="utf-8").splitlines()]


def _run_until_archive(ws):
    for _ in range(12):
        ws.orch("run", "--once")
        ws.approve_all(merge=True)
        if archives(ws):
            return
    raise AssertionError("no archive ticket was created")


# ------------------------------------------------------------------ REQ-43


def test_req43_a_late_ticket_delays_the_archive_ticket_until_it_is_closed(workspace):
    ws = workspace()
    add_change(ws)
    epic = _openspec_epic(ws)
    late = _late(ws, epic)
    ws.cycle(8)
    assert archives(ws) == []
    assert ws.issues("csaf-toolkit")[late]["status"] == "open"
    assert plan_state_record(ws)["waiting_for"] == [late]

    ws.bd("csaf-toolkit", "close", late, "--reason", "x")
    ws.cycle(6)
    assert len(archives(ws)) == 1 and archives(ws)[0]["status"] == "closed"
    assert ws.open_ids("csaf-toolkit") == []
    rec = plan_state_record(ws)
    assert rec["done"] and "waiting_for" not in rec


def test_req43_b_archive_closed_with_an_open_child_leaves_the_epic_open(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    add_change(ws)
    epic = _openspec_epic(ws)
    _run_until_archive(ws)
    late = _late(ws, epic)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    for _ in range(6):
        ws.orch("run", "--once")
        ws.approve_all(merge=True)
    assert archives(ws)[0]["status"] == "closed"
    rec = plan_state_record(ws)
    assert not rec.get("done")
    assert ws.issues("csaf-toolkit")[epic]["status"] != "closed"
    assert rec["waiting_for"] == [late]
    assert not [c for c in _calls(log) if c[:2] == ["close", epic]]

    ws.bd("csaf-toolkit", "close", late, "--reason", "x")
    ws.orch("run", "--once")
    assert plan_state_record(ws)["done"]
    assert ws.issues("csaf-toolkit")[epic]["status"] == "closed"


def test_req43_c_speckit_with_a_late_child_is_not_finished(workspace, tmp_path, monkeypatch):
    ws = workspace()
    add_spec(ws, "csaf-toolkit")
    epic = _speckit_epic(ws)
    late = _late(ws, epic)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws.cycle(8)
    rec = _state(ws)["specs"][SPEC_KEY]
    assert not rec.get("done")
    assert rec["waiting_for"] == [late]
    assert ws.issues("csaf-toolkit")[epic]["status"] != "closed"
    assert not [c for c in _calls(log) if c[:2] == ["close", epic]]

    ws.bd("csaf-toolkit", "close", late, "--reason", "x")
    ws.orch("run", "--once")
    assert _state(ws)["specs"][SPEC_KEY]["done"]
    assert ws.issues("csaf-toolkit")[epic]["status"] == "closed"


def test_req43_d_the_wait_is_logged_once_over_two_passes(workspace):
    ws = workspace()
    add_change(ws)
    epic = _openspec_epic(ws)
    late = _late(ws, epic)
    out = ""
    for _ in range(8):
        out += ws.orch("run", "--once")
        approved = ws.approve_all()
    if approved:
        out += ws.orch("run", "--once")
    assert plan_state_record(ws)["waiting_for"] == [late]  # reached the wait
    out += ws.orch("run", "--once") + ws.orch("run", "--once")  # two more passes
    waits = [x for x in out.splitlines() if "waiting for open tickets below" in x]
    assert len(waits) == 1, out
    assert epic in waits[0] and late in waits[0]


def test_req43_e_a_record_without_an_epic_keeps_todays_rule(workspace):
    ws = workspace()
    add_change(ws)
    epic = _openspec_epic(ws)
    state = _state(ws)
    del state["specs"][f"csaf-toolkit:{CHANGE}"]["epic"]  # a record from before epics
    _save_state(ws, state)
    late = _late(ws, epic)
    out = ""
    for _ in range(8):
        out += ws.orch("run", "--once")
        ws.approve_all(merge=True)
        if archives(ws) and archives(ws)[0]["status"] == "closed":
            break
    out += ws.orch("run", "--once")  # the pass that finishes the folder
    assert len(archives(ws)) == 1  # the open child below the epic does not hold it
    assert ws.issues("csaf-toolkit")[late]["status"] == "open"
    assert "waiting for open tickets below" not in out
    rec = plan_state_record(ws)
    assert "waiting_for" not in rec and rec["done"]


# ------------------------------------------------------------------ REQ-44


def _revise(ws):
    """Plan the change, then change the text of task 1.2 and plan the delta; returns its ticket."""
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    ws.orch("run", "--max", "1")  # plan only; the three tickets stay open
    revised = TASKS.replace(
        "Register the --format option", "Register the --format and --pretty options"
    )
    (ws.root / "csaf-toolkit" / CHANGE / "tasks.md").write_text(revised)
    git(ws, "csaf-toolkit", "commit", "-qam", "Revise the JSON export change")


def _ticket_of_task(ws, task):
    return next(
        i
        for i, rec in plan_state_record(ws)["tickets"].items()
        if task in rec and ws.issues("csaf-toolkit")[i]["title"].startswith("Implement spec task")
    )


def test_req44_a_changed_task_supersedes_the_old_ticket_and_it_stays_closed(workspace):
    ws = workspace()
    add_change(ws)
    _revise(ws)
    old = _ticket_of_task(ws, "1.2")
    plan = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    ws.orch("run", "--max", "1")
    issues = ws.issues("csaf-toolkit")
    assert issues[plan]["status"] == "closed"
    new = next(i for i, x in issues.items() if x["title"] == "Implement revised spec task 1.2")
    assert issues[old]["status"] == "closed"
    assert [new, "supersedes"] in issues[old]["links"]
    ws.orch("run", "--once")  # later passes do not undo it either
    assert ws.issues("csaf-toolkit")[old]["status"] == "closed"
    assert ws.issues("csaf-toolkit")[new]["status"] != "closed"


def test_req44_b_the_run_own_plan_ticket_is_still_restored(workspace, tmp_path, monkeypatch):
    ws = workspace()
    add_change(ws)
    _revise(ws)
    old = _ticket_of_task(ws, "1.2")
    hook = tmp_path / "hook-close-own.py"
    hook.write_text(
        "import subprocess\n"
        "if 'Changes since the last plan' in p:\n"
        "    subprocess.run(['bd', 'close', tid], check=True)\n"
    )
    plan = ws.orch(
        "plan", f"FAKE_HOOK: {hook}", "--repo", "csaf-toolkit", "--change", "add-json-export"
    ).strip()
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    out = ws.orch("run", "--max", "1")
    assert f"{plan}: Agent changed status from 'in_progress' to 'closed'" in out, out
    assert "orch restored them" in out
    calls = _calls(log)
    names = [c[:2] for c in calls]
    assert ["close", plan] in names and ["reopen", plan] in names
    assert names.index(["reopen", plan]) > names.index(["close", plan])
    issues = ws.issues("csaf-toolkit")
    assert issues[old]["status"] == "closed"  # the supersede of the listed ticket stays
    assert not [c for c in calls if c[:2] == ["reopen", old]]
    assert issues[plan]["status"] == "closed"  # restored, then finished normally by orch


def test_req44_c_the_rendered_delta_prompt_names_supersede_and_only_the_records_ids(workspace):
    ws = workspace()
    add_change(ws)
    _revise(ws)
    # a ticket of the same repo that is not in the folder's record
    stranger = ws.bd(
        "csaf-toolkit", "create", "Stranger", "-t", "task", "-l", "role:impl-simple", "-d", "x"
    )["id"]
    mine = set(_state(ws)["specs"][f"csaf-toolkit:{CHANGE}"]["tickets"])
    assert mine and stranger not in mine
    plan = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    prompts = ws.root / "prompts-seen.txt"
    hook = ws.root / "hook-dump.py"
    hook.write_text(
        f"open({str(prompts)!r}, 'w', encoding='utf-8').write(p)\n"
        "EXIT = 1\n"  # the dump is all this run is for
    )
    ws.bd("csaf-toolkit", "update", plan, "--status", "open")
    db = ws.root / "csaf-toolkit" / ".beads" / "db.json"
    data = json.loads(db.read_text(encoding="utf-8"))
    data["i"][plan]["description"] += f"\nFAKE_HOOK: {hook}"
    db.write_text(json.dumps(data), encoding="utf-8")
    ws.orch("run", "--max", "1")
    text = prompts.read_text(encoding="utf-8")
    assert "bd supersede" in text
    section = text.split("Existing tickets for this folder", 1)[1].split("What changed", 1)[0]
    listed = set(re.findall(r"^- (\S+) \[", section, re.MULTILINE))
    assert listed and listed <= mine
    assert stranger not in text
