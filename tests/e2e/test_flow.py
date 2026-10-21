"""End-to-end: system planning down to merged repo work, with fake bd and fake agents."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beads_orch import specs as specs_mod  # noqa: E402
from beads_orch.state import tstate  # noqa: E402
from tests.conftest import PROC_DEADLINE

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


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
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


def test_replan_limit_sends_needs_human(workspace):
    """At max_replans=0, the first replan escalation is blocked; role/attempts/review_rounds unchanged."""
    ws = workspace()
    config_path = ws.root / "sys" / "orch.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            "[general]\n", "[general]\nmax_replans = 0\n"
        ),
        encoding="utf-8",
    )
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Fail ticket",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )["id"]
    # 2 impl-simple fails → escalate to impl-complex (kind=work, no replan check)
    # 2 impl-complex fails → escalate to replan: blocked (replans=0 >= max_replans=0) → needs-human
    out = ws.orch("run", "--max", "4")
    i = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" in i["labels"]
    assert "role:impl-complex" in i["labels"]  # role unchanged by the intercepted escalate
    assert "role:replan" not in i["labels"]
    assert "needs human — replan limit reached" in out
    assert "escalated impl-simple → impl-complex" in out


def test_orch_toml_without_max_replans_allows_first_replan(workspace):
    """orch.toml without max_replans defaults to 1, so the first escalation to replan is not blocked."""
    ws = workspace()
    # CONFIG in conftest does not set max_replans — verify escalation to replan is allowed
    ws.bd(
        "csaf-toolkit",
        "create",
        "Fail ticket",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )
    # 4 dispatches: 2 impl-simple + 2 impl-complex → escalate to replan (replans=0 < 1)
    out = ws.orch("run", "--max", "4")
    assert "escalated impl-complex → replan" in out
    assert "needs human — replan limit reached" not in out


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


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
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
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["sendbacks"] == 1
    assert "conflicts in: README." in st["findings"]


def _dirty_other_branch(toolkit):
    """Put the main checkout on another branch with tracked, staged and untracked changes."""
    subprocess.run(["git", "checkout", "-b", "other-branch"], cwd=toolkit, check=True)
    (toolkit / "README").write_text("modified but not committed\n")
    (toolkit / "staged.txt").write_text("staged\n")
    subprocess.run(["git", "add", "staged.txt"], cwd=toolkit, check=True)
    (toolkit / "untracked.txt").write_text("untracked\n")


def _checkout_snapshot(toolkit):
    def run(*a):
        return subprocess.run(["git", *a], cwd=toolkit, check=True, capture_output=True, text=True)

    return (
        run("rev-parse", "HEAD").stdout,
        run("diff", "--cached").stdout,
        run("diff").stdout,
        run("status", "--porcelain").stdout,
        sorted(p.name for p in toolkit.iterdir() if p.name != ".git"),
        (toolkit / "README").read_text(),
        (toolkit / "untracked.txt").read_text(),
    )


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_approve_while_main_on_wrong_branch_still_merges(workspace):
    """REQ-10 (amended): a main checkout on another branch is not an environment reason."""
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
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]

    toolkit = ws.root / "csaf-toolkit"
    _dirty_other_branch(toolkit)
    before = _checkout_snapshot(toolkit)

    out = ws.orch("approve", tid)
    assert "merged" in out.lower()

    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "closed"
    assert "needs-human" not in (i.get("labels") or [])
    assert "ready-to-merge" not in (i.get("labels") or [])
    assert _checkout_snapshot(toolkit) == before


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_approve_while_main_dirty_holds_ticket(workspace):
    """REQ-10 edge case: uncommitted tracked changes on main → checkout fault → held, not sent back."""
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
    # Modify a tracked file without committing → dirty main checkout
    (toolkit / "README").write_text("modified but not committed\n")

    out = ws.orch("approve", tid)
    assert "checkout" in out

    i_mid = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i_mid["labels"]
    assert "needs-human" in i_mid["labels"]
    assert "role:arch" in i_mid["labels"]
    assert i_mid["status"] not in ("open", "closed")  # not sent back, not merged

    # Discard the dirty change → clean main checkout → approve should succeed
    subprocess.run(["git", "checkout", "--", "README"], cwd=toolkit, check=True)
    out = ws.orch("approve", tid)
    assert "merged" in out.lower()

    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "closed"
    assert "needs-human" not in (i.get("labels") or [])
    assert "ready-to-merge" not in (i.get("labels") or [])


def test_loop_merges_with_main_on_other_branch_when_auto_merge_enabled(workspace):
    """REQ-10: the loop merges (require_approval=false) while main is on another branch."""
    ws = workspace()
    config_path = ws.root / "sys" / "orch.toml"
    # Switch csaf-toolkit to auto-merge so the loop calls do_merge directly
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            'require_approval = false\ntest_command = "true"',
        ),
        encoding="utf-8",
    )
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

    toolkit = ws.root / "csaf-toolkit"
    # Main on another branch must not matter to the merge
    subprocess.run(["git", "checkout", "-b", "other-branch"], cwd=toolkit, check=True)

    ws.orch("run", "--max", "1")

    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "closed"
    assert "needs-human" not in (i.get("labels") or [])


def _ready_ticket_with_open_child(ws):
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
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    child = ws.bd("csaf-toolkit", "create", "Child", "-t", "task", "--parent", tid, "-d", "x")["id"]
    return tid, child


def _head(path):
    return subprocess.run(
        ["git", "rev-parse", "develop"], cwd=path, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_approve_with_open_child_holds_then_merges_after_close(workspace):
    ws = workspace()
    tid, child = _ready_ticket_with_open_child(ws)
    toolkit = ws.root / "csaf-toolkit"
    head = _head(toolkit)
    attempts = (_state_ticket(ws, "csaf-toolkit", tid) or {}).get("attempts")

    out = ws.orch("approve", tid)
    assert child in out
    assert "children" in out
    assert _head(toolkit) == head
    i = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i["labels"]
    assert "needs-human" in i["labels"]
    assert i["status"] not in ("open", "closed")
    assert (_state_ticket(ws, "csaf-toolkit", tid) or {}).get("attempts") == attempts

    ws.bd("csaf-toolkit", "close", child)
    ws.bd("csaf-toolkit", "label", "remove", tid, "needs-human")
    out = ws.orch("approve", tid)
    assert "merged" in out.lower()
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


def test_loop_merge_with_open_child_holds_when_auto_merge_enabled(workspace):
    ws = workspace()
    tid, child = _ready_ticket_with_open_child(ws)
    config_path = ws.root / "sys" / "orch.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            'require_approval = false\ntest_command = "true"',
        ),
        encoding="utf-8",
    )
    toolkit = ws.root / "csaf-toolkit"
    head = _head(toolkit)

    out = ws.orch("run", "--once")
    assert child in out
    assert _head(toolkit) == head
    i = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i["labels"]
    assert "needs-human" in i["labels"]
    assert "role:arch" in i["labels"]
    assert i["status"] not in ("open", "closed")  # not sent back, not merged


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


# Custom tools/roles for env/tool failure tests (programs that exist but behave badly)
_TOOL_ERROR_ROLES = """
[tools.bad-invocation]
cmd = ["python", "-c", "import sys; sys.stderr.write('error: unexpected argument'); sys.exit(2)"]

[roles.bad-invocation-role]
level = "repo"
kind = "work"
tool = "bad-invocation"
prompt = "worker.md"
run_tests = false
review_role = ""

[tools.bad-exit-tool]
cmd = ["python", "-c", "import sys; sys.stderr.write('fatal internal error'); sys.exit(2)"]

[roles.bad-exit-role]
level = "repo"
kind = "work"
tool = "bad-exit-tool"
prompt = "worker.md"
run_tests = false
review_role = ""
"""

# A role whose tool binary is absent (program does not exist on PATH).
# Preflight (ADR-0006 REQ-5) rejects a workspace with this role configured.
_GHOST_ROLES = """
[tools.ghost-tool]
cmd = ["_orch_nonexistent_program_xyz_"]

[roles.ghost-tool-role]
level = "repo"
kind = "work"
tool = "ghost-tool"
prompt = "worker.md"
run_tests = false
review_role = ""
"""


def _state_ticket(ws, db, tid):
    """Return the dispatcher state dict for a ticket, or None if the state file is absent."""
    f = ws.sys / ".orchestra" / "state.json"
    if not f.exists():
        return None
    return json.loads(f.read_text()).get("tickets", {}).get(f"{db}:{tid}")


def test_env_gate_failure_goes_to_needs_human(workspace):
    """A gate command that exits 127 (command not found) → needs-human, attempts unchanged."""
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
        "TEST: _orch_nonexistent_gate_command_xyz_",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "1")
    i = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" in i["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st is not None and st["attempts"] == 0


def test_missing_venv_activation_reports_shells_message(workspace):
    """environment-failures spec, 'Venv activation missing': labeled needs-human WITH the shell's message.

    The gate sources a file that does not exist; attempts stay 0, and the shell's own message
    ("No such file or directory") must reach the log and the ticket's history, not only the
    header line of the gate failure.
    """
    ws = workspace()
    missing = ws.root / "no-such-venv" / "bin" / "activate"
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"TEST: . {missing} && true",
        "-p",
        "1",
    )["id"]
    out = ws.orch("run", "--once")
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st is not None and st["attempts"] == 0
    assert "No such file or directory" in out, out
    assert any("No such file or directory" in h for h in st["history"]), st["history"]


def test_tool_usage_error_goes_to_needs_human(workspace):
    """A tool that exits with a usage-error stderr → needs-human, no escalation, attempts=0."""
    ws = workspace(extra_roles=_TOOL_ERROR_ROLES)
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Some task",
        "-t",
        "task",
        "-l",
        "role:bad-invocation-role",
        "-d",
        "x",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "1")
    i = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" in i["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st is not None and st["attempts"] == 0
    # role must be unchanged (no escalation)
    assert "role:bad-invocation-role" in i["labels"]


def test_missing_tool_program_does_not_crash_loop(workspace):
    """A role whose tool binary is absent → preflight exits 2; no ticket is dispatched."""
    ws = workspace(extra_roles=_GHOST_ROLES)
    ghost = ws.bd(
        "csaf-toolkit",
        "create",
        "Ghost task",
        "-t",
        "task",
        "-l",
        "role:ghost-tool-role",
        "-d",
        "x",
        "-p",
        "0",
    )["id"]
    normal = ws.bd(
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
        "1",
    )["id"]
    # preflight rejects the workspace; orch exits 2 before touching any ticket
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--max", "2"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 2
    combined = r.stdout + r.stderr
    assert "_orch_nonexistent_program_xyz_" in combined
    assert "ghost-tool-role" in combined
    # neither ticket was dispatched
    assert ws.issues("csaf-toolkit")[ghost]["status"] == "open"
    assert ws.issues("csaf-toolkit")[normal]["status"] == "open"


def test_bash_env_error_on_second_gate_line_counts_as_code(workspace):
    """REQ-6 case (a): bash env pattern on the SECOND gate-output line is NOT treated as env.

    The classifier inspects only the first non-empty output line; the attempt is counted.
    A wrong implementation that scanned all output would misclassify this as env (attempts=0).
    """
    ws = workspace()
    # gate: first output line is a test-failure message; second line matches the bash env pattern.
    gate = (
        "echo 'FAILED test_foo'"
        " && echo 'bash: line 1: /x/activate: No such file or directory'"
        " && false"
    )
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Some task",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"TEST: {gate}",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "1")
    i = ws.issues("csaf-toolkit")[tid]
    # env path sets attempts=0 and adds needs-human — neither must happen here
    assert "needs-human" not in i["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st is not None and st["attempts"] == 1


def test_empty_gate_output_counts_as_code(workspace):
    """REQ-6 case (d): gate that fails with empty/ambiguous output is classified as code.

    The attempt is counted; the ticket is NOT sent to needs-human.
    """
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Some task",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "1")
    i = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" not in i["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st is not None and st["attempts"] == 1


def test_tool_needs_human_names_the_tool(workspace):
    """REQ-6 case (c): the needs-human message names the tool so an operator knows what to fix.

    A wrong implementation that omitted the tool name would log a generic message only.
    """
    ws = workspace(extra_roles=_TOOL_ERROR_ROLES)
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Some task",
        "-t",
        "task",
        "-l",
        "role:bad-invocation-role",
        "-d",
        "x",
        "-p",
        "1",
    )["id"]
    out = ws.orch("run", "--max", "1")
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]
    # the tool name must appear in the log so the operator knows which tool to fix
    assert "bad-invocation" in out


def test_agent_classified_failure_counts_attempt(workspace):
    """REQ-6 case (c): a tool exit with non-usage-error stderr is classified as 'agent', not 'tool'.

    The same applies when the tool exits slowly (>=60 s with usage-error text); this test
    exercises the agent-counted path without waiting for real wall-clock time by using stderr
    that does not match any usage-error pattern.
    """
    ws = workspace(extra_roles=_TOOL_ERROR_ROLES)
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Some task",
        "-t",
        "task",
        "-l",
        "role:bad-exit-role",
        "-d",
        "x",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "1")
    i = ws.issues("csaf-toolkit")[tid]
    # agent-classified failures are NOT routed to needs-human; they count as attempts
    assert "needs-human" not in i["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st is not None and st["attempts"] == 1


# ------------------------------------------------------------------ escalation scenarios (beads-orch-782.8)


def test_red_gate_escalates_simple_to_complex(workspace):
    """Scenario: Red gate escalates simple to complex.

    impl-simple exhausts max_attempts (always-red gate) → relabeled impl-complex,
    attempt count reset to zero.
    """
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Fail simple ticket",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )["id"]
    # 2 dispatches exhaust max_attempts=2 for impl-simple → escalation
    out = ws.orch("run", "--max", "2")
    i = ws.issues("csaf-toolkit")[tid]
    assert "role:impl-complex" in i["labels"]
    assert "role:impl-simple" not in i["labels"]
    assert "escalated impl-simple → impl-complex" in out
    state = json.loads((ws.root / "sys" / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    ts = state["tickets"][f"csaf-toolkit:{tid}"]
    assert ts["attempts"] == 0, "attempt count must restart at zero after escalation"


def test_last_role_in_chain_sends_needs_human_keeping_role(workspace):
    """Scenario: Last role in the chain.

    A role without escalate_to exhausts max_attempts → needs-human label added, role unchanged.
    """
    ws = workspace(
        extra_roles='\n[roles.dead-end-impl]\nlevel = "repo"\nkind = "work"\n'
        'tool = "fake"\nprompt = "worker.md"\nreview_role = ""\n'
    )
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Fail dead-end ticket",
        "-t",
        "task",
        "-l",
        "role:dead-end-impl",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )["id"]
    out = ws.orch("run", "--max", "2")
    i = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" in i["labels"]
    assert "role:dead-end-impl" in i["labels"], "role must be kept when there is no escalate_to"
    assert "needs human — too many failed attempts" in out


def test_default_replan_limit_needs_human_after_one_replan(workspace):
    """Scenario: Replans limited (default limits).

    Always-red gate: escalated impl-simple → impl-complex → replan (once, allowed) →
    impl-complex again → blocked (replan limit 1 reached) → needs-human.
    No further agent run starts after needs-human.
    """
    ws = workspace()  # no max_replans in config → default 1
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Fail ticket",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )["id"]
    # 2 impl-simple + 2 impl-complex + 1 replan + 2 impl-complex = 7 dispatches
    out = ws.orch("run", "--max", "7")
    i = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" in i["labels"]
    assert "needs human — replan limit reached" in out
    # exactly one replan was allowed before the limit blocked the second
    assert out.count("escalated impl-complex → replan") == 1
    # no further dispatch should touch this ticket (needs-human is in HOLD_LABELS)
    extra = ws.orch("run", "--once")
    assert "needs human — replan limit reached" not in extra


def test_higher_replan_limit_allows_two_replans(workspace):
    """Scenario: Higher limit.

    max_replans = 2 → ticket is replanned twice before going to needs-human.
    """
    ws = workspace()
    config_path = ws.root / "sys" / "orch.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            "[general]\n", "[general]\nmax_replans = 2\n"
        ),
        encoding="utf-8",
    )
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Fail ticket",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )["id"]
    # 2 simple + 2 complex + replan + 2 complex + replan + 2 complex = 10 dispatches
    out = ws.orch("run", "--max", "10")
    i = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" in i["labels"]
    assert "needs human — replan limit reached" in out
    assert out.count("escalated impl-complex → replan") == 2, "exactly two replans before the limit"


def _start_orch_bg(ws, *args):
    """Start orch in a background process in its own process group. Returns Popen."""
    kwargs = {
        "cwd": ws.sys,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    # faulthandler dumps every thread's stack on SIGABRT (see _wait_aborted)
    kwargs["env"] = {**os.environ, "PYTHONFAULTHANDLER": "1"}
    return subprocess.Popen([sys.executable, "-m", "beads_orch", *args], **kwargs)


def _send_interrupt(p):
    """Send one interrupt to p: CTRL_BREAK_EVENT on Windows, SIGINT on POSIX."""
    if sys.platform == "win32":
        p.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        p.send_signal(signal.SIGINT)


class _OutputWatcher:
    """Collect a background orch's stdout while it runs, so a test can wait for a log line."""

    def __init__(self, p):
        self.lines = []
        self.err_lines = []
        self._t = threading.Thread(target=self._read, args=(p.stdout, self.lines), daemon=True)
        self._te = threading.Thread(target=self._read, args=(p.stderr, self.err_lines), daemon=True)
        self._t.start()
        self._te.start()

    @staticmethod
    def _read(stream, sink):
        for line in stream:
            sink.append(line)

    def wait_for(self, text, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(text in line for line in list(self.lines)):
                return
            time.sleep(0.1)
        raise TimeoutError(
            f"{text!r} not logged within {timeout}s:\n{''.join(self.lines)}\n"
            f"orch's stderr:\n{''.join(self.err_lines)}"
        )

    def text(self):
        self._t.join(timeout=5)
        return "".join(self.lines)

    def err_text(self):
        self._te.join(timeout=5)
        return "".join(self.err_lines)


def _interrupt_twice(p, out):
    """Send two interrupts; the second only after orch's first handler logged 'stopping'."""
    _send_interrupt(p)  # first: stop_requested = True
    out.wait_for("] stopping")
    _send_interrupt(p)  # second: KeyboardInterrupt → exit 130


# Worst case of the abort path after the second interrupt, all under load: _kill_tree 5 s, two
# pipe-reader joins of 5 s each, end_leftovers, restore_ticket's bd calls, save_state. The budget
# is a multiple of the 15 s the timeouts alone add up to.
ABORT_BUDGET_S = 60


def _wait_agent_started(out, timeout=60):
    """Wait until orch logged that it starts the agent (the marker alone comes earlier)."""
    out.wait_for("): starting ", timeout)


def _wait_aborted(p, out, timeout=ABORT_BUDGET_S):
    """Wait for orch to exit after the second interrupt; on timeout fail with output and stacks.

    SIGABRT makes faulthandler (PYTHONFAULTHANDLER, set by _start_orch_bg) print where orch is.
    """
    t0 = time.monotonic()
    try:
        p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.send_signal(signal.SIGABRT)
        try:
            p.wait(timeout=PROC_DEADLINE)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        raise AssertionError(
            f"orch still running {timeout}s after the second interrupt:\n"
            f"{out.text()}\n{out.err_text()}"
        ) from None
    return time.monotonic() - t0


def _orch_state_path(ws):
    return ws.sys / ".orchestra" / "state.json"


def _wait_state_exists(ws, timeout=30):
    """Poll until state.json exists (orch has completed its first loop iteration)."""
    deadline = time.monotonic() + timeout
    path = _orch_state_path(ws)
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(0.1)
    raise TimeoutError(f"state.json not created within {timeout}s")


def _wait_idle(ws, p, timeout=60):
    """Wait until orch is ready for an interrupt while idle.

    orch installs its signal handlers first and saves state.json in its first loop iteration, so
    the file means a SIGINT is handled, not fatal. Fails at once with orch's output if orch exits
    first, and kills it on timeout.
    """
    deadline = time.monotonic() + timeout
    path = _orch_state_path(ws)
    while time.monotonic() < deadline:
        if p.poll() is not None:
            out, err = p.communicate()
            raise AssertionError(f"orch exited {p.returncode} before it was ready:\n{out}\n{err}")
        if path.exists():
            return
        time.sleep(0.1)
    p.kill()
    out, err = p.communicate()
    raise TimeoutError(f"orch not ready within {timeout}s:\n{out}\n{err}")


def _wait_state_mtime_after(ws, after_mtime, timeout=30):
    """Poll until state.json mtime > after_mtime (a new loop iteration has completed)."""
    deadline = time.monotonic() + timeout
    path = _orch_state_path(ws)
    while time.monotonic() < deadline:
        try:
            if path.stat().st_mtime > after_mtime:
                return
        except OSError:
            pass
        time.sleep(0.1)
    raise TimeoutError(f"state.json not updated within {timeout}s")


def _wait_running_marker(ws, p, timeout=60):
    """Poll until state.json has a 'running' entry (orch has dispatched a ticket to the agent).

    Fails at once with orch's output if orch exits first, and kills it on timeout.
    """
    deadline = time.monotonic() + timeout
    path = _orch_state_path(ws)
    while time.monotonic() < deadline:
        if p.poll() is not None:
            out, err = p.communicate()
            raise AssertionError(f"orch exited {p.returncode} before dispatching:\n{out}\n{err}")
        if path.exists():
            try:
                s = json.loads(path.read_text(encoding="utf-8"))
                if s.get("running"):
                    return
            except (json.JSONDecodeError, OSError):
                pass
        time.sleep(0.1)
    p.kill()
    out, err = p.communicate()
    raise TimeoutError(f"running marker not found in state.json within {timeout}s:\n{out}\n{err}")


def _wait_ticket_closed(ws, db, tid, timeout=60):
    """Poll until the ticket status is 'closed' in db.json."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ws.issues(db).get(tid, {}).get("status") == "closed":
            return
        time.sleep(0.25)
    raise TimeoutError(f"{db}:{tid} not closed within {timeout}s")


def test_sigint_one_finishes_ticket_exits_0(workspace):
    """First interrupt: the sleeping ticket finishes, orch exits 0, the next ticket is not started."""
    ws = workspace()
    sleeping = ws.bd(
        "csaf-toolkit",
        "create",
        "Sleep task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true\nFAKE_SLEEP: 5",
        "-p",
        "0",
    )["id"]
    next_tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Next task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true",
        "-p",
        "1",
    )["id"]

    p = _start_orch_bg(ws, "run")
    _wait_running_marker(ws, p)  # orch has dispatched the ticket and the fake agent is running
    _send_interrupt(p)

    stdout, stderr = p.communicate(timeout=PROC_DEADLINE)
    assert p.returncode == 0, f"orch exited {p.returncode}:\n{stdout}\n{stderr}"
    # sleeping ticket was processed (awaiting-review label means the agent succeeded)
    assert "awaiting-review" in ws.issues("csaf-toolkit")[sleeping].get("labels", [])
    # next ticket was never dispatched
    assert ws.issues("csaf-toolkit")[next_tid]["status"] == "open"


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "On Windows, Python signals are not delivered during communicate() — "
        "thread.join() blocks in SleepConditionVariableCS and multiple "
        "CTRL_BREAK_EVENTs are coalesced; the abort path requires POSIX signal semantics."
    ),
)
def test_sigint_two_aborts_ticket_exits_130(workspace):
    """Second interrupt: agent killed, ticket stays open with attempts==0, orch exits 130."""
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Sleep task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true\nFAKE_SLEEP: 10",
        "-p",
        "0",
    )["id"]

    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    _wait_running_marker(ws, p)
    _wait_agent_started(out)  # the marker comes before claim, worktree and agent start
    _interrupt_twice(p, out)

    _wait_aborted(p, out)
    stdout, stderr = out.text(), out.err_text()
    assert p.returncode == 130, f"orch exited {p.returncode}:\n{stdout}\n{stderr}"
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "open"
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st is not None and st["attempts"] == 0


def test_config_reload_merges_pending_ready_to_merge(workspace):
    """Flipping require_approval to false while orch polls merges a ready-to-merge ticket.

    The log must show 'config reloaded' and the ticket must be closed within the next pass.
    """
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
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]

    # Record state.json mtime before starting background orch; state.json may already exist
    # from the --max 1 run above, so we can't just poll for existence — we need a new write.
    state_path = _orch_state_path(ws)
    pre_start_mtime = state_path.stat().st_mtime if state_path.exists() else 0.0

    p = _start_orch_bg(ws, "run")
    # Wait until background orch has completed its first idle pass (state.json updated).
    # This guarantees background orch has already loaded its initial config, so the upcoming
    # config write will be detected as a change by reload_if_changed() in the next pass.
    _wait_state_mtime_after(ws, pre_start_mtime)

    config_path = ws.root / "sys" / "orch.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            'path = "csaf-toolkit"\nbase_branch = "develop"\nrequire_approval = true\n',
            'path = "csaf-toolkit"\nbase_branch = "develop"\nrequire_approval = false\n',
        ),
        encoding="utf-8",
    )

    _wait_ticket_closed(ws, "csaf-toolkit", tid)  # orch reloaded config and merged
    _send_interrupt(p)
    stdout, stderr = p.communicate(timeout=PROC_DEADLINE)
    assert p.returncode == 0, f"orch exited {p.returncode}:\n{stdout}\n{stderr}"
    combined = stdout + stderr
    assert "config reloaded" in combined
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


def test_invalid_toml_logs_error_and_loop_continues(workspace):
    """Writing invalid TOML logs an error and the loop keeps running with the previous config."""
    ws = workspace()

    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    _wait_state_exists(ws)  # orch has loaded its config and completed a loop pass

    config_path = ws.root / "sys" / "orch.toml"
    config_path.write_text("this is [invalid toml", encoding="utf-8")

    # Wait for the log line itself, not for a state write: a state write can come from a
    # pass that read the config before it was broken.
    out.wait_for("config reload failed")

    # The loop must keep working with the previous config: a new ticket still reaches
    # ready-to-merge, which needs the repo/role mapping and require_approval=true that the
    # unparseable file no longer provides.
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
    deadline = time.monotonic() + 60
    while "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]:
        if time.monotonic() > deadline:
            raise TimeoutError(f"ticket {tid} never became ready-to-merge:\n{out.text()}")
        time.sleep(0.1)

    assert p.poll() is None, "orch exited after the broken config edit"
    _send_interrupt(p)
    _wait_aborted(p, out)
    text = out.text() + out.err_text()
    assert p.returncode == 0, f"orch exited {p.returncode}:\n{text}"
    assert "config reload failed" in text


def test_review_rounds_after_replan_sends_needs_human(workspace):
    """Scenario: Review rounds after a replan.

    A ticket already replanned once keeps getting changes_requested beyond max_review_rounds
    (default 2) → needs-human instead of being replanned again.
    """
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Review-rounds ticket",
        "-t",
        "task",
        "-l",
        "role:impl-complex",
        "-d",
        "TEST: true\nREVIEW: changes_requested",
        "-p",
        "1",
    )["id"]
    # Pre-seed state as if one replan already happened (replans=1)
    state_dir = ws.root / "sys" / ".orchestra"
    state_dir.mkdir(exist_ok=True)
    (state_dir / "state.json").write_text(
        json.dumps(
            {
                "tickets": {
                    f"csaf-toolkit:{tid}": {
                        "attempts": 0,
                        "review_rounds": 0,
                        "replans": 1,
                        "history": [],
                        "findings": None,
                        "branch": None,
                    }
                },
                "index": {tid: "csaf-toolkit"},
                "reviews": {},
                "wps": {},
                "notified": [],
            }
        ),
        encoding="utf-8",
    )
    # 3 impl-complex + 3 reviews; 3rd review triggers escalation blocked by replan limit
    out = ws.orch("run", "--max", "6")
    i = ws.issues("csaf-toolkit")[tid]
    assert "needs-human" in i["labels"]
    assert "needs human — replan limit reached" in out


# ------------------------------------------------------------------ running marker / recovery (beads-orch-782.22)


def test_interrupted_run_recovered_and_orphan_listed(workspace):
    """REQ-9: A dead-run marker recovers the interrupted ticket; other in_progress role
    tickets are listed as possibly orphaned without being changed.

    T1 (role:arch, in_progress, blocked dep, dead PID in running marker) → recovered to open,
    attempts unchanged.  T2 (role:impl-simple, in_progress, no hold) → listed, not changed.
    """
    ws = workspace()

    # T1: the "interrupted" ticket. Give it a blocking dep so it won't be dispatched again
    # after recovery (the loop would find it in ready() otherwise and process it).
    blocker = ws.bd("csaf-toolkit", "create", "Blocker", "-t", "task", "-d", "x", "-p", "2")["id"]
    t1 = ws.bd(
        "csaf-toolkit",
        "create",
        "Interrupted task",
        "-t",
        "task",
        "-l",
        "role:arch",
        "-d",
        "TEST: true",
        "-p",
        "1",
    )["id"]
    ws.bd("csaf-toolkit", "dep", "add", t1, blocker)
    ws.bd("csaf-toolkit", "update", t1, "--status", "in_progress")

    # T2: another in_progress role ticket — must be listed as orphaned, not changed.
    t2 = ws.bd(
        "csaf-toolkit",
        "create",
        "Orphaned task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "x",
        "-p",
        "2",
    )["id"]
    ws.bd("csaf-toolkit", "update", t2, "--status", "in_progress")

    # Obtain a dead PID.
    dead_proc = subprocess.Popen([sys.executable, "-c", ""])
    dead_proc.wait(timeout=PROC_DEADLINE)
    dead_pid = dead_proc.pid

    # Pre-seed state.json: running marker (T1, dead PID) + ticket record with attempts=3.
    state_dir = ws.root / "sys" / ".orchestra"
    state_dir.mkdir(exist_ok=True)
    (state_dir / "state.json").write_text(
        json.dumps(
            {
                "running": {
                    "db": "csaf-toolkit",
                    "tid": t1,
                    "pid": dead_pid,
                    "started": "2026-01-01T00:00:00",
                },
                "tickets": {
                    f"csaf-toolkit:{t1}": {
                        "attempts": 3,
                        "review_rounds": 0,
                        "replans": 0,
                        "history": [],
                        "findings": None,
                        "branch": None,
                    }
                },
                "index": {t1: "csaf-toolkit"},
                "reviews": {},
                "wps": {},
                "notified": [],
            }
        ),
        encoding="utf-8",
    )

    out = ws.orch("run", "--once")

    # T1 must be recovered to "open" with attempts unchanged.
    assert ws.issues("csaf-toolkit")[t1]["status"] == "open"
    st = _state_ticket(ws, "csaf-toolkit", t1)
    assert st is not None and st["attempts"] == 3, "recovery must not reset attempts"
    assert "recovered interrupted run" in out
    assert t1 in out

    # T2 must be listed as possibly orphaned but not changed.
    assert ws.issues("csaf-toolkit")[t2]["status"] == "in_progress"
    assert "possibly orphaned" in out
    assert t2 in out


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "On Windows, CTRL_BREAK_EVENT propagates to the whole process group; bd.EXE "
        "spawned by orch after the event can receive it and exit STATUS_CONTROL_C_EXIT, "
        "making orch crash instead of exiting 0.  The idle-poll interrupt is tested on POSIX "
        "where send_signal(SIGINT) is delivered only to orch's PID."
    ),
)
def test_sigint_during_idle_exits_0(workspace):
    """SIGINT while orch is idle-polling (no ready ticket) → orch exits 0.

    REQ-9 edge case: the first interrupt wakes the poll-wait and breaks the loop cleanly
    even when no ticket is in progress.
    """
    ws = workspace()
    # No ready tickets — orch enters the poll-wait immediately.
    p = _start_orch_bg(ws, "run")
    _wait_idle(ws, p)  # handlers installed, first loop iteration done
    _send_interrupt(p)
    stdout, stderr = p.communicate(timeout=PROC_DEADLINE)
    assert p.returncode == 0, f"orch exited {p.returncode}:\n{stdout}\n{stderr}"


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "On Windows, Python signals are not delivered during communicate() — "
        "thread.join() blocks in SleepConditionVariableCS and multiple "
        "CTRL_BREAK_EVENTs are coalesced; the abort path requires POSIX signal semantics."
    ),
)
def test_sigint_two_clears_running_marker(workspace):
    """After exit-130 abort the 'running' key is absent from state.json.

    REQ-9 edge case: the finally block must clear the running marker so a subsequent
    orch start does not log a spurious 'recovered interrupted run' for the already-open ticket.
    """
    ws = workspace()
    ws.bd(
        "csaf-toolkit",
        "create",
        "Sleep task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true\nFAKE_SLEEP: 10",
        "-p",
        "0",
    )

    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    _wait_running_marker(ws, p)
    _wait_agent_started(out)  # the marker comes before claim, worktree and agent start
    _interrupt_twice(p, out)

    _wait_aborted(p, out)
    stdout, stderr = out.text(), out.err_text()
    assert p.returncode == 130, f"orch exited {p.returncode}:\n{stdout}\n{stderr}"

    state_file = ws.sys / ".orchestra" / "state.json"
    assert state_file.exists(), "state.json must exist after abort"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert "running" not in state, (
        "'running' marker must be cleared from state.json after exit-130 abort; "
        "a stale marker would cause a spurious recovery log on the next start"
    )


def test_orphaned_in_progress_shown_in_orch_status(workspace):
    """orch status lists in_progress tickets with a role label as possibly orphaned."""
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Orphaned task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "x",
        "-p",
        "1",
    )["id"]
    ws.bd("csaf-toolkit", "update", tid, "--status", "in_progress")

    out = ws.orch("status")

    assert "Possibly orphaned" in out
    assert tid in out


# ------------------------------------------------------------------ recovery edge cases (beads-orch-782.27)


def _seed_running_marker(ws, db, tid, pid):
    """Write state.json with a running marker for (db, tid, pid) and an empty ticket table."""
    state_dir = ws.root / "sys" / ".orchestra"
    state_dir.mkdir(exist_ok=True)
    (state_dir / "state.json").write_text(
        json.dumps(
            {
                "running": {
                    "db": db,
                    "tid": tid,
                    "pid": pid,
                    "started": "2026-01-01T00:00:00",
                },
                "tickets": {},
                "index": {},
                "reviews": {},
                "wps": {},
                "notified": [],
            }
        ),
        encoding="utf-8",
    )


def test_recovery_skipped_for_ticket_with_hold_label(workspace):
    """Dead-run marker for a ticket with awaiting-review: hold label blocks recovery,
    ticket stays in_progress and no 'recovered' message is emitted.
    """
    ws = workspace()

    t1 = ws.bd(
        "csaf-toolkit",
        "create",
        "In-review task",
        "-t",
        "task",
        "-l",
        "role:arch",
        "-d",
        "TEST: true",
        "-p",
        "1",
    )["id"]
    ws.bd("csaf-toolkit", "label", "add", t1, "awaiting-review")
    ws.bd("csaf-toolkit", "update", t1, "--status", "in_progress")

    dead_proc = subprocess.Popen([sys.executable, "-c", ""])
    dead_proc.wait(timeout=PROC_DEADLINE)
    _seed_running_marker(ws, "csaf-toolkit", t1, dead_proc.pid)

    out = ws.orch("run", "--once")

    assert ws.issues("csaf-toolkit")[t1]["status"] == "in_progress", (
        "hold label must block recovery; ticket must stay in_progress"
    )
    assert "recovered interrupted run" not in out


def test_recovery_skipped_for_closed_ticket(workspace):
    """Dead-run marker pointing at a closed ticket: marker cleared, ticket stays closed."""
    ws = workspace()

    t1 = ws.bd(
        "csaf-toolkit",
        "create",
        "Already-done task",
        "-t",
        "task",
        "-l",
        "role:arch",
        "-d",
        "TEST: true",
        "-p",
        "1",
    )["id"]
    ws.bd("csaf-toolkit", "update", t1, "--status", "closed")

    dead_proc = subprocess.Popen([sys.executable, "-c", ""])
    dead_proc.wait(timeout=PROC_DEADLINE)
    _seed_running_marker(ws, "csaf-toolkit", t1, dead_proc.pid)

    out = ws.orch("run", "--once")

    assert ws.issues("csaf-toolkit")[t1]["status"] == "closed", (
        "closed ticket must not be changed by recovery"
    )
    assert "recovered interrupted run" not in out


def test_orphaned_detection_ignores_tickets_with_hold_labels(workspace):
    """An in_progress role ticket with a hold label is not listed as possibly orphaned."""
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Under-review task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "x",
        "-p",
        "1",
    )["id"]
    ws.bd("csaf-toolkit", "label", "add", tid, "awaiting-review")
    ws.bd("csaf-toolkit", "update", tid, "--status", "in_progress")

    out = ws.orch("status")

    assert "Possibly orphaned" not in out


def _create_doc_ticket(ws, title, desc="TEST: true", role="role:arch", prio="0"):
    return ws.bd(
        "csaf-toolkit",
        "create",
        title,
        "-t",
        "docs",
        "-l",
        role,
        "-d",
        desc,
        "-p",
        prio,
    )["id"]


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_approve_during_run_keeps_both_state_changes(workspace):
    """REQ-8: `orch approve` merging A while `orch run` processes B loses neither result."""
    ws = workspace()
    a = _create_doc_ticket(ws, "Update readme", "TEST: sleep 4")  # slow gate: approve outlasts run
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[a]["labels"]
    b = ws.bd(
        "csaf-toolkit",
        "create",
        "Sleep task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true\nFAKE_SLEEP: 1",
        "-p",
        "0",
    )["id"]

    p = _start_orch_bg(ws, "run", "--max", "1")
    _wait_running_marker(ws, p)  # run loaded its state and is busy with B
    # approve loads state now and saves it after run has saved B's result (its gate takes 4 s)
    approve = _start_orch_bg(ws, "approve", a)
    stdout, stderr = p.communicate(timeout=60)
    assert p.returncode == 0, f"orch exited {p.returncode}:\n{stdout}\n{stderr}"
    out, err = approve.communicate(timeout=60)
    assert approve.returncode == 0 and "merged into" in out, f"approve:\n{out}\n{err}"
    assert "awaiting-review" in ws.issues("csaf-toolkit")[b]["labels"]

    issues = ws.issues("csaf-toolkit")
    assert issues[a]["status"] == "closed"  # A's merge happened
    assert "awaiting-review" in issues[b]["labels"]  # B's processing result happened

    state = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))
    assert f"csaf-toolkit:{a}" in state["tickets"], "A's record was lost by run's save"
    assert f"csaf-toolkit:{b}" in state["tickets"], "B's record was lost"
    assert state["index"][a] == "csaf-toolkit" and state["index"][b] == "csaf-toolkit"
    assert not state.get("running"), state.get("running")
    toolkit = ws.root / "csaf-toolkit"
    subjects = subprocess.run(
        ["git", "log", "--merges", "--format=%s", "develop"],
        cwd=toolkit,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert a in subjects


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_archive_ticket_created_once_when_approve_saves_concurrently(workspace):
    """REQ-8: the archive ticket is recorded once, even if approve saves state mid-run."""
    from tests.e2e.test_openspec import CHANGE, add_change

    ws = workspace()
    add_change(ws)
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    p = _start_orch_bg(ws, "run")
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            ws.approve_all()  # every approve saves state while run saves its own
            archives = [
                x for x in ws.issues("csaf-toolkit").values() if x["title"].startswith("Archive")
            ]
            if archives and all(x["status"] == "closed" for x in archives):
                break
            time.sleep(0.2)
        else:
            raise TimeoutError("change was not archived within 90s")
        time.sleep(3)  # let further passes run; they must not create a second archive ticket
    finally:
        _send_interrupt(p)
        p.communicate(timeout=60)

    archive = [x for x in ws.issues("csaf-toolkit").values() if x["title"].startswith("Archive")]
    assert len(archive) == 1, [x["title"] for x in archive]
    state = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))
    rec = state["specs"][f"csaf-toolkit:{CHANGE}"]
    assert rec["archive_ticket"] in ws.issues("csaf-toolkit")


def _run_orch(ws, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _agent_ws_with_ticket(workspace, monkeypatch, config=None):
    ws = workspace()
    ws.bd(
        "csaf-toolkit",
        "create",
        "Guarded task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true",
    )
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(config or ws.sys / "orch.toml"))
    return ws


def _assert_refused(ws, r, before):
    assert r.returncode == 2, f"{r.stdout}\n{r.stderr}"
    assert "dispatcher commands are not available inside an agent run" in r.stderr
    assert ws.issues("csaf-toolkit") == before
    orchestra = ws.sys / ".orchestra"
    assert not (orchestra / "state.json").exists()
    assert not list(orchestra.glob("**/orch.lock")) if orchestra.exists() else True


def test_agent_run_refuses_run_and_approve_on_own_workspace(workspace, monkeypatch):
    ws = _agent_ws_with_ticket(workspace, monkeypatch)
    before = ws.issues("csaf-toolkit")
    _assert_refused(ws, _run_orch(ws, "approve", "x"), before)
    cfg = str(ws.sys / "orch.toml")
    _assert_refused(ws, _run_orch(ws, "--config", cfg, "run", "--once"), before)


@pytest.mark.parametrize("args", [("plan", "text"), ("answer", "q1", "yes"), ("notify",)])
def test_agent_run_refuses_plan_answer_notify(workspace, monkeypatch, args):
    ws = _agent_ws_with_ticket(workspace, monkeypatch)
    _assert_refused(ws, _run_orch(ws, *args), ws.issues("csaf-toolkit"))


def test_agent_run_refuses_via_symlinked_config(workspace, monkeypatch, tmp_path):
    ws = workspace()
    link = tmp_path / "link.toml"
    try:
        link.symlink_to(ws.sys / "orch.toml")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available (Windows without symlink rights)")
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(link))
    _assert_refused(ws, _run_orch(ws, "run", "--once"), ws.issues("csaf-toolkit"))


def test_agent_run_other_workspace_config_does_not_refuse(workspace, monkeypatch, tmp_path):
    ws = workspace()
    other = tmp_path / "other"
    other.mkdir()
    (other / "orch.toml").write_text((ws.sys / "orch.toml").read_text(encoding="utf-8"))
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(other / "orch.toml"))
    r = _run_orch(ws, "run", "--once")
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert "not available inside an agent run" not in r.stderr


def test_agent_run_status_still_works_on_own_workspace(workspace, monkeypatch):
    ws = workspace()
    expected = ws.orch("status")
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    r = _run_orch(ws, "status")
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert r.stdout + r.stderr == expected


def test_agent_run_missing_config_file_does_not_refuse(workspace, monkeypatch, tmp_path):
    ws = workspace()
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(tmp_path / "missing.toml"))
    r = _run_orch(ws, "run", "--once")
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"


def test_agent_run_empty_config_variable_does_not_refuse(workspace, monkeypatch):
    ws = workspace()
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "")
    r = _run_orch(ws, "run", "--once")
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"


def _hooked_ticket(ws, hook):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Env dump",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        f"TEST: true\nFAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]


def test_agent_runs_in_scrubbed_environment(workspace, tmp_path, monkeypatch):
    import os
    import sysconfig
    import uuid

    ws = workspace()
    venv_bin = tmp_path / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    scripts = sysconfig.get_path("scripts")
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / ".venv"))
    monkeypatch.setenv("ORCH_CONFIG", str(ws.sys / "orch.toml"))
    others = os.environ["PATH"].split(os.pathsep)
    monkeypatch.setenv("PATH", os.pathsep.join([scripts, str(venv_bin), *others]))
    dump = tmp_path / "env.json"
    hook = tmp_path / "hook.py"
    hook.write_text(f"import json, os\njson.dump(dict(os.environ), open({str(dump)!r}, 'w'))\n")
    _hooked_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    first = json.loads(dump.read_text())
    dump.unlink()
    # a second run of a new ticket gets a fresh run id
    _hooked_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    second = json.loads(dump.read_text())

    for env in (first, second):
        for gone in ("VIRTUAL_ENV", "ORCH_CONFIG", "PYTHONPATH", "PYTHONHOME"):
            assert gone not in env
        entries = env["PATH"].split(os.pathsep)
        assert entries[0] == str(ws.sys / ".orchestra" / "bin")
        assert scripts not in entries and str(venv_bin) not in entries
        assert entries[1:] == [
            e for e in others if os.path.realpath(e) != os.path.realpath(scripts)
        ]
        assert env["ORCH_AGENT_CONFIG"] == str((ws.sys / "orch.toml").resolve())
        assert uuid.UUID(env["ORCH_RUN_ID"]).version == 4
    assert first["ORCH_RUN_ID"] != second["ORCH_RUN_ID"]


def test_agent_env_names_the_result_file(workspace, tmp_path):
    ws = workspace()
    dump = tmp_path / "env.json"
    hook = tmp_path / "hook.py"
    hook.write_text(
        f"import json, os\njson.dump(dict(os.environ), open({str(dump)!r}, 'w'))\n"
        f"json.dump(os.getcwd(), open({str(dump) + '.cwd'!r}, 'w'))\n"
    )
    _hooked_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    env = json.loads(dump.read_text())
    cwd = json.loads(Path(str(dump) + ".cwd").read_text())
    assert env["ORCH_RESULT_FILE"] == str(Path(cwd).resolve() / ".orch-result.json")


def test_result_from_nested_repo_is_read_where_orch_looks(workspace, tmp_path):
    ws = workspace()
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import os, subprocess\n"
        "os.makedirs('nested', exist_ok=True)\n"
        "subprocess.run(['git', 'init', '-q', 'nested'], check=True)\n"
        "subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit',\n"
        "                '-q', '--allow-empty', '-m', 'x'], cwd='nested', check=True)\n"
        "subprocess.run(['orch-agent', 'result', '--status', 'done', '--summary', 'ok'],\n"
        "               cwd='nested', check=True)\n"
        "EXIT = 0\n"
    )
    tid = _hooked_ticket(ws, hook)
    out = ws.orch("run", "--once")
    assert "result file" not in out and "no result" not in out, out
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"] or (
        "review" in " ".join(ws.issues("csaf-toolkit")[tid]["labels"])
    ), ws.issues("csaf-toolkit")[tid]["labels"]


# ------------------------------------------------------------------ end leftovers (REQ-22)


def _alive(pid):
    """True while pid runs; a zombie (not yet reaped by init) counts as gone."""
    if not sys.platform.startswith("linux"):
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    try:
        state = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return state != "Z"


def _wait_gone(pid, timeout=PROC_DEADLINE):
    end = time.monotonic() + timeout
    while _alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not _alive(pid)


def _leftover_run(ws, tmp_path, hook_code):
    pidfile = tmp_path / "pid"
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import os, subprocess, sys\nif os.path.exists(PIDFILE):  # the review run replays the hook\n"
        "    raise SystemExit\n".replace("PIDFILE", repr(str(pidfile)))
        + hook_code.replace("PIDFILE", repr(str(pidfile)))
        + "\n"
    )
    tid = _hooked_ticket(ws, hook)
    out = ws.orch("run", "--once")
    return tid, out, int(pidfile.read_text())


_SPAWN = (
    "q = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'], {kw}, stdout=subprocess.DEVNULL,"
    " stderr=subprocess.DEVNULL)\nopen(PIDFILE, 'w').write(str(q.pid))"
)


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="detached processes are found through /proc"
)
def test_detached_leftover_is_ended_and_reported(workspace, tmp_path):
    ws = workspace()
    tid, out, pid = _leftover_run(ws, tmp_path, _SPAWN.format(kw="start_new_session=True"))
    assert _wait_gone(pid)
    line = f"{tid}: ended leftover process {pid}: {sys.executable} -c import time; time.sleep(600)"
    assert line in out, out
    assert out.index(line) < out.index(f"{tid}: done, review"), out
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert any("Ended 1 leftover process(es)" in h and f"{pid} " in h for h in st["history"])


def test_leftover_in_the_agents_own_group_is_ended(workspace, tmp_path):
    ws = workspace()
    _, _, pid = _leftover_run(ws, tmp_path, _SPAWN.format(kw="start_new_session=False"))
    assert _wait_gone(pid)


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM and process groups are POSIX")
def test_group_member_ignoring_sigterm_is_killed(workspace, tmp_path):
    ws = workspace()
    code = (
        "q = subprocess.Popen(['env', '-u', 'ORCH_RUN_ID', 'sh', '-c',"
        " 'trap \"\" TERM; exec sleep 600'], stdout=subprocess.DEVNULL,"
        " stderr=subprocess.DEVNULL)\nopen(PIDFILE, 'w').write(str(q.pid))"
    )
    _, _, pid = _leftover_run(ws, tmp_path, code)
    assert _wait_gone(pid)


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="detached processes are found through /proc"
)
def test_unrelated_processes_survive_and_clean_run_logs_nothing(workspace, tmp_path):
    import uuid

    ws = workspace()
    env = os.environ | {"ORCH_RUN_ID": str(uuid.uuid4())}
    plain = subprocess.Popen(["sleep", "600"])
    lookalike = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(600)", "-m", "beads_orch", "run"], env=env
    )
    try:
        _hooked_ticket(ws, tmp_path / "hook.py")
        (tmp_path / "hook.py").write_text("pass\n")
        out = ws.orch("run", "--once")
        assert "leftover" not in out, out
        assert plain.poll() is None and lookalike.poll() is None
    finally:
        plain.kill()
        lookalike.kill()
        plain.wait()
        lookalike.wait()


# ------------------------------------------------------------------ install changed (REQ-19)

FINGERPRINT_PLUGIN = """
import os
from beads_orch import agents

_real = agents.install_fingerprint
_calls = [0]


def _wrapped(*a, **kw):
    _calls[0] += 1
    fp = _real(*a, **kw)
    mode = os.environ["FP_MODE"]
    if _calls[0] % 2 == 0 and mode == "change":
        return (*fp, ("version", "changed"))
    if _calls[0] % 2 == 0 and mode == "raise":
        raise FileNotFoundError("gone")
    if _calls[0] % 2 == 1 and mode == "raise-before":
        raise PermissionError("denied")
    return fp


agents.install_fingerprint = _wrapped
"""


def _fingerprint_ws(workspace, monkeypatch, mode):
    monkeypatch.setenv("FP_MODE", mode)
    ws = workspace(plugin_files=["plugins/fp.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "fp.py").write_text(FINGERPRINT_PLUGIN)
    tids = [
        ws.bd(
            "csaf-toolkit",
            "create",
            title,
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "-d",
            "TEST: true",
            "-p",
            prio,
        )["id"]
        for title, prio in (("First", "1"), ("Second", "2"))
    ]
    return ws, tids


@pytest.mark.parametrize(
    ("mode", "detail"),
    [
        ("change", "changed: version"),
        ("raise", "fingerprint failed after the run: FileNotFoundError"),
        ("raise-before", "fingerprint failed before the run: PermissionError"),
    ],
)
def test_install_change_stops_loop_and_keeps_ticket(workspace, monkeypatch, mode, detail):
    ws, (first, second) = _fingerprint_ws(workspace, monkeypatch, mode)
    r = _run_orch(ws, "run")
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "Traceback" not in out
    assert f"installation changed during run of {first}: {detail}" in out
    issues = ws.issues("csaf-toolkit")
    assert issues[first]["status"] == "open"
    assert "needs-human" in issues[first]["labels"]
    assert issues[second]["status"] == "open"
    assert "needs-human" not in issues[second]["labels"]
    assert f"{second} (csaf-toolkit): starting" not in out
    if mode != "raise-before":
        assert f"{first} (csaf-toolkit): starting" in out
    assert not any(x["title"].startswith("Review") for x in issues.values())
    st = _state_ticket(ws, "csaf-toolkit", first)
    assert st is None or st["attempts"] == 0


def test_untouched_install_continues_normally(workspace, monkeypatch):
    ws, (first, second) = _fingerprint_ws(workspace, monkeypatch, "same")
    r = _run_orch(ws, "run", "--once")
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "installation changed" not in out
    assert f"{first}: done, review" in out
    assert any(x["title"].startswith("Review") for x in ws.issues("csaf-toolkit").values())


# ------------------------------------------------------------------ invalid result files (REQ-18)


def _result_hook(tmp_path, body, only=None):
    """A FAKE_HOOK that writes the result file by hand; `only` limits it to one role's prompt."""
    hook = tmp_path / "hook.py"
    guard = f"if {only!r} in p.splitlines()[0]:\n    " if only else ""
    code = f"open('.orch-result.json', 'wb').write({body!r})\nEXIT = 0\n"
    hook.write_text(guard + code.replace("\n", "\n    ", 1 if only else 0).rstrip(" "))
    return hook


def _hook_ticket(ws, hook, role="impl-simple"):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Hand-written result",
        "-t",
        "task",
        "-l",
        f"role:{role}",
        "-d",
        f"TEST: true\nFAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]


def test_invalid_json_result_is_named_in_log_and_history(workspace, tmp_path):
    ws = workspace()
    hook = _result_hook(tmp_path, b'{"status": "done", "summary": "a\x1fb"}')
    tid = _hook_ticket(ws, hook)
    out = ws.orch("run", "--once")
    msg = "result file invalid: Invalid control character at (line 1 column 33)"
    assert f"{tid}: {msg}" in out, out
    assert "agent run failed" not in out
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert any(msg in h for h in st["history"]), st["history"]
    assert not any("agent run failed" in h for h in st["history"])


def test_non_object_result_is_named(workspace, tmp_path):
    ws = workspace()
    tid = _hook_ticket(ws, _result_hook(tmp_path, b"[1]"))
    out = ws.orch("run", "--once")
    assert f"{tid}: result file invalid: not a JSON object" in out, out
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert any("result file invalid: not a JSON object" in h for h in st["history"])


def test_non_utf8_result_is_named_without_content(workspace, tmp_path):
    ws = workspace()
    tid = _hook_ticket(ws, _result_hook(tmp_path, b'{"summary": "\xff SECRET"}'))
    out = ws.orch("run", "--once")
    assert f"{tid}: result file invalid: not valid UTF-8 (byte 13)" in out, out
    assert "SECRET" not in out
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert not any("SECRET" in h for h in st["history"])


def test_hand_written_valid_result_is_processed_as_done(workspace, tmp_path):
    ws = workspace()
    tid = _hook_ticket(ws, _result_hook(tmp_path, b'{"status": "done", "summary": "x"}'))
    out = ws.orch("run", "--once")
    assert "result file invalid" not in out
    assert f"{tid}: done, review" in out, out


def test_missing_result_keeps_agent_run_failed(workspace, tmp_path):
    ws = workspace()
    hook = tmp_path / "hook.py"
    hook.write_text("EXIT = 1\n")  # a failing exit is not "unfinished": no rerun, as before
    tid = _hook_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert "result file invalid" not in out
    assert out.count("starting") == 1
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert any("agent run failed" in h for h in st["history"]), st["history"]


def test_exit_zero_without_result_is_unfinished_after_the_free_rerun(workspace, tmp_path):
    ws = workspace()
    hook = tmp_path / "hook.py"
    hook.write_text("EXIT = 0\n")
    tid = _hook_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert out.count(f"{tid} (csaf-toolkit): starting") == 2
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["attempts"] == 1
    assert any("no result file" in h for h in st["history"]), st["history"]
    assert not any("agent run failed" in h for h in st["history"])


def test_invalid_review_result_is_named_in_review_history(workspace, tmp_path):
    ws = workspace()
    hook = _result_hook(tmp_path, b"{not json", only="code reviewer")
    _hook_ticket(ws, hook)
    out = ws.orch("run", "--once")
    msg = "result file invalid: Expecting property name enclosed in double quotes (line 1 column 2)"
    assert msg in out, out
    review = next(
        k for k, v in ws.issues("csaf-toolkit").items() if v["title"].startswith("Review")
    )
    st = _state_ticket(ws, "csaf-toolkit", review)
    assert any(h.endswith(msg) for h in st["history"]), st["history"]
    assert st["attempts"] >= 1


def test_invalid_plan_result_is_named_in_needs_human(workspace, tmp_path):
    ws = workspace()
    hook = _result_hook(tmp_path, b"")
    tid = _hook_ticket(ws, hook, role="plan")
    out = ws.orch("run", "--once")
    msg = "result file invalid: Expecting value (line 1 column 1)"
    assert f"{tid}: {msg}" in out, out
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert msg in st["history"]


# ------------------------------------------------------------------ restore the ticket (REQ-20, REQ-21)

_BD = "import subprocess\ndef bd(*a): subprocess.run(['bd', *a], check=True)\n"


def _guard_ticket(ws, tmp_path, body, role="impl-simple", first="implementer", title="Guarded"):
    """A ticket whose agent first runs `body` (Python with bd(...), tid); `first` limits the role."""
    hook = tmp_path / f"hook-{title}.py"
    hook.write_text(
        _BD
        + f"if {first!r} in p.splitlines()[0]:\n"
        + "".join(f"    {x}\n" for x in body.split("\n"))
    )
    return ws.bd(
        "csaf-toolkit",
        "create",
        title,
        "-t",
        "task",
        "-l",
        f"role:{role}",
        "-d",
        f"TEST: true\nFAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]


def _calls(path):
    rows = [json.loads(x)["argv"] for x in path.read_text().splitlines()]
    return rows


def test_agent_closing_and_claiming_its_ticket_is_restored(workspace, tmp_path, monkeypatch):
    ws = workspace()
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
    tid = _guard_ticket(ws, tmp_path, "bd('update', tid, '--claim')\nbd('close', tid)")
    out = ws.orch("run", "--once")
    note = (
        "Agent changed status from 'in_progress' to 'closed', assignee from '' to 'fake'; "
        "orch restored them"
    )
    assert f"{tid}: {note}" in out, out
    assert out.index(note) < out.index(f"{tid}: done, review"), out
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "in_progress" and i["assignee"] == "" and "ready-to-merge" in i["labels"]
    assert tid in ws.orch("pending")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert note in st["history"]
    assert st.get("attempts", 0) == 0
    argv = [a for a in _calls(calls) if tid in a]
    names = [" ".join(a[:3]) for a in argv]
    reopen = names.index(f"reopen {tid}")
    assert names.index(f"update {tid} --status", reopen) > reopen
    assert ["update", tid, "--assignee="] in argv


def test_agent_adding_a_hold_label_has_it_removed(workspace, tmp_path):
    ws = workspace()
    tid = _guard_ticket(ws, tmp_path, "bd('label', 'add', tid, 'needs-human')")
    out = ws.orch("run", "--once")
    assert "added label 'needs-human'; orch restored them" in out, out
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "needs-human" not in labels and "ready-to-merge" in labels


def test_agent_removing_a_role_label_has_it_added_back(workspace, tmp_path):
    ws = workspace()
    tid = _guard_ticket(ws, tmp_path, "bd('label', 'remove', tid, 'role:impl-simple')")
    out = ws.orch("run", "--once")
    assert "removed label 'role:impl-simple'; orch restored them" in out, out
    assert "role:impl-simple" in ws.issues("csaf-toolkit")[tid]["labels"]


def test_replanner_may_swap_the_role(workspace, tmp_path):
    ws = workspace()
    tid = _guard_ticket(
        ws,
        tmp_path,
        "bd('label', 'remove', tid, 'role:replan')\nbd('label', 'add', tid, 'role:impl-complex')",
        role="replan",
        first="Ticket",
        title="Replanned",
    )
    out = ws.orch("run", "--once")
    assert "orch restored" not in out, out
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "role:impl-complex" in labels and "role:replan" not in labels


def test_planner_closing_another_ticket_is_not_restored(workspace, tmp_path):
    ws = workspace()
    other = ws.bd(
        "csaf-toolkit", "create", "Superseded", "-t", "task", "-l", "role:impl-simple", "-p", "3"
    )["id"]
    tid = _guard_ticket(
        ws,
        tmp_path,
        f"bd('close', {other!r})",
        role="arch",
        first="repo architect",
        title="Delta",
    )
    ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[other]["status"] == "closed"
    assert tid in ws.issues("csaf-toolkit")


def test_assignee_snapshot_is_one_token_and_never_forced(workspace, tmp_path, monkeypatch):
    ws = workspace()
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
    tid = _guard_ticket(ws, tmp_path, "bd('update', tid, '--claim')")
    ws.bd("csaf-toolkit", "update", tid, "--assignee=--force")
    ws.orch("run", "--once")
    argv = _calls(calls)
    assert ["update", tid, "--assignee=--force"] in argv[argv.index(["show", tid]) + 1 :]
    assert not any("--force" in a for a in argv if "--assignee=--force" not in a)
    assert ws.issues("csaf-toolkit")[tid]["assignee"] == "--force"


def test_failing_restore_is_logged_and_the_loop_continues(workspace, tmp_path, monkeypatch):
    ws = workspace()
    monkeypatch.setenv("FAKE_BD_FAIL", "--assignee=")
    tid = _guard_ticket(ws, tmp_path, "bd('update', tid, '--claim')")
    out = ws.orch("run", "--once")
    assert f"{tid}: restoring assignee failed: 1" in out, out
    assert f"{tid}: done, review" in out, out
    assert "Traceback" not in out


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="POSIX background process")
def test_restore_happens_after_leftovers_and_before_the_result(workspace, tmp_path):
    ws = workspace()
    body = (
        "import sys\n"
        "subprocess.Popen([sys.executable, '-c', 'import subprocess, sys, time\\n"
        'time.sleep(600)\\nsubprocess.run(["bd", "close", sys.argv[1]])\', tid],'
        " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)"
    )
    tid = _guard_ticket(ws, tmp_path, body)
    out = ws.orch("run", "--once")
    leftover = out.index(f"{tid}: ended leftover process")
    restored = out.index(f"{tid}: Agent changed") if "Agent changed" in out else -1
    done = out.index(f"{tid}: done, review")
    time.sleep(3)  # a surviving process would have closed the ticket by now
    assert ws.issues("csaf-toolkit")[tid]["status"] != "closed"
    assert restored == -1 and leftover < done


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX signal semantics")
def test_interrupted_run_still_restores_the_ticket(workspace, tmp_path):
    ws = workspace()
    tid = _guard_ticket(
        ws,
        tmp_path,
        "bd('label', 'add', tid, 'ready-to-merge')\nbd('close', tid)\nimport time\ntime.sleep(10)",
    )
    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    _wait_running_marker(ws, p)
    _wait_ticket_closed(ws, "csaf-toolkit", tid)  # the agent has closed it and now sleeps
    _wait_agent_started(out)
    _interrupt_twice(p, out)
    _wait_aborted(p, out)
    stdout, stderr = out.text(), out.err_text()
    assert p.returncode == 130, f"orch exited {p.returncode}:\n{stdout}\n{stderr}"
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "open" and "ready-to-merge" not in i["labels"]


# ------------------------------------------------------------------ closed tickets with unmerged work (beads-orch-kda.28)


def _closed_ticket(ws, title, label):
    tid = ws.bd("csaf-toolkit", "create", title, "-t", "task", "-d", "x", "-p", "1")["id"]
    ws.bd("csaf-toolkit", "label", "add", tid, label)
    ws.bd("csaf-toolkit", "close", tid)
    return tid


def _snapshot(ws):
    paths = [ws.root / "csaf-toolkit" / ".beads" / "db.json"]
    paths.append(ws.root / "sys" / ".orchestra" / "state.json")
    return [p.read_bytes() if p.exists() else None for p in paths]


def test_closed_ready_to_merge_ticket_is_listed_without_writes(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _closed_ticket(ws, "Stranded", "ready-to-merge")
    before = _snapshot(ws)
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
    pending = ws.orch("pending")
    status = ws.orch("status")
    assert (
        f"{tid} (csaf-toolkit): Stranded (closed — merge with `orch approve` after reopening)"
        in pending
    )
    assert "   Closed with unmerged work:\n" in status
    assert f"     {tid}: Stranded" in status
    assert {a[0] for a in _calls(calls)} <= {"list", "show", "ready"}
    assert _snapshot(ws) == before


def test_closed_awaiting_review_ticket_is_listed_in_status_only(workspace):
    ws = workspace()
    tid = _closed_ticket(ws, "Awaiting", "awaiting-review")
    assert tid not in ws.orch("pending")
    assert "Nothing waiting for approval." in ws.orch("pending")
    assert f"     {tid}: Awaiting" in ws.orch("status")


def test_without_stranded_tickets_output_is_unchanged(workspace):
    ws = workspace()
    ws.bd("csaf-toolkit", "create", "Open", "-t", "task", "-d", "x", "-p", "1")
    assert ws.orch("pending") == "Nothing waiting for approval.\n"
    status = ws.orch("status")
    assert "Closed with unmerged work" not in status
    assert "closed" not in ws.orch("pending")
    lines = status.splitlines()
    assert lines[lines.index("Tools:") - 1] == "Open questions for you: 0"
    assert all(not ln.startswith("     ") for ln in status.splitlines())


def _set_gate_setup(ws, setup):
    config_path = ws.root / "sys" / "orch.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            f'require_approval = true\ntest_command = "true"\ngate_setup = "{setup}"',
        ),
        encoding="utf-8",
    )


def _readme_ticket(ws, test):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"TEST: {test}",
        "-p",
        "1",
    )["id"]


def test_gate_setup_failure_holds_needs_human_without_attempt(workspace, monkeypatch, tmp_path):
    ws = workspace()
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    monkeypatch.setenv("TMPDIR", str(tmpdir))
    _set_gate_setup(ws, "false")
    tid = _readme_ticket(ws, "true")
    out = ws.orch("run", "--once")
    assert "gate setup failed (exit 1)" in out
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0
    assert not list(tmpdir.glob("orch-gate-status-*"))


def test_gate_command_failure_after_setup_counts_attempt(workspace, monkeypatch, tmp_path):
    ws = workspace()
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    monkeypatch.setenv("TMPDIR", str(tmpdir))
    _set_gate_setup(ws, "true")
    tid = _readme_ticket(ws, "false")
    ws.orch("run", "--max", "1")
    assert "needs-human" not in ws.issues("csaf-toolkit")[tid]["labels"]
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] >= 1
    assert not list(tmpdir.glob("orch-gate-status-*"))


def _set_toolkit_keys(ws, keys):
    """Replace csaf-toolkit's `test_command = "true"` line with the given config lines."""
    config_path = ws.root / "sys" / "orch.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            "require_approval = true\n" + keys,
        ),
        encoding="utf-8",
    )


def _toolkit_head(ws):
    toolkit = ws.root / "csaf-toolkit"
    return subprocess.run(
        ["git", "rev-parse", "develop"], cwd=toolkit, check=True, capture_output=True, text=True
    ).stdout.strip()


def _docs_ticket(ws, test_line):
    description = f"TEST: {test_line}" if test_line else "x"
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        description,
        "-p",
        "1",
    )["id"]


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_gate_runs_test_command_not_test_line(workspace):
    """REQ-31: a passing TEST: line reaches ready-to-merge; the failing test_command blocks merge."""
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = "false"')
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    before = _toolkit_head(ws)
    out = ws.orch("approve", tid)
    assert "merged into" not in out, out
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "open" and "ready-to-merge" not in i["labels"]
    assert _toolkit_head(ws) == before


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_gate_falls_back_to_test_line(workspace):
    """With an empty test_command the TEST: line is the merge gate and runs in the worktree."""
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = ""\nreuse_gate_results = false')
    # The marker lives outside the worktree: the gate runs on the committed tree, so a file it
    # creates inside the worktree is no longer committed and is removed with the worktree.
    tid = _docs_ticket(ws, f"pwd > {ws.root}/merge-marker")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    for m in ws.root.rglob("merge-marker"):
        m.unlink()
    before = _toolkit_head(ws)
    out = ws.orch("approve", tid)
    assert "merged into" in out, out
    found = list(ws.root.rglob("merge-marker"))
    assert found, "merge gate did not run the TEST: line"
    assert ".orch-worktrees" in found[0].read_text(), "merge gate did not run in the worktree"
    assert _toolkit_head(ws) != before
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_without_any_gate_merges(workspace):
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = ""')
    tid = _docs_ticket(ws, "")
    ws.orch("run", "--once")
    before = _toolkit_head(ws)
    out = ws.orch("approve", tid)
    assert "merged into" in out, out
    assert _toolkit_head(ws) != before


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_gate_setup_failure_keeps_ready_to_merge(workspace):
    """REQ-30 (c): gate_setup failing at merge holds the ticket with needs-human."""
    ws = workspace()
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_setup = "false"')
    before = _toolkit_head(ws)
    ws.orch("approve", tid)
    i = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i["labels"] and "needs-human" in i["labels"]
    assert i["status"] not in ("open", "closed")
    assert _toolkit_head(ws) == before


def _break_gate_shell(ws, line):
    p = ws.sys / "orch.toml"
    text = p.read_text(encoding="utf-8")
    p.write_text(text.replace("[general]\n", f"[general]\n{line}\n", 1), encoding="utf-8")


def test_gate_shell_as_string_exits_2_before_any_bd_write(workspace, tmp_path, monkeypatch):
    ws = workspace()
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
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
    )["id"]
    calls.unlink(missing_ok=True)
    _break_gate_shell(ws, 'gate_shell = "bash -lc"')
    for args in (("status",), ("run", "--once")):
        r = subprocess.run(
            [sys.executable, "-m", "beads_orch", *args],
            cwd=ws.sys,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert r.returncode == 2, r.stdout + r.stderr
        assert "gate_shell" in r.stderr
    assert not calls.exists()
    assert ws.issues("csaf-toolkit")[tid]["status"] != "in_progress"


def test_flow_with_absolute_gate_shell(workspace):
    import shutil

    ws = workspace()
    _break_gate_shell(ws, f'gate_shell = ["{shutil.which("bash")}", "-lc"]')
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
    )["id"]
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]


def test_orch_agent_invalid_gate_shell_exits_2(workspace, tmp_path):
    ws = workspace()
    _break_gate_shell(ws, "gate_shell = []")
    env = os.environ | {
        "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
        "ORCH_DB": "csaf-toolkit",
        "ORCH_AGENT_CONFIG": str(ws.sys / "orch.toml"),
    }
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch.agentcli", "backlog", "--from", "x", "--title", "t"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 2, r.stderr
    assert r.stderr.startswith("orch-agent backlog:") and "gate_shell" in r.stderr


@pytest.mark.skipif(os.name == "nt", reason="gate_setup sources a POSIX venv activate script")
@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_gate_setup_venv_and_absolute_gate_shell(workspace, tmp_path):
    """ADR-0011 end to end: gate_setup activates a venv, gate_shell is an absolute bash path.

    A passing setup makes the TEST line see $VIRTUAL_ENV and the ticket merges after approve;
    a failing setup in a second repo is an environment fault: needs-human, attempts stay 0.
    """
    bash = shutil.which("bash")
    assert bash, "bash is required"
    venv = tmp_path / "gate-venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    missing = tmp_path / "missing"

    ws = workspace()
    config_path = ws.root / "sys" / "orch.toml"
    text = config_path.read_text(encoding="utf-8")
    block = 'require_approval = true\ntest_command = "true"'
    assert text.count(block) == 2
    toolkit_block, pipeline_block = (
        f'{block}\ngate_setup = ". {venv}/bin/activate"',
        f'{block}\ngate_setup = ". {missing}/bin/activate"',
    )
    text = text.replace(block, toolkit_block, 1)
    head, sep, tail = text.partition("[repos.csaf-pipeline]")
    tail = tail.replace(block, pipeline_block, 1)
    text = head + sep + tail
    text = text.replace("[general]\n", f'[general]\ngate_shell = ["{bash}", "-lc"]\n', 1)
    config_path.write_text(text, encoding="utf-8")

    good = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f'TEST: test "$VIRTUAL_ENV" = {venv}',
        "-p",
        "1",
    )["id"]
    bad = ws.bd(
        "csaf-pipeline",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        "TEST: true",
        "-p",
        "1",
    )["id"]

    out = ws.orch("run", "--once")
    assert f"preflight: gate shell is {bash}" in out

    good_issue = ws.issues("csaf-toolkit")[good]
    assert "ready-to-merge" in good_issue["labels"]
    assert "needs-human" not in good_issue["labels"]

    bad_issue = ws.issues("csaf-pipeline")[bad]
    assert "needs-human" in bad_issue["labels"]
    assert "ready-to-merge" not in bad_issue["labels"]
    st = _state_ticket(ws, "csaf-pipeline", bad)
    assert st is not None and st["attempts"] == 0

    out = ws.orch("approve", good)
    assert "merged" in out.lower()
    merged = ws.issues("csaf-toolkit")[good]
    assert merged["status"] == "closed"
    assert "ready-to-merge" not in (merged.get("labels") or [])


def test_ticket_with_open_sub_tickets_is_held_until_they_close(workspace, monkeypatch):
    """Scenario: Replan with sub-tickets (the original waits, then runs as impl-complex)."""
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    ws = workspace()
    tid = ws.bd(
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
    )["id"]
    out = ws.orch("run", "--max", "5")
    assert "escalated impl-complex → replan" in out
    kids = [f"{tid}.1", f"{tid}.2"]
    assert all(k in ws.issues("csaf-toolkit") for k in kids)
    state_file = ws.sys / ".orchestra" / "state.json"
    before = json.loads(state_file.read_text(encoding="utf-8"))["tickets"][f"csaf-toolkit:{tid}"]
    held = ws.orch("run", "--once")
    lines = [x for x in held.splitlines() if f"{tid}: held by open sub-tickets" in x]
    assert f"{tid}: held by open sub-tickets: {kids[0]}, {kids[1]}" in lines[0]
    texts = [x.split("] ", 1)[1] for x in lines]
    assert all(a != b for a, b in zip(texts, texts[1:], strict=False)), "hold repeated"
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"
    after = json.loads(state_file.read_text(encoding="utf-8"))["tickets"][f"csaf-toolkit:{tid}"]
    assert after == before
    for k, v in ws.issues("csaf-toolkit").items():
        if k.startswith(f"{tid}.") and v.get("status") != "closed":
            ws.bd("csaf-toolkit", "close", k)
    ws.orch("run", "--once")
    assert "role:impl-complex" in ws.issues("csaf-toolkit")[tid]["labels"]
    state = json.loads(state_file.read_text(encoding="utf-8"))["tickets"][f"csaf-toolkit:{tid}"]
    assert state != before


def test_sibling_id_with_the_same_digits_does_not_hold_a_ticket():
    from beads_orch.beads import open_descendants

    issues = [{"id": "x.20", "status": "open"}, {"id": "x.2.1", "status": "closed"}]
    assert open_descendants("x.2", issues) == []
    assert open_descendants("x.2", [*issues, {"id": "x.2.2", "status": "open"}]) == ["x.2.2"]


def test_epic_with_open_child_is_not_held(workspace, monkeypatch):
    from beads_orch import loop
    from beads_orch.config import C

    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    monkeypatch.setenv("BEADS_DIR", str(ws.root / "csaf-toolkit" / ".beads"))
    monkeypatch.setattr(loop, "all_dbs", lambda: ["csaf-toolkit"])
    epic = {"id": "e-1", "issue_type": "epic", "status": "open", "labels": ["role:arch"]}
    monkeypatch.setattr(loop, "ready", lambda db: [epic])
    monkeypatch.setattr(loop, "issue", lambda db, t: epic)
    monkeypatch.setattr(loop, "role_of", lambda i: "arch")
    monkeypatch.setattr(loop, "level_of", lambda db: "repo")
    monkeypatch.setitem(C.roles, "arch", {"level": "repo"})

    def boom(db):
        raise AssertionError("open_issues must not be read for an epic")

    monkeypatch.setattr(loop, "open_issues", boom)
    assert loop.next_ticket()[1] is epic


def _next_ticket_in_process(ws, monkeypatch):
    from beads_orch import loop
    from beads_orch.config import C

    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr(loop, "all_dbs", lambda: ["csaf-toolkit"])
    monkeypatch.setattr(loop, "_HELD", {})
    return loop


def _parent_with_children(ws, n):
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Parent",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true",
    )["id"]
    for k in range(n):
        ws.bd(
            "csaf-toolkit", "create", f"Kid {k}", "-t", "task", "--parent", tid, "-d", "TEST: true"
        )
    return tid


def test_hold_is_logged_once_per_descendant_set_across_passes(workspace, monkeypatch, capsys):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    tid = _parent_with_children(ws, 2)
    for _ in range(3):
        assert loop.next_ticket()[1] is None
    out = capsys.readouterr().out
    assert out.count(f"{tid}: held by open sub-tickets: {tid}.1, {tid}.2") == 1
    ws.bd("csaf-toolkit", "create", "Kid 3", "-t", "task", "--parent", tid, "-d", "TEST: true")
    assert loop.next_ticket()[1] is None
    assert loop.next_ticket()[1] is None
    out = capsys.readouterr().out
    assert out.count(f"{tid}: held by open sub-tickets: {tid}.1, {tid}.2, {tid}.3") == 1
    for k in (1, 2, 3):
        ws.bd("csaf-toolkit", "close", f"{tid}.{k}")
    assert loop.next_ticket()[1]["id"] == tid


def test_hold_sees_children_beyond_the_default_list_limit(workspace, monkeypatch):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    tid = _parent_with_children(ws, 1)
    db = ws.root / "csaf-toolkit" / ".beads" / "db.json"
    data = json.loads(db.read_text(encoding="utf-8"))
    kid = f"{tid}.1"
    for n in range(60):
        data["i"][f"filler-{n:02d}"] = {**data["i"][kid], "id": f"filler-{n:02d}", "labels": []}
    db.write_text(json.dumps(data), encoding="utf-8")
    assert loop.next_ticket()[1] is None


def test_list_failure_does_not_dispatch_a_candidate(workspace, monkeypatch):
    import subprocess

    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    tid = _parent_with_children(ws, 1)
    monkeypatch.setenv("FAKE_BD_FAIL", "list --limit 0")
    with pytest.raises(subprocess.CalledProcessError):
        loop.next_ticket()
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"


def test_replan_labels_the_sub_tickets_of_a_labelled_ticket(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Add broken thing",
        "-t",
        "task",
        "-l",
        "role:impl-simple,change:x",
        "-d",
        "TEST: false",
        "-p",
        "1",
    )["id"]
    out = ws.orch("run", "--max", "5")
    assert "escalated impl-complex → replan" in out
    for k in (f"{tid}.1", f"{tid}.2"):
        assert "change:x" in ws.issues("csaf-toolkit")[k]["labels"]


def test_replan_labels_only_accepted_descendants(monkeypatch):
    from beads_orch import kinds

    logs: list[str] = []
    added: list[tuple] = []
    issues = {
        "t": {"id": "t", "labels": ["change:x"]},
        "t.1": {"id": "t.1", "status": "open"},
        "t.2": {"id": "t.2", "status": "closed"},
        "t.3": {"id": "t.3x", "status": "open"},
        "t.4": RuntimeError("gone"),
        "o.1": {"id": "o.1", "status": "open"},
    }

    def fake_issue(db, tid):
        i = issues[tid]
        if isinstance(i, Exception):
            raise i
        return i

    monkeypatch.setattr(kinds, "issue", fake_issue)
    monkeypatch.setattr(kinds, "log", logs.append)
    monkeypatch.setattr(specs_mod, "log", logs.append)
    monkeypatch.setattr(specs_mod, "label_add", lambda db, tid, lb: added.append((tid, lb)))
    kinds._label_replan(
        "db", "t", {"created": ["--help", "t.1", "t.2", "t.3", "t.4", "o.1", "t.1"]}
    )
    assert added == [("t.1", "change:x")]
    assert len(logs) == 5 and all("not labelled" in x or "ignored" in x for x in logs)
    # a label value that is not allowed, or none at all, labels nothing
    issues["t"] = {"id": "t", "labels": ["change:a b"]}
    kinds._label_replan("db", "t", {"created": ["t.1"]})
    issues["t"] = {"id": "t", "labels": []}
    kinds._label_replan("db", "t", {"created": ["t.1"]})
    assert added == [("t.1", "change:x")]
    # a malformed created field is ignored
    issues["t"] = {"id": "t", "labels": ["change:x"]}
    kinds._label_replan("db", "t", {"created": "t.1"})
    assert added == [("t.1", "change:x")]


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_plan_integrity_end_to_end(workspace, monkeypatch):
    from tests.e2e.test_openspec import TASKS, add_change, git

    repo = "csaf-toolkit"
    ws = workspace()
    add_change(ws)
    c = ws.root / repo / "openspec/changes/plan-integrity"
    (c / "specs").mkdir(parents=True)
    (c / "proposal.md").write_text("# Proposal\n\n## Why\nIntegrity.\n", encoding="utf-8")
    (c / "tasks.md").write_text(TASKS, encoding="utf-8")
    git(ws, repo, "add", ".")
    git(ws, repo, "commit", "-qm", "Propose plan-integrity")
    label = "change:plan-integrity"

    def labelled():
        return {x["id"]: x for x in ws.bd(repo, "list", "--all", "--label", label)}

    def by_title(prefix):
        return [x for x in ws.issues(repo).values() if x["title"].startswith(prefix)]

    monkeypatch.setenv("FAKE_PLAN_LIST_EPIC", "1")  # the planner reports the epic as created
    plan_id = ws.orch("plan", "--repo", repo, "--change", "plan-integrity").strip()
    assert ws.issues(repo)[plan_id]["title"] == "Plan: plan-integrity"
    ws.orch("run", "--max", "1")  # the plan run
    tickets = {x["title"]: x["id"] for x in by_title("Implement spec task")}
    epic = next(i for i, x in ws.issues(repo).items() if x["title"] == "Spec feature")
    assert {plan_id, epic, *tickets.values()} <= set(labelled())

    late = ws.bd(repo, "create", "Late", "-t", "task", "--parent", epic, "-d", "x")["id"]
    assert late not in labelled()

    def set_test_line(tid, line):  # the fake bd has no description update
        db = ws.root / repo / ".beads" / "db.json"
        data = json.loads(db.read_text(encoding="utf-8"))
        data["i"][tid]["description"] = f"Spec tasks: 1.1\n{line}"
        db.write_text(json.dumps(data), encoding="utf-8")

    broken = tickets["Implement spec task 1.1"]
    set_test_line(broken, "TEST: false")
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    out = ""
    for _ in range(6):  # the broken ticket escalates to a replan, which splits it
        out += ws.orch("run", "--once")
        if any(x["title"].startswith("Sub 1 of") for x in ws.issues(repo).values()):
            break
    assert "escalated impl-simple → impl-complex" in out
    assert "escalated impl-complex → replan" in out
    subs = sorted(i for i, x in ws.issues(repo).items() if x["title"].startswith("Sub "))
    assert len(subs) == 2 and set(subs) <= set(labelled())
    assert f"{broken}: held by open sub-tickets" in out
    set_test_line(broken, "TEST: true")  # the split is what fixes it

    starting = f"{broken} (csaf-toolkit): starting"
    ws.orch("approve", subs[0])
    held = ws.orch("run", "--once")  # one sub-ticket merged, the other still waits
    assert starting not in held
    assert ws.issues(repo)[subs[0]]["status"] == "closed"
    assert ws.issues(repo)[subs[1]]["status"] != "closed"
    ws.orch("approve", subs[1])
    freed = ws.orch("run", "--once")
    assert starting + " fake" in freed and "role:impl-complex" in ws.issues(repo)[broken]["labels"]

    ws.cycle(8)  # everything else merges; the late ticket keeps the archive away
    assert ws.issues(repo)[broken]["status"] == "closed"
    assert all(x["status"] == "closed" for x in by_title("Implement spec task"))
    assert by_title("Archive") == []
    assert ws.issues(repo)[late]["status"] != "closed"

    ws.bd(repo, "close", late, "--reason", "done")
    ws.cycle(6)
    archive = by_title("Archive")
    assert len(archive) == 1 and archive[0]["status"] == "closed"
    assert archive[0]["id"] in labelled()
    assert ws.issues(repo)[epic]["status"] == "closed"
    assert ws.open_ids(repo) == []


def _reuse_setup(ws, tmp_path, extra=""):
    """A ticket at ready-to-merge whose merge gate counts its runs (the attempt gate is `true`)."""
    counter = tmp_path / "gate-count"
    _set_toolkit_keys(ws, f'test_command = "echo run >> {counter}"\n{extra}')
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    return tid, counter


def _gate_runs(counter):
    return len(counter.read_text().splitlines()) if counter.exists() else 0


def _dirty_then_approve(ws, tid):
    """First approve is held by a dirty main checkout; the second runs after cleaning it."""
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "README").write_text("dirty\n")
    assert "checkout" in ws.orch("approve", tid)
    subprocess.run(["git", "checkout", "--", "README"], cwd=toolkit, check=True)


def _ticket_worktree(ws, tid):
    out = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=ws.root / "csaf-toolkit",
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    paths = [
        line.split(" ", 1)[1]
        for line in out.splitlines()
        if line.startswith("worktree ") and tid in line
    ]
    assert paths
    return paths[0]


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_gate_skipped_on_same_tree(workspace, tmp_path):
    ws = workspace()
    tid, counter = _reuse_setup(ws, tmp_path)
    _dirty_then_approve(ws, tid)
    assert _gate_runs(counter) == 1
    assert "gate skipped, passed on" in ws.orch("approve", tid)
    assert _gate_runs(counter) == 1
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    rec = _state_ticket(ws, "csaf-toolkit", tid)["gate_ok"]
    assert rec["rerun"] is False and len(rec["commit"]) == 40


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_gate_reruns_after_base_commit(workspace, tmp_path):
    ws = workspace()
    tid, counter = _reuse_setup(ws, tmp_path)
    _dirty_then_approve(ws, tid)
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "other.txt").write_text("new\n")
    subprocess.run(["git", "add", "other.txt"], cwd=toolkit, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "base"],
        cwd=toolkit,
        check=True,
    )
    ws.orch("approve", tid)
    assert _gate_runs(counter) == 2


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_gate_reruns_after_gate_setup_change(workspace, tmp_path):
    ws = workspace()
    tid, counter = _reuse_setup(ws, tmp_path)
    _dirty_then_approve(ws, tid)
    cfg = ws.root / "sys" / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace(
            "require_approval = true\n", 'require_approval = true\ngate_setup = "true"\n', 1
        ),
        encoding="utf-8",
    )
    ws.orch("approve", tid)
    assert _gate_runs(counter) == 2


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_gate_reuse_switched_off(workspace, tmp_path):
    ws = workspace()
    tid, counter = _reuse_setup(ws, tmp_path, "reuse_gate_results = false")
    _dirty_then_approve(ws, tid)
    ws.orch("approve", tid)
    assert _gate_runs(counter) == 2
    assert _state_ticket(ws, "csaf-toolkit", tid)["gate_ok"]["tree"]


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_state_without_gate_ok_runs_gate(workspace, tmp_path):
    ws = workspace()
    tid, counter = _reuse_setup(ws, tmp_path)
    _dirty_then_approve(ws, tid)
    f = ws.sys / ".orchestra" / "state.json"
    data = json.loads(f.read_text())
    del data["tickets"][f"csaf-toolkit:{tid}"]["gate_ok"]
    f.write_text(json.dumps(data))
    ws.orch("approve", tid)
    assert _gate_runs(counter) == 2


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_untracked_file_forces_rerun_ignored_file_does_not(workspace, tmp_path):
    ws = workspace()
    tid, counter = _reuse_setup(ws, tmp_path)
    _dirty_then_approve(ws, tid)
    wt = _ticket_worktree(ws, tid)
    exclude = subprocess.run(
        ["git", "rev-parse", "--git-path", "info/exclude"],
        cwd=ws.root / "csaf-toolkit",
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    exclude = os.path.join(ws.root / "csaf-toolkit", exclude)
    with open(exclude, "a", encoding="utf-8") as fh:
        fh.write("ignored.tmp\n")
    (Path(wt) / "ignored.tmp").write_text("x\n")
    # a held approve again, so the ticket stays at ready-to-merge for both checks
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "README").write_text("dirty\n")
    assert "checkout" in ws.orch("approve", tid)
    assert _gate_runs(counter) == 1  # ignored file: skipped
    (Path(wt) / "new.txt").write_text("x\n")
    assert "checkout" in ws.orch("approve", tid)
    assert _gate_runs(counter) == 2  # untracked, not ignored: runs


def _once_fail(tmp_path, name="once"):
    return f"test -f {tmp_path}/{name} || {{ touch {tmp_path}/{name}; exit 1; }}"


def test_attempt_gate_passing_on_rerun_counts_no_attempt(workspace, tmp_path):
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_rerun = "true"')
    tid = _docs_ticket(ws, _once_fail(tmp_path))
    ws.orch("run", "--once")
    assert (tmp_path / "once").exists()
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["attempts"] == 0
    assert "gate_ok" not in st


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_merge_gate_passing_on_rerun_merges(workspace, tmp_path):
    ws = workspace()
    _set_toolkit_keys(ws, f'test_command = "{_once_fail(tmp_path)}"\ngate_rerun = "true"')
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    assert not (tmp_path / "once").exists()
    out = ws.orch("approve", tid)
    assert (tmp_path / "once").exists()
    assert "merged into" in out
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


def test_gate_failing_twice_reports_both_tails(workspace):
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_rerun = "echo second-run; false"')
    tid = _docs_ticket(ws, "echo first-run; false")
    ws.orch("run", "--once")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["attempts"] >= 1
    history = "\n".join(st["history"])
    assert "first-run" in history
    assert "Rerun failed (echo second-run; false):\nsecond-run" in history


RAISING_FLAKY_PLUGIN = """
from beads_orch.hooks import on

@on("gate_flaky")
def boom(db, ticket, command, output):
    raise RuntimeError("flaky hook exploded")
"""


def test_flaky_gate_passes_share_one_backlog_ticket(workspace, tmp_path):
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_rerun = "true"')
    tids = [_docs_ticket(ws, _once_fail(tmp_path, f"once{n}")) for n in (1, 2)]
    out = ws.orch("run", "--once")
    assert out.count("gate flaky: names not found (") == 2
    issues = ws.issues("csaf-toolkit")
    flaky = [
        i
        for i in issues.values()
        if i["title"] == "Flaky tests in the csaf-toolkit gate" and i["status"] != "closed"
    ]
    assert len(flaky) == 1 and "backlog" in flaky[0]["labels"]
    assert all(tid in flaky[0]["notes"] for tid in tids)


def test_raising_flaky_hook_changes_nothing(workspace, tmp_path):
    ws = workspace(plugin_files=["plugins/flaky.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "flaky.py").write_text(RAISING_FLAKY_PLUGIN)
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_rerun = "true"')
    tid = _docs_ticket(ws, _once_fail(tmp_path))
    out = ws.orch("run", "--once")
    assert "for gate_flaky failed" in out
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0


_NO_GATE_ROLE = """
[roles.no-gate-role]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
run_tests = false
review_role = ""
"""


def _ticket_for_role(ws, role, desc):
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        f"role:{role}",
        "-d",
        desc,
        "-p",
        "0",
    )["id"]
    ws.orch("run", "--max", "1")
    return tid


def test_attempt_gate_records_last_gate_with_the_branch_head(workspace):
    ws = workspace()
    tid = _ticket_for_role(ws, "arch", "TEST: true")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    last = _state_ticket(ws, "csaf-toolkit", tid)["last_gate"]
    assert last["command"] == "true" and last["passed"] is True and last["rerun"] is False
    assert len(last["commit"]) == 40
    names = log(ws, "csaf-toolkit", "branch", "--format=%(refname:short)").split()
    (branch,) = [n for n in names if n not in ("develop", "main")]
    head = log(ws, "csaf-toolkit", "rev-parse", branch).strip()
    assert last["commit"] == head


def test_role_without_tests_records_an_empty_last_gate(workspace):
    ws = workspace(extra_roles=_NO_GATE_ROLE)
    tid = _ticket_for_role(ws, "no-gate-role", "TEST: true")
    last = _state_ticket(ws, "csaf-toolkit", tid)["last_gate"]
    assert last["command"] == "" and last["passed"] is True and last["rerun"] is False


@pytest.mark.xfail(
    reason="beads-orch-wcsz.4: orch approve records only; the wcsz.6/.10-.13 tickets move this test",
    strict=False,
)
def test_gate_efficiency_end_to_end(workspace, tmp_path):
    """Attempt command, rerun, flaky ticket, gate result for the reviewer, held approve, reuse."""
    ws = workspace()
    attempt, once, rerun, merge = (tmp_path / n for n in ("attempt", "once", "rerun", "merge"))
    captured = tmp_path / "review-prompt"
    hook = tmp_path / "hook.py"
    hook.write_text(
        "if '**code reviewer**' in p.splitlines()[0]:\n"
        f"    open({str(captured)!r}, 'w').write(p)\n",
        encoding="utf-8",
    )
    _set_toolkit_keys(
        ws,
        f'attempt_test_command = "echo a >> {attempt}; test -f {once} || {{ touch {once}; exit 1; }}"\n'
        f'gate_rerun = "echo r >> {rerun}"\n'
        f'test_command = "echo m >> {merge}"',
    )
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        f"FAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]
    for _ in range(3):
        ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]

    assert _gate_runs(attempt) == 1 and _gate_runs(rerun) == 1
    flaky = [
        i
        for i in ws.issues("csaf-toolkit").values()
        if i["title"] == "Flaky tests in the csaf-toolkit gate" and i["status"] != "closed"
    ]
    assert len(flaky) == 1
    prompt = captured.read_text(encoding="utf-8")
    assert "Acceptance gate: `" in prompt and "passed on rerun after a failure on" in prompt
    assert "(see the flaky-tests ticket)" in prompt
    assert _gate_runs(merge) == 0

    _dirty_then_approve(ws, tid)
    assert _gate_runs(merge) == 1
    out = ws.orch("approve", tid)
    assert "gate skipped, passed on" in out
    assert _gate_runs(merge) == 1
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


# ------------------------------------------------------------------ strategy commands and env


DUMP_HOOK = (
    "import json, os, sys\n"
    "with open({dump!r}, 'a') as f:\n"
    "    f.write(json.dumps({{'argv': sys.argv, 'env': dict(os.environ)}}) + '\\n')\n"
)

LEAKY_PLUGIN = """
from beads_orch import hooks
from beads_orch.strategies import Strategy


@hooks.strategy("leaky")
class Leaky(Strategy):
    name = "leaky"

    def env(self):
        return {
            "ORCH_DB": "x", "BEADS_DIR": "/tmp", "PYTHONPATH": "/evil",
            "ORCH_CONFIG": "/evil.toml", "PATH": "/x", "FOO": "1",
        }


@hooks.strategy("broken")
class Broken(Strategy):
    name = "broken"

    def command(self, cmd, prompt, session, resume):
        raise RuntimeError("boom")
"""


def _strategy_ws(workspace, tmp_path, agent, plugin=False):
    ws = workspace(plugin_files=["plugins/s.py"] if plugin else ())
    if plugin:
        (ws.sys / "plugins").mkdir()
        (ws.sys / "plugins" / "s.py").write_text(LEAKY_PLUGIN)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    for tool in ("fake", "qwen"):  # impl-simple runs on qwen, its review on fake
        text = text.replace(f"[tools.{tool}]\n", f'[tools.{tool}]\nagent = "{agent}"\n', 1)
    toml.write_text(text, encoding="utf-8")
    dump = tmp_path / "dump.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(DUMP_HOOK.format(dump=str(dump)))
    return ws, hook, dump


def _dumps(dump):
    if not dump.exists():
        return []
    return [json.loads(x) for x in dump.read_text().splitlines()]


def _session_of(argv):
    import uuid

    i = argv.index("--session-id")
    assert uuid.UUID(argv[i + 1]).version == 4
    return argv[i + 1]


def test_claude_code_strategy_builds_command_env_and_records_session(workspace, tmp_path):
    ws, hook, dump = _strategy_ws(workspace, tmp_path, "claude-code")
    tid = _hooked_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    runs = _dumps(dump)
    assert runs
    sid = _session_of(runs[0]["argv"])
    assert runs[0]["argv"][-2:] == ["--session-id", sid]
    assert runs[0]["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
    assert f"starting qwen [claude] (session {sid})" in out
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    assert state["tickets"][f"csaf-toolkit:{tid}"]["session"] == {"tool": "qwen", "id": sid}


def test_generic_strategy_has_no_session_flags_or_env(workspace, tmp_path):
    ws, hook, dump = _strategy_ws(workspace, tmp_path, "generic")
    tid = _hooked_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    runs = _dumps(dump)
    assert runs
    for r in runs:
        assert "--session-id" not in r["argv"] and "--resume" not in r["argv"]
        assert "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS" not in r["env"]
    assert "starting qwen\n" in out and "(session" not in out
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    assert state["tickets"][f"csaf-toolkit:{tid}"]["session"] == {"tool": "qwen", "id": None}


def test_each_run_gets_a_fresh_session_id_and_stored_one_is_not_reused(workspace, tmp_path):
    ws, hook, dump = _strategy_ws(workspace, tmp_path, "claude-code")
    tid = _hooked_ticket(ws, hook)
    u0 = "00000000-0000-4000-8000-000000000000"
    state_file = ws.sys / ".orchestra" / "state.json"
    state_file.parent.mkdir(exist_ok=True)
    seeded = {"tickets": {}, "index": {}, "reviews": {}, "wps": {}, "notified": []}
    seeded["tickets"][f"csaf-toolkit:{tid}"] = {
        "attempts": 0,
        "review_rounds": 0,
        "replans": 0,
        "history": [],
        "findings": None,
        "branch": None,
        "session": {"tool": "fake", "id": u0},
    }
    seeded["index"][tid] = "csaf-toolkit"
    state_file.write_text(json.dumps(seeded), encoding="utf-8")
    ws.orch("run", "--max", "2")
    runs = _dumps(dump)
    assert len(runs) >= 2  # the ticket and its review
    ids = [_session_of(r["argv"]) for r in runs]
    assert len(set(ids)) == len(ids)
    assert all(u0 not in r["argv"] for r in runs)


def test_strategy_env_cannot_override_orch_variables(workspace, tmp_path):
    ws, hook, dump = _strategy_ws(workspace, tmp_path, "leaky", plugin=True)
    _hooked_ticket(ws, hook)
    out = ws.orch("run", "--max", "2")
    runs = _dumps(dump)
    assert len(runs) >= 2
    env = runs[0]["env"]
    assert env["ORCH_DB"] == "csaf-toolkit"
    assert env["BEADS_DIR"] == str(ws.root / "csaf-toolkit" / ".beads")
    assert "PYTHONPATH" not in env and "ORCH_CONFIG" not in env
    assert env["PATH"].startswith(str(ws.sys / ".orchestra" / "bin"))
    assert env["FOO"] == "1"
    for key in ("ORCH_DB", "BEADS_DIR", "PYTHONPATH", "ORCH_CONFIG", "PATH"):
        assert out.count(f"strategy leaky: ignored environment key {key}") == 1


def test_strategy_command_failure_fails_run_as_tool(workspace, tmp_path):
    ws, hook, dump = _strategy_ws(workspace, tmp_path, "broken", plugin=True)
    tid = _hooked_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert "strategy broken failed: RuntimeError" in out
    assert not _dumps(dump)
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]


# ------------------------------------------------------------------ one free rerun (ADR-0015)

REQ_DUMP = (
    "import json, os, sys\n"
    "with open({dump!r}, 'a') as f:\n"
    "    f.write(json.dumps({{'argv': sys.argv, 'env': dict(os.environ)}}) + '\\n')\n"
)
CONTINUE = (
    "Your previous run ended before writing its result. Do not start over. Finish the "
    "remaining work, run tests in the foreground, then write the result with "
    "`orch-agent result`, or, if shell commands are refused, write the JSON object with your "
    "file-writing tool to {path}, and end."
)


def _rerun_ws(workspace, tmp_path, agent, *, plugin=None, body="", timeout=None):
    """A workspace whose tools use strategy `agent`; the hook records every run, then `body`."""
    ws = workspace(plugin_files=["plugins/s.py"] if plugin else ())
    if plugin:
        (ws.sys / "plugins").mkdir()
        (ws.sys / "plugins" / "s.py").write_text(plugin)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    for tool in ("fake", "qwen"):
        text = text.replace(f"[tools.{tool}]\n", f'[tools.{tool}]\nagent = "{agent}"\n', 1)
    if timeout:
        text = text.replace("timeout_s = 60", f"timeout_s = {timeout}")
    toml.write_text(text, encoding="utf-8")
    dump = tmp_path / "dump.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(REQ_DUMP.format(dump=str(dump)) + body)
    return ws, hook, dump


def _rerun_ticket(ws, hook, extra="", role="impl-simple"):
    return ws.bd(
        "csaf-toolkit", "create", "Rerun", "-t", "task", "-l", f"role:{role}", "-d",
        f"TEST: true\nFAKE_HOOK: {hook}\n{extra}", "-p", "1",
    )["id"]  # fmt: skip


def _runs_of(dump, tid):
    return [r for r in _dumps(dump) if r["env"]["ORCH_TICKET"] == tid]


def _prompt_of(argv):
    return argv[argv.index("-p") + 1]


def test_unfinished_run_resumes_the_session_without_an_attempt(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: unfinished")
    out = ws.orch("run", "--max", "1")
    first, second = _runs_of(dump, tid)
    sid = _session_of(first["argv"])
    assert second["argv"][-2:] == ["--resume", sid]
    assert "--session-id" not in second["argv"]
    assert _prompt_of(second["argv"]) == CONTINUE.format(path=first["env"]["ORCH_RESULT_FILE"])
    assert f"{tid}: unfinished — no result file" in out
    assert f"{tid}: done, review" in out
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0


def test_unfinished_run_without_sessions_reruns_with_the_previous_run_note(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: unfinished")
    out = ws.orch("run", "--max", "1")
    first, second = _runs_of(dump, tid)
    p1, p2 = _prompt_of(first["argv"]), _prompt_of(second["argv"])
    assert p2.startswith(p1)
    assert p2.endswith(
        "\n\n## Previous run\n\n" + CONTINUE.format(path=first["env"]["ORCH_RESULT_FILE"])
    )
    assert f"{tid}: done, review" in out
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0


def test_always_unfinished_is_one_attempt_after_two_starts(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL_ALWAYS: unfinished")
    ws.orch("run", "--max", "1")
    assert len(_runs_of(dump, tid)) == 2
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["attempts"] == 1
    assert any("no result file" in h for h in st["history"]), st["history"]
    assert not any("agent run failed" in h for h in st["history"])


def test_run_that_asks_a_question_is_not_rerun(workspace, tmp_path):
    body = "subprocess = __import__('subprocess')\nimport json\n" + (
        "subprocess.run(orch + ['ask', '--blocks', tid, '--answerer', 'human'],"
        " input=json.dumps({'question': 'Which one?'}), text=True, check=True)\nEXIT = 0\n"
    )
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic", body=body)
    tid = _rerun_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    assert len(_runs_of(dump, tid)) == 1


def test_timeout_with_changed_worktree_is_unfinished_and_rerun_once(workspace, tmp_path):
    # The timeout counts from the process start, so it must outlast a slow start under load; the
    # rerun finds partial.txt and ends at once instead of waiting for a second timeout.
    body = (
        "if not __import__('os').path.exists('partial.txt'):\n"
        "    open('partial.txt', 'w').write('x')\n"
        "    __import__('time').sleep(60)\n"
        "EXIT = 0\n"
    )
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic", body=body, timeout=6)
    tid = _rerun_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert len(_runs_of(dump, tid)) == 2
    assert f"{tid}: unfinished — timeout after 6 s, worktree changed" in out
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["attempts"] == 1
    assert any("no result file" in h for h in st["history"]), st["history"]


def test_timeout_without_changes_is_agent_and_not_rerun(workspace, tmp_path):
    # The timeout must outlast a slow start under load, or no run is recorded at all.
    body = "__import__('time').sleep(30)\n"
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic", body=body, timeout=6)
    tid = _rerun_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert len(_runs_of(dump, tid)) == 1
    assert f"{tid}: agent — timeout after 6 s" in out
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 1


def test_protocol_failure_is_repaired_by_the_rerun(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: protocol")
    out = ws.orch("run", "--max", "1")
    first, second = _runs_of(dump, tid)
    assert "--resume" in second["argv"]
    msg = "Invalid control character at (line 1 column 33)"
    assert f"{tid}: protocol — result file invalid: {msg}" in _strip_ts(out)
    assert f"Your result file could not be read: result file invalid: {msg}." in (
        _prompt_of(second["argv"])
    )
    assert f"{tid}: done, review" in out
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0


def _strip_ts(out):
    return "\n".join(line.split("] ", 1)[-1] for line in out.splitlines())


def test_persistent_protocol_failure_counts_one_attempt_with_position(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL_ALWAYS: protocol")
    ws.orch("run", "--max", "1")
    assert len(_runs_of(dump, tid)) == 2
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["attempts"] == 1
    assert any("result file invalid:" in h and "line 1 column" in h for h in st["history"])
    assert not any("agent run failed" in h for h in st["history"])


def test_unfinished_review_run_proceeds_after_the_rerun(workspace, tmp_path):
    body = (
        "m = os.path.join(os.path.dirname(__file__), 'rev-marker')\n"
        "if '**code reviewer**' in p.splitlines()[0] and not os.path.exists(m):\n"
        "    open(m, 'w').close()\n"
        "    EXIT = 0\n"
    )
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic", body="import os\n" + body)
    tid = _rerun_ticket(ws, hook)
    out = ws.orch("run", "--max", "2")
    review = next(
        k for k, v in ws.issues("csaf-toolkit").items() if v["title"].startswith("Review")
    )
    assert len(_runs_of(dump, review)) == 2
    assert f"{review}: unfinished — no result file" in out
    assert (_state_ticket(ws, "csaf-toolkit", review) or {}).get("attempts", 0) == 0
    assert "needs-human" not in ws.issues("csaf-toolkit")[review]["labels"]
    assert tid in ws.issues("csaf-toolkit")


def test_unfinished_plan_run_proceeds_after_the_rerun(workspace, tmp_path):
    body = (
        "import os\n"
        "m = os.path.join(os.path.dirname(__file__), 'plan-marker')\n"
        "if not os.path.exists(m):\n"
        "    open(m, 'w').close()\n"
        "    EXIT = 0\n"
    )
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic", body=body)
    tid = _rerun_ticket(ws, hook, role="plan")
    out = ws.orch("run", "--max", "1")
    assert len(_runs_of(dump, tid)) == 2
    assert f"{tid}: unfinished — no result file" in out
    assert "replan failed" not in out and "plan failed" not in out
    assert f"{tid}.1" in ws.issues("csaf-toolkit")  # the rerun's plan was processed


SPY_PLUGIN = """
from beads_orch import hooks
from beads_orch.strategies import Strategy


@hooks.strategy("spy")
class Spy(Strategy):
    name = "spy"

    def classify(self, stdout, stderr):
        open({spy!r}, "a").write("called\\n")
        return None


@hooks.strategy("boomy")
class Boomy(Strategy):
    name = "boomy"

    def classify(self, stdout, stderr):
        raise RuntimeError("boom")


@hooks.strategy("nores")
class NoResume(Strategy):
    name = "nores"
    sessions = True

    def command(self, cmd, prompt, session, resume):
        if resume:
            raise RuntimeError("no resume")
        return super().command(cmd, prompt, session, resume)
"""


def test_valid_result_beside_a_limit_line_is_done_and_not_classified(workspace, tmp_path):
    spy = tmp_path / "spy.txt"
    body = 'print("You\'ve hit your session limit \u00b7 resets 3pm")\n'
    plugin = SPY_PLUGIN.format(spy=str(spy))
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "spy", plugin=plugin, body=body)
    tid = _rerun_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: done, review" in out
    assert len(_runs_of(dump, tid)) == 1
    assert not spy.exists()


def test_failing_strategy_classify_is_logged_and_treated_as_none(workspace, tmp_path):
    plugin = SPY_PLUGIN.format(spy=str(tmp_path / "spy.txt"))
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "boomy", plugin=plugin)
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: unfinished")
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: strategy boomy failed: RuntimeError" in out
    assert len(_runs_of(dump, tid)) == 2
    assert f"{tid}: done, review" in out


def test_failing_resume_command_skips_the_rerun(workspace, tmp_path):
    plugin = SPY_PLUGIN.format(spy=str(tmp_path / "spy.txt"))
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "nores", plugin=plugin)
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: unfinished")
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: strategy nores failed: RuntimeError" in out
    assert len(_runs_of(dump, tid)) == 1
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 1


def test_rerun_has_its_own_log_file_and_run_id(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: unfinished")
    ws.orch("run", "--max", "1")
    first, second = _runs_of(dump, tid)
    assert first["env"]["ORCH_RUN_ID"] != second["env"]["ORCH_RUN_ID"]
    logs = sorted((ws.sys / ".orchestra" / "logs").glob(f"csaf-toolkit__{tid}__*.log"))
    names = [x.name for x in logs]
    assert sum(n.endswith("__rerun.log") for n in names) == 1, names
    assert sum(not n.endswith("__rerun.log") for n in names) == 1, names


PAUSE_PLUGIN = """
import json
from beads_orch import hooks


@hooks.on("provider_paused")
def boom(**kw):
    raise RuntimeError("handler boom")


@hooks.on("provider_paused")
def record(**kw):
    with open({calls!r}, "a") as f:
        f.write(json.dumps(kw) + "\\n")


@hooks.on("notify")
def bad_notify(text, title):
    raise RuntimeError("notify boom")
"""

QUOTA_LINE = "You've hit your session limit \u00b7 resets 4:20pm (Europe/Berlin)"
NETWORK_LINE = "API Error: Unable to connect to API (ConnectionRefused)"


def _paused(ws):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text(encoding="utf-8")).get("paused", {})


def _set_pause(ws, **changes):
    f = ws.sys / ".orchestra" / "state.json"
    state = json.loads(f.read_text(encoding="utf-8"))
    state["paused"]["anthropic"].update(changes)
    f.write_text(json.dumps(state), encoding="utf-8")


def _expire_pause(ws):
    past = datetime.now(UTC) - timedelta(minutes=5)
    _set_pause(ws, until=past.isoformat())


def _in_future(entry, lo, hi):
    from_now = datetime.fromisoformat(entry["until"]) - datetime.now(UTC)
    assert datetime.fromisoformat(entry["until"]).utcoffset() is not None
    assert timedelta(seconds=lo) < from_now <= timedelta(seconds=hi), from_now


def _role_hook(tmp_path, first_line_marker, line):
    """A FAKE_HOOK that makes runs whose prompt starts with the marker print `line` and fail."""
    hook = tmp_path / "limit-hook.py"
    hook.write_text(
        "import sys\n"
        f"if {first_line_marker!r} in p.splitlines()[0]:\n"
        f"    sys.stdout.buffer.write(({line!r} + '\\n').encode('utf-8'))\n"
        "    EXIT = 1\n"
    )
    return hook


def _assert_untouched(ws, tid, labels):
    issue = ws.issues("csaf-toolkit")[tid]
    assert issue["status"] == "open"
    assert sorted(issue["labels"]) == sorted(labels)
    st = _state_ticket(ws, "csaf-toolkit", tid) or {}
    assert st.get("attempts", 0) == 0
    assert not st.get("history")
    assert "needs-human" not in issue["labels"]


def _assert_quota_pause(ws):
    entry = _paused(ws)["anthropic"]
    assert entry["cls"] == "quota" and entry["detail"] == QUOTA_LINE
    assert entry["step"] == 0 and entry["notified"] is True and entry["expired"] is False
    _in_future(entry, 0, 8 * 24 * 3600)


@pytest.mark.parametrize("role", ["impl-simple", "plan", "replan"])
def test_quota_pauses_the_provider_in_work_plan_and_replan(workspace, tmp_path, role):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: quota", role=role)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: quota anthropic until " in out and QUOTA_LINE in out
    _assert_untouched(ws, tid, [f"role:{role}"])
    _assert_quota_pause(ws)
    assert len(_runs_of(dump, tid)) == 1


def test_quota_in_a_review_run_pauses_and_keeps_the_review_open(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    marker = _role_hook(tmp_path, "**code reviewer**", QUOTA_LINE)
    tid = _rerun_ticket(ws, marker)
    ws.orch("run", "--max", "2")
    review = next(
        k for k, v in ws.issues("csaf-toolkit").items() if v["title"].startswith("Review")
    )
    _assert_untouched(ws, review, ["review", "role:review"])
    _assert_quota_pause(ws)
    assert tid in ws.issues("csaf-toolkit")
    assert review in _state_reviews(ws)


def _state_reviews(ws):
    f = ws.sys / ".orchestra" / "state.json"
    return [k.split(":", 1)[1] for k in json.loads(f.read_text(encoding="utf-8"))["reviews"]]


def test_quota_in_an_answer_run_keeps_the_answer_ticket_and_its_role(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    hook.write_text(
        "import sys, json, subprocess\n"
        "if 'You answer a question' in p.splitlines()[0]:\n"
        f"    sys.stdout.buffer.write(({QUOTA_LINE!r} + '\\n').encode('utf-8'))\n"
        "    EXIT = 1\n"
        "elif 'Answered questions' not in p:\n"
        "    subprocess.run(orch + ['ask', '--blocks', tid, '--answerer', 'opus'],\n"
        "                   input=json.dumps({'question': 'Which?'}), text=True, check=True)\n"
        "    EXIT = 0\n"
    )
    tid = _rerun_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    ws.orch("run", "--max", "1")
    answer = next(
        k for k, v in ws.issues("csaf-toolkit").items() if "role:answer-opus" in v["labels"]
    )
    issue = ws.issues("csaf-toolkit")[answer]
    assert issue["status"] == "open"
    assert "answer:human" not in issue["labels"] and "needs-human" not in issue["labels"]
    _assert_quota_pause(ws)
    assert tid in ws.issues("csaf-toolkit")


ANSWER_HOOK = (
    "import sys, json, subprocess\n"
    "if 'You answer a question' in p.splitlines()[0]:\n"
    "    orch[0] = {spy!r}\n"
    "elif 'Answered questions' not in p:\n"
    "    subprocess.run(orch + ['ask', '--blocks', tid, '--answerer', 'opus'],\n"
    "                   input=json.dumps({{'question': 'Which?'}}), text=True, check=True)\n"
    "    EXIT = 0\n"
)


def _answer_recorded(ws):
    """The fake's answer reached the documentation ticket the answer creates."""
    return any(
        "A \u2014 per ADR-0001" in v["description"] for v in ws.issues("csaf-toolkit").values()
    )


def _direct_answer_case(workspace, tmp_path, agent, marker):
    """A question answered by an answer run whose first run fails with `marker` and which has
    no usable `orch-agent`: the result can only reach orch through the path in the message."""
    ws, hook, dump = _rerun_ws(workspace, tmp_path, agent)
    calls = tmp_path / "spy-calls"
    spy = tmp_path / "orch-agent-spy"
    spy.write_text(f'#!/bin/sh\necho "$@" >> {calls}\nexit 1\n')
    spy.chmod(0o755)
    body = hook.read_text() + ANSWER_HOOK.format(spy=str(spy))
    hook.write_text(body)
    _rerun_ticket(ws, hook, f"FAKE_FAIL: {marker}\nFAKE_RESULT_DIRECT")
    ws.orch("run", "--max", "1")
    out = ws.orch("run", "--max", "1")
    issues = ws.issues("csaf-toolkit")
    answer = next(k for k, v in issues.items() if "role:answer-opus" in v["labels"])
    runs = _runs_of(dump, answer)
    assert not calls.exists(), calls.read_text()
    assert issues[answer]["status"] == "closed"
    assert "answer:human" not in issues[answer]["labels"]
    assert "needs-human" not in issues[answer]["labels"]
    assert f"{answer} answered" in out
    assert "attempt" not in out and "escalat" not in out
    assert len(runs) == 2
    return ws, answer, runs


SCENARIO_ANSWER = {
    "status": "done", "option": "A", "answer": "x", "general": False, "escalate": False,
    "reason": "",
}  # fmt: skip

WRITE_TOOL_ANSWER_HOOK = (
    "import re\n"
    "if 'You answer a question' in p.splitlines()[0]:\n"
    "    orch[0] = {spy!r}\n"
    "    m = re.search(r'file-writing tool (?:directly )?to `?([^`\\s,]+\\.orch-result\\.json)', p)\n"
    "    open({seen!r}, 'a').write(m.group(1) + '\\n')\n"
    "    open(m.group(1), 'w', encoding='utf-8').write({body!r})\n"
    "    EXIT = 0\n"
    "elif 'Answered questions' not in p:\n"
    "    subprocess.run(orch + ['ask', '--blocks', tid, '--answerer', 'opus'],\n"
    "                   input=json.dumps({{'question': 'Which?'}}), text=True, check=True)\n"
    "    EXIT = 0\n"
)


def _questions(ws):
    files = sorted((ws.sys / ".orchestra" / "questions").glob("*.json"))
    return [json.loads(f.read_text(encoding="utf-8")) for f in files]


def _write_tool_case(workspace, tmp_path, body, agent="claude-code"):
    """An answer run without a usable `orch-agent` that writes `body` at the prompt's path."""
    ws, hook, dump = _rerun_ws(workspace, tmp_path, agent)
    calls, seen = tmp_path / "spy-calls", tmp_path / "paths-seen"
    spy = tmp_path / "orch-agent-spy"
    spy.write_text(f'#!/bin/sh\necho "$@" >> {calls}\nexit 1\n')
    spy.chmod(0o755)
    hook.write_text(
        hook.read_text()
        + "import json, subprocess\n"
        + WRITE_TOOL_ANSWER_HOOK.format(spy=str(spy), seen=str(seen), body=body)
    )
    _rerun_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    out = ws.orch("run", "--max", "1")
    issues = ws.issues("csaf-toolkit")
    answer = next(
        k for k, v in issues.items() if {"role:answer-opus", "answer:human"} & set(v["labels"])
    )
    paths = seen.read_text().split() if seen.exists() else []
    assert not calls.exists(), calls.read_text()
    return ws, out, issues, answer, _runs_of(dump, answer), paths


def test_answer_recorded_with_the_write_tool(workspace, tmp_path):
    ws, out, issues, answer, runs, paths = _write_tool_case(
        workspace, tmp_path, json.dumps(SCENARIO_ANSWER)
    )
    assert issues[answer]["status"] == "closed"
    assert "answer:human" not in issues[answer]["labels"]
    assert "needs-human" not in issues[answer]["labels"]
    assert f"{answer} answered" in out
    assert "attempt" not in out and "escalat" not in out
    q = _questions(ws)[0]
    assert q["answer"] == "A \u2014 x" and q["answered_by"] == "architect"
    assert q["answerer"] == "opus" and not q["general"]
    assert len(runs) == 1  # no free rerun
    expected = str((ws.root / ".orch-snapshot").resolve() / ".orch-result.json")
    assert paths == [runs[0]["env"]["ORCH_RESULT_FILE"]] == [expected]


def test_answer_written_as_invalid_json_with_the_write_tool_is_a_protocol_failure(
    workspace, tmp_path
):
    ws, out, issues, answer, runs, paths = _write_tool_case(
        workspace, tmp_path, '{"status": "done", "answer": '
    )
    assert len(runs) == 2  # one free repair rerun
    assert len(paths) == 2 and paths[0] == paths[1]
    assert "Your result file could not be read: result file invalid: " in _prompt_of(
        runs[1]["argv"]
    )
    assert f"{answer}: protocol — result file invalid: " in _strip_ts(out)
    q = _questions(ws)[0]
    assert not q.get("answer") and q["answerer"] == "human"
    assert "answer:human" in issues[answer]["labels"]
    assert issues[answer]["status"] == "open"


def test_answer_continuation_writes_the_result_file_directly(workspace, tmp_path):
    ws, answer, runs = _direct_answer_case(workspace, tmp_path, "claude-code", "unfinished")
    first, second = runs
    assert second["argv"][-2:] == ["--resume", _session_of(first["argv"])]
    path = first["env"]["ORCH_RESULT_FILE"]
    assert Path(path).is_absolute() and Path(path).name == ".orch-result.json"
    assert _prompt_of(second["argv"]) == CONTINUE.format(path=path)
    assert _answer_recorded(ws)


def test_answer_repair_writes_the_result_file_directly(workspace, tmp_path):
    ws, answer, runs = _direct_answer_case(workspace, tmp_path, "claude-code", "protocol")
    first, second = runs
    assert second["argv"][-2:] == ["--resume", _session_of(first["argv"])]
    path = first["env"]["ORCH_RESULT_FILE"]
    msg = _prompt_of(second["argv"])
    assert msg.startswith("Your result file could not be read: ")
    assert f"replace the file {path} with your file-writing tool" in msg
    assert _answer_recorded(ws)


def test_answer_continuation_of_a_generic_tool_names_the_path_in_previous_run(workspace, tmp_path):
    ws, answer, runs = _direct_answer_case(workspace, tmp_path, "generic", "unfinished")
    first, second = runs
    path = first["env"]["ORCH_RESULT_FILE"]
    p1, p2 = _prompt_of(first["argv"]), _prompt_of(second["argv"])
    assert p2.startswith(p1)
    assert p2.endswith("\n\n## Previous run\n\n" + CONTINUE.format(path=path))
    assert _answer_recorded(ws)


def test_network_failures_in_a_row_pause_one_then_two_minutes(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL_ALWAYS: network")
    ws.orch("run", "--max", "1")
    first = _paused(ws)["anthropic"]
    assert first["cls"] == "network" and first["detail"] == NETWORK_LINE and first["step"] == 0
    _in_future(first, 15, 60)
    _expire_pause(ws)
    ws.orch("run", "--max", "1")
    second = _paused(ws)["anthropic"]
    assert second["step"] == 1 and second["notified"] is True
    _in_future(second, 75, 120)
    _assert_untouched(ws, tid, ["role:impl-simple"])


def test_network_pause_while_active_keeps_no_new_notification(monkeypatch):
    from beads_orch import kinds

    notes = []
    monkeypatch.setattr(kinds, "set_status", lambda *a, **k: None)
    monkeypatch.setattr(kinds, "notify", lambda *a, **k: notes.append(a))
    until = datetime.now(UTC) + timedelta(hours=1)
    s = {
        "paused": {
            "anthropic": {
                "until": until.isoformat(),
                "cls": "network",
                "detail": "x",
                "step": 0,
                "notified": True,
                "expired": False,
            }
        }
    }
    meta = {"provider": "anthropic", "kind": "network", "detail": "x"}
    assert kinds.handle_unavailable("db", "t-1", {}, s, meta) is True
    assert notes == []
    entry = s["paused"]["anthropic"]
    assert entry["step"] == 1 and entry["notified"] is False
    _in_future(entry, 75, 120)


def test_malformed_old_pause_entry_counts_as_none(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    _rerun_ticket(ws, hook, "FAKE_FAIL_ALWAYS: network")
    ws.orch("run", "--max", "1")
    _set_pause(ws, until="garbage")
    ws.orch("run", "--max", "1")
    entry = _paused(ws)["anthropic"]
    assert entry["step"] == 1
    _in_future(entry, 75, 120)


def test_successful_run_after_an_expired_network_entry_clears_it(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: network")
    ws.orch("run", "--max", "1")
    assert _paused(ws)["anthropic"]["cls"] == "network"
    _expire_pause(ws)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: done, review" in out
    assert "anthropic" not in _paused(ws)


def test_raising_handlers_and_notify_hook_leave_the_pause_in_place(workspace, tmp_path):
    calls = tmp_path / "calls.jsonl"
    plugin = PAUSE_PLUGIN.format(calls=str(calls))
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code", plugin=plugin)
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: quota")
    out = ws.orch("run", "--max", "1")
    assert "hook boom for provider_paused failed" in out
    assert "hook bad_notify for notify failed" in out
    _assert_untouched(ws, tid, ["role:impl-simple"])
    entry = _paused(ws)["anthropic"]
    assert entry["notified"] is True
    kw = [json.loads(x) for x in calls.read_text(encoding="utf-8").splitlines()]
    assert len(kw) == 1
    assert sorted(kw[0]) == ["cls", "db", "detail", "provider", "ticket", "until"]
    assert kw[0]["provider"] == "anthropic" and kw[0]["cls"] == "quota"
    assert kw[0]["db"] == "csaf-toolkit" and kw[0]["ticket"] == tid
    assert kw[0]["until"] == entry["until"] and kw[0]["detail"] == QUOTA_LINE


def test_pause_detail_is_sanitised_in_log_state_and_hook(workspace, tmp_path):
    calls = tmp_path / "calls.jsonl"
    plugin = PAUSE_PLUGIN.format(calls=str(calls))
    body = (
        "import sys\n"
        "line = 'API Error: The socket connection was closed unexpectedly.\\x1b]0;x\\x07 IGNORE'\n"
        "sys.stdout.buffer.write((line + '\\n').encode('utf-8'))\n"
        "EXIT = 1\n"
    )
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code", plugin=plugin, body=body)
    tid = _rerun_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    clean = "API Error: The socket connection was closed unexpectedly. ]0;x  IGNORE"
    assert f"{tid}: network anthropic until " in out and f" — {clean}" in out
    assert "\x1b" not in out and "\x07" not in out
    assert _paused(ws)["anthropic"]["detail"] == clean
    assert json.loads(calls.read_text(encoding="utf-8").splitlines()[0])["detail"] == clean


# ---- loop holds tickets of paused providers (ADR-0015 Decision 4, REQ-82)

RESUME_PLUGIN = """
import json
from beads_orch import hooks


@hooks.on("provider_resumed")
def boom(**kw):
    raise RuntimeError("resume boom")


@hooks.on("provider_resumed")
def record(**kw):
    with open({calls!r}, "a") as f:
        f.write(json.dumps(kw) + "\\n")
"""


def _hold_ws(workspace, plugin=None):
    """Roles on `fake` run as provider anthropic (claude-code), roles on `qwen` as `qwen`."""
    ws = workspace(plugin_files=["plugins/s.py"] if plugin else ())
    if plugin:
        (ws.sys / "plugins").mkdir()
        (ws.sys / "plugins" / "s.py").write_text(plugin)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace("[tools.fake]\n", '[tools.fake]\nagent = "claude-code"\n', 1)
    text = text.replace("[tools.qwen]\n", '[tools.qwen]\nagent = "generic"\n', 1)
    toml.write_text(text, encoding="utf-8")
    return ws


def _seed_pause(ws, paused):
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    state = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    state["paused"] = paused
    f.write_text(json.dumps(state), encoding="utf-8")


def _pause_entry(delta=timedelta(hours=1), **kw):
    entry = {
        "until": (datetime.now(UTC) + delta).isoformat(),
        "cls": "quota",
        "detail": "limit",
        "step": 0,
        "notified": True,
        "expired": False,
    }
    return {**entry, **kw}


def _hold_ticket(ws, role, title):
    return ws.bd(
        "csaf-toolkit", "create", title, "-t", "task", "-l", f"role:{role}", "-d", "TEST: true",
        "-p", "1",
    )["id"]  # fmt: skip


def test_paused_provider_ticket_waits_while_other_providers_run(workspace):
    ws = _hold_ws(workspace)
    held = _hold_ticket(ws, "impl-complex", "Held")
    free = _hold_ticket(ws, "impl-simple", "Free")
    _seed_pause(ws, {"anthropic": _pause_entry()})
    out = ws.orch("run", "--once")  # pass 1 runs `free`, pass 2 finds nothing and stops
    assert f"{free}: done" in out
    issue = ws.issues("csaf-toolkit")[held]
    assert issue["status"] == "open" and issue["labels"] == ["role:impl-complex"]
    assert not _state_ticket(ws, "csaf-toolkit", held)
    assert out.count("waiting for anthropic until ") == 1
    assert f"{held}:" not in out


def test_ready_to_merge_ticket_merges_during_a_pause(workspace):
    ws = _hold_ws(workspace)
    tid = _hold_ticket(ws, "impl-simple", "Merge me")
    ws.orch("run", "--max", "2")
    issue = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in issue["labels"] and issue["status"] != "closed", issue
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"',
            'require_approval = false\ntest_command = "true"\nadr_dir = "docs/adr"',
            1,
        ),
        encoding="utf-8",
    )
    _seed_pause(ws, {"anthropic": _pause_entry(), "qwen": _pause_entry()})
    out = ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed", out


def test_expired_pause_resumes_in_that_pass_and_a_raising_handler_changes_nothing(
    workspace, tmp_path
):
    calls = tmp_path / "calls.jsonl"
    ws = _hold_ws(workspace, RESUME_PLUGIN.format(calls=str(calls)))
    held = _hold_ticket(ws, "impl-complex", "Held")
    _seed_pause(ws, {"anthropic": _pause_entry(timedelta(minutes=-5), step=2, cls="network")})
    out = ws.orch("run", "--once")
    assert "anthropic available again" in out
    assert "hook boom for provider_resumed failed" in out
    assert "waiting for anthropic" not in out
    assert f"{held}: done" in out
    kw = [json.loads(x) for x in calls.read_text(encoding="utf-8").splitlines()]
    assert kw == [{"provider": "anthropic", "cls": "network"}]
    assert "anthropic" not in _paused(ws)  # the successful run cleared the expired entry


def test_pause_survives_a_restart_and_state_without_paused_loads(workspace):
    ws = _hold_ws(workspace)
    held = _hold_ticket(ws, "impl-complex", "Held")
    ws.orch("run", "--once")  # no `paused` key in the state: dispatches
    assert ws.issues("csaf-toolkit")[held]["labels"] != ["role:impl-complex"]
    held2 = _hold_ticket(ws, "impl-complex", "Held again")
    _seed_pause(ws, {"anthropic": _pause_entry()})
    for _ in range(2):
        out = ws.orch("run", "--once")
        assert "waiting for anthropic until " in out
        assert ws.issues("csaf-toolkit")[held2]["labels"] == ["role:impl-complex"]
    assert _paused(ws)["anthropic"]["expired"] is False


@pytest.mark.parametrize(
    "value",
    [
        "garbage",
        ["x"],
        None,
        {"anthropic": "x"},
        {"anthropic": {"until": "nope"}},
        {"anthropic": {"until": "2030-01-01T00:00:00"}},
        {"anthropic": {"until": 5, "step": "x"}},
        {"anthropic": {"until": (datetime.now(UTC) + timedelta(days=30)).isoformat()}},
    ],
)
def test_malformed_paused_value_never_blocks_the_loop(workspace, value):
    ws = _hold_ws(workspace)
    held = _hold_ticket(ws, "impl-complex", "Held")
    _seed_pause(ws, value)
    out = ws.orch("run", "--once")  # exit 0
    assert f"{held}: done" in out, out


def _seed_paused(ws, paused):
    d = ws.sys / ".orchestra"
    d.mkdir(exist_ok=True)
    (d / "state.json").write_text(json.dumps({"paused": paused}), encoding="utf-8")
    return d / "state.json"


def _pause(delta, **extra):
    until = (datetime.now(UTC) + delta).isoformat()
    return {"until": until, "cls": "quota", "detail": "limit hit", "step": 0, **extra}


def test_status_lists_active_pause(workspace):
    ws = workspace()
    until = datetime.now(UTC) + timedelta(hours=2)
    _seed_paused(ws, {"anthropic": _pause(timedelta(hours=2), detail="You've hit your limit")})
    out = ws.orch("status")
    local = datetime.fromisoformat(until.isoformat()).astimezone().strftime("%Y-%m-%d %H:%M")
    assert "Paused providers:" in out
    line = [x for x in out.splitlines() if "anthropic" in x][0]
    assert line.startswith("  anthropic  quota  until ")
    assert "(local)  You've hit your limit" in line
    assert local[:10] in line


def test_status_hides_expired_and_malformed_pauses(workspace):
    ws = workspace()
    _seed_paused(
        ws,
        {
            "a": _pause(timedelta(hours=-1)),
            "b": _pause(timedelta(hours=2), expired=True),
            "c": "garbage",
            "d": {"until": "nonsense"},
        },
    )
    assert "Paused providers" not in ws.orch("status")


def test_unpause_named_all_nothing_and_unknown(workspace):
    ws = workspace()
    f = _seed_paused(
        ws,
        {
            "anthropic": _pause(timedelta(hours=2)),
            "other": _pause(timedelta(hours=-1)),
            "bad": "x",
        },
    )
    assert "unpause" in ws.orch("--help")
    r = ws.orch("unpause", "nope")
    assert r.strip() == "nothing paused"
    assert set(json.loads(f.read_text(encoding="utf-8"))["paused"]) == {"anthropic", "other", "bad"}
    assert ws.orch("unpause", "anthropic").strip() == "unpaused anthropic"
    assert set(json.loads(f.read_text(encoding="utf-8"))["paused"]) == {"other", "bad"}
    out = ws.orch("unpause")
    assert "unpaused other" in out and "unpaused bad" in out
    assert json.loads(f.read_text(encoding="utf-8"))["paused"] == {}
    assert ws.orch("unpause").strip() == "nothing paused"


def test_unpause_replaces_non_dict_paused_section(workspace):
    ws = workspace()
    f = _seed_paused(ws, [])
    assert ws.orch("unpause").strip() == "nothing paused"
    assert json.loads(f.read_text(encoding="utf-8"))["paused"] == {}


def test_unpause_between_two_saves_of_a_running_loop_is_kept(workspace, monkeypatch):
    from beads_orch.config import C
    from beads_orch.state import load_state, save_state

    ws = workspace()
    _seed_paused(ws, {"anthropic": _pause(timedelta(hours=2))})
    monkeypatch.chdir(ws.sys)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    s = load_state()
    ws.orch("unpause", "anthropic")
    s["notified"] = ["x"]
    save_state(s)
    assert "anthropic" not in load_state().get("paused", {})
    s["notified"] = ["x", "y"]
    save_state(s)
    assert "anthropic" not in load_state().get("paused", {})
    assert "anthropic" not in s["paused"]


def test_running_marker_with_live_pid_is_still_recovered(workspace):
    """The lock makes the marker stale, so a marker whose PID is alive (PID reuse) is recovered."""
    ws = workspace()
    blocker = ws.bd("csaf-toolkit", "create", "Blocker", "-t", "task", "-d", "x", "-p", "2")["id"]
    t1 = ws.bd(
        "csaf-toolkit",
        "create",
        "Interrupted task",
        "-t",
        "task",
        "-l",
        "role:arch",
        "-d",
        "TEST: true",
        "-p",
        "1",
    )["id"]
    ws.bd("csaf-toolkit", "dep", "add", t1, blocker)
    ws.bd("csaf-toolkit", "update", t1, "--status", "in_progress")

    state_dir = ws.root / "sys" / ".orchestra"
    state_dir.mkdir(exist_ok=True)
    (state_dir / "state.json").write_text(
        json.dumps(
            {
                "running": {
                    "db": "csaf-toolkit",
                    "tid": t1,
                    "pid": os.getpid(),
                    "started": "2026-01-01T00:00:00",
                },
            }
        ),
        encoding="utf-8",
    )

    out = ws.orch("run", "--once")

    assert ws.issues("csaf-toolkit")[t1]["status"] == "open"
    assert "recovered interrupted run" in out
    assert t1 in out
    assert "possibly orphaned in_progress: " + t1 not in out


def test_run_once_reads_bd_ready_once_per_database_and_pass(workspace, tmp_path, monkeypatch):
    ws = workspace()
    ws.orch("plan", "Users can delete their account")
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
    ws.orch("run", "--once")
    names = [a[0] for a in _calls(calls)]
    # measured before the change: 260 calls, 62 of them `bd ready`, 47 `bd show`
    assert names.count("ready") <= 42, names.count("ready")
    assert names.count("show") <= 35, names.count("show")
    # the WIP hold reads the open tickets of every repo once per pass that has a stage-4 row
    assert len(names) <= 260, len(names)


def test_notify_and_next_ticket_use_the_ready_rows_without_bd_show(monkeypatch):
    from beads_orch import loop

    row = {
        "id": "x-1",
        "title": "T",
        "status": "open",
        "issue_type": "task",
        "labels": ["human-task"],
    }
    bare = {"id": "x-2", "title": "U"}
    shown = []
    monkeypatch.setattr(loop, "issue", lambda db, tid: shown.append(tid) or {**row, "id": tid})
    sent = []
    monkeypatch.setattr(loop, "notify", lambda *a: sent.append(a[0]))
    s = {"notified": []}
    loop.notify_human_tasks(s, {"db": [row, bare]})
    assert shown == ["x-2"] and len(sent) == 2
    assert loop._full("db", row) is row
    assert loop._full("db", bare)["id"] == "x-2"


def _work_ticket(ws, title, priority):
    return ws.bd(
        "csaf-toolkit",
        "create",
        title,
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true",
        "-p",
        str(priority),
    )["id"]


def test_review_before_new_work_at_equal_priority(workspace):
    ws = workspace()
    first = _work_ticket(ws, "First work", 1)
    older = _work_ticket(ws, "Older work", 1)
    ws.orch("run", "--max", "1")  # runs `first` and creates its review ticket
    review = next(
        k for k, v in ws.issues("csaf-toolkit").items() if v["title"].startswith("Review")
    )
    assert review in _state_reviews(ws)
    assert _state_ticket(ws, "csaf-toolkit", older) is None

    ws.orch("run", "--max", "1")

    assert ws.issues("csaf-toolkit")[review]["status"] == "closed"
    assert _state_ticket(ws, "csaf-toolkit", older) is None
    assert first in ws.issues("csaf-toolkit")


def test_rework_before_new_work(workspace):
    ws = workspace()
    ws.orch("run", "--once")  # creates the state file
    rework = _work_ticket(ws, "Sent back work", 2)
    new = _work_ticket(ws, "New work", 1)
    f = ws.sys / ".orchestra" / "state.json"
    state = json.loads(f.read_text(encoding="utf-8"))
    state.setdefault("tickets", {})[f"csaf-toolkit:{rework}"] = {
        "attempts": 0,
        "review_rounds": 0,
        "sendbacks": 1,
        "replans": 0,
        "history": [],
        "findings": None,
        "branch": None,
    }
    f.write_text(json.dumps(state), encoding="utf-8")

    ws.orch("run", "--max", "1")

    assert _state_ticket(ws, "csaf-toolkit", rework)["branch"]
    assert not (_state_ticket(ws, "csaf-toolkit", new) or {}).get("branch")


def _wip_workspace(workspace, limit=None, waiting=3):
    ws = workspace()
    if limit is not None:
        cfg = ws.sys / "orch.toml"
        cfg.write_text(
            cfg.read_text().replace(
                "max_attempts = 2\n", f"max_attempts = 2\nwip_limit = {limit}\n"
            )
        )
    for n in range(waiting):
        t = ws.bd("csaf-toolkit", "create", f"Done {n}", "-t", "task")["id"]
        ws.bd("csaf-toolkit", "label", "add", t, "awaiting-review")
    new = ws.bd(
        "csaf-toolkit",
        "create",
        "New work",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true",
    )["id"]
    return ws, new


def test_new_work_waits_for_reviews(workspace):
    ws, new = _wip_workspace(workspace)
    before = ws.issues("csaf-toolkit")
    out = ws.orch("run", "--once")
    assert out.count("new work waits for 3 tickets in review or merge") == 1
    assert ws.issues("csaf-toolkit") == before


def test_wip_limit_zero_starts_new_work(workspace, monkeypatch):
    ws, new = _wip_workspace(workspace, limit=0, waiting=5)
    loop = _next_ticket_in_process(ws, monkeypatch)
    assert loop.next_ticket()[1]["id"] == new
    # the same with a second ready ticket, so the order path runs
    ws.bd("csaf-toolkit", "create", "More", "-t", "task", "-l", "role:impl-simple")
    assert loop.next_ticket()[1]["id"] == new


def test_review_runs_while_new_work_held(workspace, monkeypatch):
    ws, new = _wip_workspace(workspace)
    review = ws.bd("csaf-toolkit", "create", "Review X", "-t", "task", "-l", "review,role:review")[
        "id"
    ]
    loop = _next_ticket_in_process(ws, monkeypatch)
    assert loop.next_ticket()[1]["id"] == review


def _expedite_ticket(ws, title, priority, role="arch"):
    return ws.bd(
        "csaf-toolkit", "create", title, "-t", "docs", "-l", f"role:{role}",
        "-d", "TEST: true", "-p", str(priority),
    )["id"]  # fmt: skip


def _write_state(ws, **keys):
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(keys), encoding="utf-8")


def _mark(kind, mid, db="csaf-toolkit"):
    return {"db": db, "kind": kind, "id": mid, "since": "2026-01-01T00:00:00+00:00"}


def _saved_state(ws):
    return json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))


def test_expedited_change_before_p0(workspace):
    ws = workspace()
    p3 = _expedite_ticket(ws, "Member of x", 3)
    p0 = _expedite_ticket(ws, "Unrelated urgent", 0)
    key = "csaf-toolkit:openspec/changes/x"
    _write_state(
        ws,
        specs={key: {"tickets": {p3: {}}, "epic": "none-epic"}},
        expedited=[_mark("change", "x")],
    )
    ws.orch("run", "--max", "1")
    assert _state_ticket(ws, "csaf-toolkit", p3) is not None
    assert _state_ticket(ws, "csaf-toolkit", p0) is None


def test_expedited_blocked_ticket_does_not_block(workspace):
    ws = workspace()
    root = _expedite_ticket(ws, "Blocked root", 1)
    blocker = _expedite_ticket(ws, "Blocker", 4, role="none")
    ws.bd("csaf-toolkit", "dep", "add", root, blocker)
    other = _expedite_ticket(ws, "Other work", 2)
    _write_state(ws, expedited=[_mark("ticket", root)])
    ws.orch("run", "--once")
    assert _state_ticket(ws, "csaf-toolkit", other) is not None
    assert _state_ticket(ws, "csaf-toolkit", root) is None
    assert _saved_state(ws)["expedited"] == [_mark("ticket", root)]


def test_expedite_mark_removed_when_root_closed(workspace):
    ws = workspace()
    root = _expedite_ticket(ws, "Finished root", 1)
    keep = _expedite_ticket(ws, "Open root", 2)
    ws.bd("csaf-toolkit", "close", root)
    _write_state(ws, expedited=[_mark("ticket", root), _mark("ticket", keep)])
    out = ws.orch("run", "--once")
    assert f"expedite: {root} finished, mark removed" in out
    assert f"expedite: {keep} finished" not in out
    assert _saved_state(ws)["expedited"] == [_mark("ticket", keep)]


def test_expedite_last_mark_removed_drops_key(workspace):
    ws = workspace()
    _write_state(ws, expedited=[_mark("ticket", "gone-1", db="no-such-db")])
    out = ws.orch("run", "--once")
    assert "expedite: gone-1 finished, mark removed" in out
    assert "expedited" not in _saved_state(ws)


def test_invalid_mark_dropped(workspace):
    ws = workspace()
    tid = _expedite_ticket(ws, "Normal work", 2)
    _write_state(ws, expedited=[1])
    out = ws.orch("run", "--once")
    assert "expedite: dropped invalid mark" in out
    assert "expedited" not in _saved_state(ws)
    assert _state_ticket(ws, "csaf-toolkit", tid) is not None


def test_change_mark_with_unusable_name_is_removed(workspace):
    ws = workspace()
    _write_state(ws, expedited=[_mark("change", "../x"), _mark("change", "missing")])
    out = ws.orch("run", "--once")
    assert "expedite: ../x finished, mark removed" in out
    assert "expedite: missing finished, mark removed" in out
    assert "expedited" not in _saved_state(ws)


# ------------------------------------------------------------------ run journal (ADR-0022)


def _agent_lines(ws, tid):
    f = ws.sys / ".orchestra" / "runs.jsonl"
    if not f.exists():
        return []
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if r["type"] == "agent" and r["ticket"] == tid]


def test_journal_one_implementer_run_writes_one_agent_line(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic")
    tid = _rerun_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    (line,) = _agent_lines(ws, tid)
    assert line["role"] == "impl-simple"
    assert line["kind"] == "work"
    assert line["tool"] in ("fake", "qwen")
    assert line["exit"] == 0
    assert line["status"] == "done"
    assert line["class"] is None
    assert line["attempt"] == 1
    assert line["rerun"] is False
    assert (ws.sys / ".orchestra" / "logs") in Path(line["log"]).parents
    assert Path(line["log"]).is_file()


def test_journal_timeout_line_has_class_timeout_and_an_end(workspace, tmp_path):
    body = "__import__('time').sleep(30)\n"
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic", body=body, timeout=6)
    tid = _rerun_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    (line,) = _agent_lines(ws, tid)
    assert line["class"] == "timeout"
    assert line["exit"] is None
    assert line["end"]


def test_journal_unfinished_run_writes_two_lines_the_second_a_rerun(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "claude-code")
    tid = _rerun_ticket(ws, hook, "FAKE_FAIL: unfinished")
    ws.orch("run", "--max", "1")
    first, second = _agent_lines(ws, tid)
    assert (first["rerun"], second["rerun"]) == (False, True)
    assert first["class"] == "unfinished"
    assert first["status"] is None and second["status"] == "done"
    assert first["session"] == second["session"]


def test_journal_off_writes_no_file_and_the_flow_is_unchanged(workspace, tmp_path):
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "generic")
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            "timeout_s = 60", "timeout_s = 60\njournal = false"
        ),
        encoding="utf-8",
    )
    tid = _rerun_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: done, review" in out
    assert not (ws.sys / ".orchestra" / "runs.jsonl").exists()
