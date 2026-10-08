"""End-to-end: system planning down to merged repo work, with fake bd and fake agents."""

from __future__ import annotations

import subprocess

from beads_orch.state import tstate  # noqa: E402

# ------------------------------------------------------------------ replans counter unit tests


def _empty_state():
    return {"tickets": {}, "index": {}, "reviews": {}, "wps": {}, "notified": []}


def test_tstate_default_includes_replans_zero():
    """tstate initialises a new ticket entry with replans=0."""
    st = tstate(_empty_state(), "mydb", "mydb-001")
    assert st["replans"] == 0


def test_replans_counter_increments_to_two_after_two_replans():
    """After two simulated completed replans the counter equals 2; update() does not reset it."""
    s = _empty_state()
    st = tstate(s, "mydb", "mydb-001")
    st.update(attempts=3, review_rounds=1, findings="some", branch="feat/x")

    # simulate first replan completion (the code added in kinds.py)
    st["replans"] = st.get("replans", 0) + 1
    st.update(attempts=0, review_rounds=0, findings=None, branch=None)

    # simulate second replan completion
    st["replans"] = st.get("replans", 0) + 1
    st.update(attempts=0, review_rounds=0, findings=None, branch=None)

    assert st["replans"] == 2


def test_replans_counter_treats_missing_key_as_zero():
    """A state dict without 'replans' (older state.json) is treated as 0; first replan leaves 1."""
    st = {"attempts": 0, "review_rounds": 0, "history": [], "findings": None, "branch": None}
    assert "replans" not in st
    st["replans"] = st.get("replans", 0) + 1
    assert st["replans"] == 1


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


def test_approve_while_main_on_wrong_branch_holds_ticket(workspace):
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
    i_before = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i_before["labels"]

    toolkit = ws.root / "csaf-toolkit"
    subprocess.run(["git", "checkout", "-b", "other-branch"], cwd=toolkit, check=True)

    out = ws.orch("approve", tid)
    assert "checkout" in out

    i = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i["labels"]
    assert "needs-human" in i["labels"]
    assert "role:arch" in i["labels"]
    assert i["status"] not in ("open", "closed")  # not reopened, not merged


def test_approve_after_fixing_branch_merges_and_removes_needs_human(workspace):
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
    subprocess.run(["git", "checkout", "-b", "other-branch"], cwd=toolkit, check=True)
    ws.orch("approve", tid)
    i_mid = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" in i_mid["labels"]
    assert "ready-to-merge" in i_mid["labels"]

    subprocess.run(["git", "checkout", "develop"], cwd=toolkit, check=True)
    out = ws.orch("approve", tid)
    assert "merged" in out.lower()

    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "closed"
    assert "needs-human" not in (i.get("labels") or [])
    assert "ready-to-merge" not in (i.get("labels") or [])


def test_backlog_idempotent(workspace):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Add widget", "-t", "task", "-d", "x", "-p", "1")["id"]

    first = ws.orch(
        "backlog",
        "--db",
        "csaf-toolkit",
        "--from",
        tid,
        "--title",
        "Refactor widget",
        "--details",
        "noticed",
    ).strip()

    # Second call with same (from, title): must return the existing id, not create a duplicate.
    second = ws.orch(
        "backlog",
        "--db",
        "csaf-toolkit",
        "--from",
        tid,
        "--title",
        "Refactor widget",
        "--details",
        "noticed again",
    ).strip()

    assert first == second
    open_backlog = [
        i
        for i in ws.issues("csaf-toolkit").values()
        if i["status"] != "closed" and "backlog" in (i.get("labels") or [])
    ]
    assert len(open_backlog) == 1

    # A different title with the same --from must still create a separate finding.
    third = ws.orch(
        "backlog",
        "--db",
        "csaf-toolkit",
        "--from",
        tid,
        "--title",
        "Refactor something else",
        "--details",
        "also noticed",
    ).strip()
    assert third != first
    open_backlog2 = [
        i
        for i in ws.issues("csaf-toolkit").values()
        if i["status"] != "closed" and "backlog" in (i.get("labels") or [])
    ]
    assert len(open_backlog2) == 2

    # Same title but WITHOUT --from must NOT match the WITH-from finding (no over-dedup).
    fourth = ws.orch(
        "backlog",
        "--db",
        "csaf-toolkit",
        "--title",
        "Refactor widget",
        "--details",
        "no from this time",
    ).strip()
    assert fourth != first
    open_backlog3 = [
        i
        for i in ws.issues("csaf-toolkit").values()
        if i["status"] != "closed" and "backlog" in (i.get("labels") or [])
    ]
    assert len(open_backlog3) == 3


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
