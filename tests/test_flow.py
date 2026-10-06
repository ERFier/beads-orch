"""End-to-end: system planning down to merged repo work, with fake bd and fake agents."""

from __future__ import annotations

import subprocess


def log(ws, repo, *args):
    return subprocess.run(
        ["git", *args],
        cwd=ws.root / repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout


def test_full_flow_from_system_plan_to_merged_work(workspace):
    ws = workspace()
    ws.orch("plan", "Users can delete their account")
    ws.cycle(5)

    # the release is a human task between the provider's and the consumer's work package
    release = next(i for i, x in ws.issues("sys").items() if "human-task" in x["labels"])
    assert ws.issues("sys")[release]["status"] == "open"
    ws.bd("sys", "close", release, "--reason", "Released")
    ws.cycle(3)

    assert ws.open_ids("sys") == []
    assert ws.open_ids("csaf-pipeline") == []
    leftover = [ws.issues("csaf-toolkit")[i] for i in ws.open_ids("csaf-toolkit")]
    assert [x["labels"] for x in leftover] == [["backlog"]]  # the implementer's finding

    subjects = log(ws, "csaf-toolkit", "log", "--no-merges", "--format=%s", "develop").splitlines()
    # commits made within the same second have no stable order, so compare as a set
    assert set(subjects) >= {
        "Add account deletion command",
        "Test account deletion security cases",
        "Fix defect found by csaf-toolkit-001.3",
        "Complete tests after defect fix",
    }
    bodies = log(ws, "csaf-toolkit", "log", "--no-merges", "--format=%b", "develop")
    assert "Co-Authored-By: Qwen3.8 27B <noreply@localhost>" in bodies
    merges = log(ws, "csaf-toolkit", "log", "--merges", "--format=%s", "develop")
    assert (
        "Merge branch 'feature/csaf-toolkit-001.2-add-account-deletion-command' into develop"
        in merges
    )
    tree = log(ws, "csaf-toolkit", "ls-tree", "-r", "--name-only", "develop")
    assert "changelog.d/+csaf-toolkit-001-2.added.md" in tree
    assert ".orch-result.json" not in log(
        ws, "csaf-toolkit", "log", "--all", "--name-only", "--format="
    )
    assert log(ws, "csaf-toolkit", "branch", "--format=%(refname:short)").split() == [
        "develop",
        "main",
    ]


def test_question_escalated_to_system_level_is_answered_there(workspace):
    ws = workspace()
    ws.orch("plan", "Users can delete their account")
    ws.orch("run", "--once")
    questions = [x for x in ws.issues("csaf-toolkit").values() if "question" in x["labels"]]
    assert questions and all(q["status"] == "closed" for q in questions)
    mirrors = [x for x in ws.issues("sys").values() if x["title"].startswith("Question from")]
    assert mirrors and mirrors[0]["status"] == "closed"
    # a general answer becomes a documentation ticket in the system repo
    assert any(x["title"].startswith("Document decision") for x in ws.issues("sys").values())


def test_red_gate_escalates_simple_to_complex_to_replan(workspace):
    ws = workspace()
    ws.bd(
        "csaf-toolkit",
        "create",
        "Add broken thing",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )
    out = ws.orch("run", "--max", "4")
    assert "escalated impl-simple → impl-complex" in out
    assert "escalated impl-complex → replan" in out


def test_merge_conflict_on_approve_sends_ticket_back(workspace):
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        "TEST: true",
        "-p",
        "0",
    )["id"]
    ws.orch("run", "--max", "1")
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "README").write_text("changed on develop\n")
    subprocess.run(["git", "commit", "-qam", "Change readme on develop"], cwd=toolkit, check=True)
    out = ws.orch("approve", tid)
    assert "sent back" in out
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "open" and "ready-to-merge" not in i["labels"]


def test_backlog_links_with_discovered_from(workspace):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Add widget", "-t", "task", "-d", "x", "-p", "1")["id"]
    new = ws.orch(
        "backlog",
        "--db",
        "csaf-toolkit",
        "--from",
        tid,
        "--title",
        "Refactor widget",
        "--details",
        "noticed",
        "--type",
        "bug",
    ).strip()
    i = ws.issues("csaf-toolkit")[new]
    assert i["labels"] == ["backlog"] and i["priority"] == 4 and i["issue_type"] == "bug"
    assert i["links"] == [[tid, "discovered-from"]] and i["deps"] == []
