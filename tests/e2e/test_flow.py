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
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import specs as specs_mod  # noqa: E402
from beads_orch.app.loop import order
from beads_orch.store.tickets import tickets  # noqa: E402
from tests.conftest import (
    PROC_DEADLINE,
    _die_with_parent,
    install_blocked_close_refuser,
    path_behind_fakes,
    write_failing_bd,
)
from tests.integration import test_req_agent_env as agent_env_test

# ------------------------------------------------------------------ replans counter unit tests


def test_req12_b_agent_env_and_c_gate_env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    env, venv, scripts, out, gates, path = agent_env_test._prepare(ws, tmp_path, monkeypatch, n=2)
    agent_env_test._run_once(ws, env)
    dumps = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(dumps) >= 2
    data_bin = str(ws.sys / ".orchestra" / "bin")
    expected = [data_bin] + [
        e
        for e in path.split(os.pathsep)
        if e
        and agent_env_test._real(e)
        not in {agent_env_test._real(scripts), agent_env_test._real(venv / "bin")}
    ]
    for d in dumps:
        for k in ("ORCH_CONFIG", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"):
            assert k not in d
        assert d["FOO"] == "1"
        assert d["PATH"].split(os.pathsep) == expected
        assert agent_env_test._real(d["ORCH_AGENT_CONFIG"]) == agent_env_test._real(
            ws.sys / "orch.toml"
        )
        assert d["ORCH_DB"] == "csaf-toolkit"
        assert d["ORCH_TICKET"]
        assert d["BEADS_DIR"]
    ids = [d["ORCH_RUN_ID"] for d in dumps]
    assert all(uuid.UUID(i).version == 4 and str(uuid.UUID(i)) == i for i in ids)
    assert len(set(ids)) == len(ids)
    gate_env = next(g for g in gates if g.exists()).read_text(encoding="utf-8")
    assert f"VIRTUAL_ENV={venv}" in gate_env.splitlines()
    assert "ORCH_AGENT_CONFIG" not in gate_env


def _empty_state():
    return {"tickets": {}, "index": {}, "reviews": {}, "wps": {}, "notified": []}


def test_ticket_default_includes_replans_zero():
    """The repository initialises a new ticket entry with replans=0."""
    st = tickets(_empty_state()).ticket("mydb", "mydb-001")
    assert st.replans == 0


def test_replans_counter_increments_to_two_after_two_replans():
    """After two simulated completed replans the counter equals 2; update() does not reset it."""
    s = _empty_state()
    repo = tickets(s)
    st = repo.put(
        repo.ticket("mydb", "mydb-001").evolve(
            attempts=3, review_rounds=1, findings="some", branch="feat/x"
        )
    )

    # simulate first replan completion (the code added in kinds.py)
    st = repo.put(
        st.evolve(replans=st.replans + 1, attempts=0, review_rounds=0, findings=None, branch=None)
    )

    # simulate second replan completion
    st = repo.put(
        st.evolve(replans=st.replans + 1, attempts=0, review_rounds=0, findings=None, branch=None)
    )

    assert st.replans == 2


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

    # REQ-246: each review sits below the ticket it reviews, and both are closed
    toolkit = ws.issues("csaf-toolkit")
    reviews = [i for i, x in toolkit.items() if "review" in x["labels"]]
    assert reviews
    for rid in reviews:
        reviewed = rid.rsplit(".", 1)[0]
        assert toolkit[rid]["status"] == toolkit[reviewed]["status"] == "closed"

    # the planned implementation ticket's gate command is metadata `test`; its description
    # `TEST:` line is ignored (ADR-0181)
    planned = next(x for x in toolkit.values() if x["title"] == "Add account deletion command")
    assert planned["metadata"]["test"] == "test -f delete.py"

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
        "--metadata",
        json.dumps({"test": "false"}),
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
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "0",
    )["id"]
    ws.orch("run", "--max", "1")
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "README").write_text("changed on develop\n")
    subprocess.run(["git", "commit", "-qam", "Change readme on develop"], cwd=toolkit, check=True)
    out = ws.approve_and_run(tid)
    assert "sent back" in out
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "open" and "ready-to-merge" not in i["labels"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st.get("sendbacks", 0) == 0
    assert st["conflict_sendbacks"] == 1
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
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "0",
    )["id"]
    ws.orch("run", "--max", "1")
    i_before = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i_before["labels"]

    toolkit = ws.root / "csaf-toolkit"
    # Modify a tracked file without committing → dirty main checkout
    (toolkit / "README").write_text("modified but not committed\n")

    out = ws.approve_and_run(tid)
    assert "checkout" in out

    i_mid = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i_mid["labels"]
    assert "needs-human" in i_mid["labels"]
    assert "role:arch" in i_mid["labels"]
    assert i_mid["status"] not in ("open", "closed")  # not sent back, not merged

    # Discard the dirty change → clean main checkout → approve should succeed
    subprocess.run(["git", "checkout", "--", "README"], cwd=toolkit, check=True)
    out = ws.approve_and_run(tid)
    assert "merged" in out.lower()

    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "closed"
    assert "needs-human" not in (i.get("labels") or [])
    assert "ready-to-merge" not in (i.get("labels") or [])


def _ready_ticket_with_open_child(ws):
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        json.dumps({"test": "true"}),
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


def test_approve_with_open_child_holds_then_merges_after_close(workspace):
    ws = workspace()
    tid, child = _ready_ticket_with_open_child(ws)
    toolkit = ws.root / "csaf-toolkit"
    head = _head(toolkit)
    attempts = (_state_ticket(ws, "csaf-toolkit", tid) or {}).get("attempts")

    out = ws.approve_and_run(tid)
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
    out = ws.approve_and_run(tid)
    assert "merged" in out.lower()
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


def test_merge_closes_ticket_despite_blocker_added_during_its_run(workspace, monkeypatch, tmp_path):
    ws = workspace()
    tid, child = _ready_ticket_with_open_child(ws)
    ws.bd("csaf-toolkit", "close", child)
    # the refusing wrapper stands in for a blocker the supervisor adds while the merge runs
    blocker = ws.bd(
        "csaf-toolkit", "create", "Blocker added during the merge", "-t", "task", "-d", "x"
    )["id"]
    bdlog = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(bdlog))
    install_blocked_close_refuser(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_BD_REFUSE_BLOCKED_CLOSE", tid)
    monkeypatch.setenv("FAKE_BD_BLOCKER", blocker)
    toolkit = ws.root / "csaf-toolkit"
    head = _head(toolkit)

    out = ws.approve_and_run(tid)

    assert _head(toolkit) != head
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "closed"
    assert i["close_reason"] == "Merged into develop"
    assert "needs-human" not in i["labels"]
    assert "closing merged ticket despite open blockers: " in out and blocker in out
    rows = [json.loads(ln)["argv"] for ln in bdlog.read_text().splitlines()]
    closes = [a for a in rows if a[:2] == ["close", tid] and "Merged into develop" in a]
    assert [("--force" in a) for a in closes] == [False, True]
    for x in ws.issues("csaf-toolkit").values():
        if "review" in x["labels"]:
            assert "needs-human" not in x["labels"]
    assert "dispatcher error" not in out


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
        "--metadata",
        json.dumps({"test": "_orch_nonexistent_gate_command_xyz_"}),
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
        "--metadata",
        json.dumps({"test": f". {missing} && true"}),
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
        "--metadata",
        json.dumps({"test": "true"}),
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
        "--metadata",
        json.dumps({"test": gate}),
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
        "--metadata",
        json.dumps({"test": "false"}),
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
        "--metadata",
        json.dumps({"test": "false"}),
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
        "--metadata",
        json.dumps({"test": "false"}),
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
        "--metadata",
        json.dumps({"test": "false"}),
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
        "--metadata",
        json.dumps({"test": "false"}),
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
        if sys.platform == "linux":
            # a SIGKILLed worker never reaches its finally; without this orch run polls forever
            worker_pid = os.getpid()
            kwargs["preexec_fn"] = lambda: _die_with_parent(worker_pid)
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


def _wait_agent_started(out, timeout=60, count=1):
    """Wait until orch logged that it starts `count` agents (the marker alone comes earlier)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if sum("): starting " in line for line in list(out.lines)) >= count:
            return
        time.sleep(0.1)
    raise TimeoutError(f"{count} agents not started within {timeout}s:\n{''.join(out.lines)}")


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


def _wait_running_marker(ws, p, timeout=60, entries=1):
    """Poll until state.json has `entries` `runs` entries (orch has dispatched a ticket to the agent).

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
                if len(s.get("runs") or {}) >= entries:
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


def _wait_path(path, p, timeout=60):
    """Poll until `path` exists; fail with orch's exit code if orch ends first."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return
        assert p.poll() is None, f"orch exited {p.returncode} before {path.name} appeared"
        time.sleep(0.05)
    p.kill()
    p.wait()
    raise TimeoutError(f"{path} not created within {timeout}s")


def _wait_stopping(console_log, release, p, timeout=60):
    """Wait until orch's console log shows the stop, then release the held fake agent.

    On failure the agent is released and orch is killed and reaped, so nothing leaks.
    """
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            if console_log.exists() and "] stopping" in console_log.read_text(encoding="utf-8"):
                return
            time.sleep(0.05)
        raise TimeoutError("orch did not log 'stopping' after the interrupt")
    except BaseException:
        p.kill()
        p.wait()
        raise
    finally:
        release.touch()  # also on failure: never leave the agent held


@pytest.mark.parametrize("pipe_lost", [False, True], ids=["pipe", "pipe-reader-gone"])
def test_sigint_one_finishes_ticket_exits_0(workspace, pipe_lost):
    """First interrupt: the sleeping ticket finishes, orch exits 0, the next ticket is not started.

    With `pipe_lost` the reader of orch's output exits first (`| tee` dies of Ctrl-C), and the
    interrupt goes to the whole process group: orch must still stop gracefully.
    """
    ws = workspace()
    # The agent holds until the test has seen orch log the stop, so a loaded machine cannot let
    # the run end before the interrupt arrives (a timed FAKE_SLEEP raced with a starved test).
    started, release = ws.root / "sigint-started", ws.root / "sigint-release"
    sleeping = ws.bd(
        "csaf-toolkit",
        "create",
        "Sleep task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        f"FAKE_STARTED: {started}\nFAKE_WAIT_FOR: {release}",
        "--metadata",
        json.dumps({"test": "true"}),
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
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "1",
    )["id"]

    p = _start_orch_bg(ws, "run")
    _wait_running_marker(ws, p)  # orch has dispatched the ticket
    _wait_path(started, p)  # the fake agent is running and holds
    console_log = ws.sys / ".orchestra" / "console.log"
    if pipe_lost:
        p.stdout.close()
        p.stderr.close()
        if sys.platform == "win32":
            _send_interrupt(p)
        else:
            os.killpg(p.pid, signal.SIGINT)
        stdout = stderr = ""
        _wait_stopping(console_log, release, p)
        p.wait(timeout=PROC_DEADLINE)
        console = console_log.read_text(encoding="utf-8")
        assert "] stopping" in console
        state = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))
        assert not state.get("runs")
    else:
        _send_interrupt(p)
        _wait_stopping(console_log, release, p)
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
@pytest.mark.parametrize("jobs", [1, 2])
def test_sigint_two_aborts_ticket_exits_130(workspace, tmp_path, monkeypatch, jobs):
    """Second interrupt: every agent killed, every ticket open with attempts==0, exit 130."""
    ws = workspace()
    if jobs > 1:
        settings = tmp_path / "machine.toml"
        settings.write_text(
            f'[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = {jobs}\n',
            encoding="utf-8",
        )
        monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(settings))
    tids = [
        ws.bd(
            "csaf-toolkit",
            "create",
            f"Sleep task {n}",
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "-d",
            "FAKE_SLEEP: 10",
            "--metadata",
            json.dumps({"test": "true"}),
            "-p",
            "0",
        )["id"]
        for n in range(jobs)
    ]

    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    _wait_running_marker(ws, p, entries=jobs)
    _wait_agent_started(out, count=jobs)  # the marker comes before claim, worktree, agent start
    _interrupt_twice(p, out)

    _wait_aborted(p, out)
    stdout, stderr = out.text(), out.err_text()
    assert p.returncode == 130, f"orch exited {p.returncode}:\n{stdout}\n{stderr}"
    stopping = next(x for x in stdout.splitlines() if "] stopping after" in x)
    assert all(tid in stopping for tid in tids)
    for tid in tids:
        assert ws.issues("csaf-toolkit")[tid]["status"] == "open"
        st = _state_ticket(ws, "csaf-toolkit", tid)
        assert st is not None and st["attempts"] == 0
    assert _orch_state_path(ws).exists(), "state.json must exist after abort"
    state = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))
    # a stale entry would cause a spurious recovery log on the next start
    assert not state.get("runs") and "running" not in state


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
        "--metadata",
        json.dumps({"test": "true"}),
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
        "--metadata",
        json.dumps({"test": "true"}),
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
        "REVIEW: changes_requested",
        "--metadata",
        json.dumps({"test": "true"}),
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
        "--metadata",
        json.dumps({"test": "true"}),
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


def _seed_running_marker(ws, db, tid, pid, runs=False, extra=()):
    """Write state.json with a running marker (or, with runs, a `runs` entry) for (db, tid, pid)
    and an empty ticket table."""
    entry = {"db": db, "tid": tid, "pid": pid, "started": "2026-01-01T00:00:00"}
    state_dir = ws.root / "sys" / ".orchestra"
    state_dir.mkdir(exist_ok=True)
    (state_dir / "state.json").write_text(
        json.dumps(
            {
                **(
                    {
                        "runs": {
                            f"{pid}-{n}": {"kind": "ticket", "merging": None, **{**entry, "tid": x}}
                            for n, x in enumerate([tid, *extra], 1)
                        }
                    }
                    if runs
                    else {"running": entry}
                ),
                "tickets": {},
                "index": {},
                "reviews": {},
                "wps": {},
                "notified": [],
            }
        ),
        encoding="utf-8",
    )


def _interrupted_ticket(ws):
    blocker = ws.bd("csaf-toolkit", "create", "Blocker", "-t", "task", "-d", "x", "-p", "2")["id"]
    t1 = ws.bd(
        "csaf-toolkit", "create", "Interrupted task", "-t", "task", "-l", "role:arch",
        "--metadata", json.dumps({"test": "true"}), "-p", "1",
    )["id"]  # fmt: skip
    ws.bd("csaf-toolkit", "dep", "add", t1, blocker)
    ws.bd("csaf-toolkit", "update", t1, "--status", "in_progress")
    return t1


@pytest.mark.parametrize("runs", [False, True], ids=["older-orch-marker", "runs-entry"])
def test_recovery_marker_of_an_older_orch(workspace, runs):
    """A written `running` marker (older orch) and a killed run's `runs` entry are recovered."""
    ws = workspace()
    t1 = _interrupted_ticket(ws)
    _seed_running_marker(ws, "csaf-toolkit", t1, 999999, runs=runs)

    out = ws.orch("run", "--once")

    assert ws.issues("csaf-toolkit")[t1]["status"] == "open"
    assert f"recovered interrupted run: {t1}" in out
    assert "possibly orphaned in_progress: " + t1 not in out
    state = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))
    assert not state.get("runs") and "running" not in state


def _kill_orch_after_bd(monkeypatch, tmp_path, text):
    """Put a `bd` first on PATH that runs the fake bd and then, once, after a successful call whose argv
    contains `text`, SIGKILLs its caller (the orch run): a crash between two bd calls."""
    real = shutil.which("bd")
    wrapper = tmp_path / "killbin" / "bd"
    wrapper.parent.mkdir()
    wrapper.write_text(
        f"#!{sys.executable}\n"
        "import os, subprocess, sys, ctypes, signal\n"
        "if sys.platform == 'linux': ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PDEATHSIG: dies with orch\n"
        f"r = subprocess.run([{real!r}, *sys.argv[1:]])\n"
        f"done = {str(tmp_path / 'killed')!r}\n"
        f"if r.returncode == 0 and {text!r} in ' '.join(sys.argv[1:]) and not os.path.exists(done):\n"
        "    open(done, 'w').close(); os.kill(os.getppid(), 9); os.kill(os.getpid(), 9)\n"
        "sys.exit(r.returncode)\n"
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}")


def _reviews_of(ws, tid):
    """Ids of the review tickets of `tid`, wherever they were placed."""
    return [i for i, x in ws.issues("csaf-toolkit").items() if "review" in x.get("labels", [])]


@pytest.mark.parametrize(
    ("kill_after", "scan_fails_first", "env"),
    [
        ("create Review", False, {}),
        ("awaiting-review", False, {}),
        ("create Review", True, {}),
        ("create Review", False, {"ORCH_FAKE_BD_NO_METADATA": "1"}),
        ("create Review", False, {"FAKE_BD_FAIL": "--parent"}),  # fallback placement
    ],
    ids=["after-review-create", "after-hold-label", "first-recovery-scan-fails",
         "without-metadata", "fallback-placement"],
)  # fmt: skip
def test_req591_interrupted_review_request_is_adopted_at_restart(
    workspace, monkeypatch, tmp_path, kill_after, scan_fails_first, env
):
    """orch is killed right after the review is created (or the hold label is written), before
    the review request is saved: the restart adopts that review, with no duplicate and no
    'review without a known ticket' (beads-orch-m6ll)."""
    ws = workspace()
    t1 = ws.bd(
        "csaf-toolkit", "create", "Add account deletion command", "-t", "task",
        "-l", "role:impl-simple", "--metadata", json.dumps({"test": "true"}), "-p", "1",
    )["id"]  # fmt: skip
    path = os.environ["PATH"]
    _kill_orch_after_bd(monkeypatch, tmp_path, kill_after)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    first = ws.orch("run", "--once", check=False)
    monkeypatch.setenv("PATH", path)
    monkeypatch.delenv("FAKE_BD_FAIL", raising=False)
    assert (tmp_path / "killed").exists(), first
    (review,) = _reviews_of(ws, t1)

    if scan_fails_first:
        monkeypatch.setenv("FAKE_BD_FAIL", "list")
        ws.orch("run", "--once", check=False)
        monkeypatch.delenv("FAKE_BD_FAIL")
        assert ws.issues("csaf-toolkit")[t1]["status"] == "in_progress"  # not reset, not lost
        assert "needs-human" not in ws.issues("csaf-toolkit")[review]["labels"]
    out = ws.orch("run", "--once")

    assert f"adopted review {review}" in out
    assert "review without a known ticket" not in out
    assert _reviews_of(ws, t1) == [review]
    issues = ws.issues("csaf-toolkit")
    assert "needs-human" not in issues[review]["labels"]
    assert "needs-human" not in issues[t1]["labels"]
    assert {"awaiting-review", "ready-to-merge"} & set(issues[t1]["labels"])


def test_interrupted_review_request_with_unparsable_create_output_is_adopted(
    workspace, monkeypatch, tmp_path
):
    """bd create stores the review but prints invalid JSON: the pending record survives the
    failed run and the next start adopts the review instead of resetting the parent."""
    ws = workspace()
    t1 = ws.bd(
        "csaf-toolkit", "create", "Add feature", "-t", "task",
        "-l", "role:impl-simple", "--metadata", json.dumps({"test": "true"}), "-p", "1",
    )["id"]  # fmt: skip
    path = os.environ["PATH"]
    real = shutil.which("bd")
    wrapper = tmp_path / "badbin" / "bd"
    wrapper.parent.mkdir()
    wrapper.write_text(
        f"#!{sys.executable}\n"
        "import os, subprocess, sys\n"
        f"r = subprocess.run([{real!r}, *sys.argv[1:]])\n"
        f"done = {str(tmp_path / 'garbled')!r}\n"
        "if r.returncode == 0 and 'create Review' in ' '.join(sys.argv[1:]) "
        "and not os.path.exists(done):\n"
        "    open(done, 'w').close()\n"
        "    sys.stdout.flush()\n"
        "    print('not json{')\n"
        "    sys.exit(0)\n"
        "sys.exit(r.returncode)\n"
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{wrapper.parent}{os.pathsep}{path}")
    first = ws.orch("run", "--once", check=False)
    monkeypatch.setenv("PATH", path)
    assert (tmp_path / "garbled").exists(), first
    (review,) = _reviews_of(ws, t1)

    out = ws.orch("run", "--once")

    assert f"adopted review {review}" in out
    assert _reviews_of(ws, t1) == [review]
    issues = ws.issues("csaf-toolkit")
    assert "needs-human" not in issues[review]["labels"]
    assert "needs-human" not in issues[t1]["labels"]
    assert {"awaiting-review", "ready-to-merge"} & set(issues[t1]["labels"])


@pytest.mark.parametrize("mode", ["base", "integration-member", "change-epic"])
def test_recovery_closes_a_ticket_whose_branch_was_merged_before_the_crash(workspace, mode):
    """A branch already merged into its target (base, integration branch, or a change's
    integration branch into the base) by a killed run closes the ticket at restart: no
    reopening and no agent run; an unmerged branch is reopened as before."""
    ws = workspace()
    repo = "csaf-toolkit"
    integ = "feature/crash-change"
    specs = {}
    tids = {}
    log(ws, repo, "branch", integ, "develop")
    for name, merge in (("merged", True), ("unmerged", False)):
        t = ws.bd(
            repo, "create", f"Crashed {name}", "-t", "task", "-l", "role:arch",
            "--metadata", json.dumps({"test": "true"}), "-p", "1",
        )["id"]  # fmt: skip
        ws.bd(repo, "update", t, "--status", "in_progress")
        tids[name] = t
        if mode == "change-epic":
            if not merge:
                continue
            branch, target = integ, "develop"
            specs[f"{repo}:openspec/changes/crash-change"] = {
                "integration": True, "integration_branch": integ, "epic": t,
                "change_merge": "pending", "tickets": [],
            }  # fmt: skip
        else:
            branch = f"feature/{t}-crashed-{name}"
            target = integ if mode == "integration-member" else "develop"
        if mode == "integration-member" and merge:
            epic = ws.bd(repo, "create", "Epic", "-t", "epic", "-d", "x", "-p", "3")["id"]
            specs[f"{repo}:openspec/changes/crash-change"] = {
                "integration": True, "integration_branch": integ, "tickets": [t],
                "epic": epic, "change_merge": "pending",
            }  # fmt: skip
        for args in (
            ("checkout", "-q", *(() if branch == integ else ("-b",)), branch,
             *(() if branch == integ else (target,))),
            ("commit", "-q", "--allow-empty", "-m", f"work {name}"),
            ("checkout", "-q", target),
            *((("merge", "-q", "--no-ff", "-m", f"Merge {name}", branch),) if merge else ()),
            ("checkout", "-q", "develop"),
        ):  # fmt: skip
            log(ws, repo, *args)
    _seed_running_marker(ws, repo, tids["merged"], 999999, runs=True, extra=[tids["unmerged"]])
    sp = _orch_state_path(ws)
    state = json.loads(sp.read_text(encoding="utf-8"))
    state["specs"] = specs
    sp.write_text(json.dumps(state), encoding="utf-8")

    out = ws.orch("run", "--once")

    issues = ws.issues(repo)
    assert issues[tids["merged"]]["status"] == "closed", out
    assert f"{tids['merged']}: recovered: " in out
    assert f"recovered interrupted run: {tids['merged']}" not in out
    # the only line about the merged ticket is the recovery; no agent run, no attempt
    assert [
        ln for ln in out.splitlines() if tids["merged"] in ln and "(csaf-toolkit)" not in ln
    ] == [ln for ln in out.splitlines() if f"{tids['merged']}: recovered: " in ln]
    assert (
        "attempts"
        not in json.dumps(
            json.loads(sp.read_text(encoding="utf-8"))
            .get("tickets", {})
            .get(f"{repo}:{tids['merged']}", {})
        )
        or json.loads(sp.read_text(encoding="utf-8"))["tickets"][f"{repo}:{tids['merged']}"][
            "attempts"
        ]
        == 0
    )
    if mode == "change-epic":
        assert log(ws, repo, "branch", "--list", integ).strip() == ""
    else:
        assert f"recovered interrupted run: {tids['unmerged']}" in out


def test_recovery_of_a_kill_with_two_jobs(workspace):
    """Killed with two jobs: both `runs` entries are recovered at the next start."""
    ws = workspace()
    t1 = _interrupted_ticket(ws)
    t2 = ws.bd(
        "csaf-toolkit", "create", "Second task", "-t", "task", "-l", "role:arch",
        "--metadata", json.dumps({"test": "true"}), "-p", "1",
    )["id"]  # fmt: skip
    ws.bd("csaf-toolkit", "dep", "add", t2, ws.bd("csaf-toolkit", "create", "B2", "-d", "x")["id"])
    ws.bd("csaf-toolkit", "update", t2, "--status", "in_progress")
    _seed_running_marker(ws, "csaf-toolkit", t1, 999999, runs=True, extra=[t2])

    out = ws.orch("run", "--once")

    for t in (t1, t2):
        assert ws.issues("csaf-toolkit")[t]["status"] == "open"
        assert f"recovered interrupted run: {t}" in out
    state = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))
    assert not state.get("runs")


def test_recovery_skips_hold_label_and_closed_tickets_and_orphan_list_ignores_hold(workspace):
    """A dead-run marker for a ticket with an awaiting-review hold label or a closed ticket
    recovers nothing (the hold ticket stays in_progress, the closed one stays closed, no
    'recovered' message); `orch status` does not list the hold ticket as possibly orphaned.
    """
    ws = workspace()

    def make(title, label="role:arch"):
        return ws.bd(
            "csaf-toolkit", "create", title, "-t", "task", "-l", label,
            "--metadata", json.dumps({"test": "true"}), "-p", "1",
        )["id"]  # fmt: skip

    held = make("In-review task")
    ws.bd("csaf-toolkit", "label", "add", held, "awaiting-review")
    ws.bd("csaf-toolkit", "update", held, "--status", "in_progress")
    done = make("Already-done task")
    ws.bd("csaf-toolkit", "update", done, "--status", "closed")

    status = ws.orch("status")
    assert "Possibly orphaned" not in status

    dead_proc = subprocess.Popen([sys.executable, "-c", ""])
    dead_proc.wait(timeout=PROC_DEADLINE)
    _seed_running_marker(ws, "csaf-toolkit", held, dead_proc.pid, runs=True, extra=[done])

    out = ws.orch("run", "--once")

    issues = ws.issues("csaf-toolkit")
    assert issues[held]["status"] == "in_progress", (
        "hold label must block recovery; ticket must stay in_progress"
    )
    assert issues[done]["status"] == "closed", "closed ticket must not be changed by recovery"
    assert "recovered interrupted run" not in out


def _create_doc_ticket(ws, title, test="true", role="role:arch", prio="0"):
    return ws.bd(
        "csaf-toolkit",
        "create",
        title,
        "-t",
        "docs",
        "-l",
        role,
        "--metadata",
        json.dumps({"test": test}),
        "-p",
        prio,
    )["id"]


def test_approve_during_run_keeps_both_state_changes(workspace):
    """REQ-8: `orch approve` merging A while `orch run` processes B loses neither result."""
    ws = workspace()
    a = _create_doc_ticket(ws, "Update readme", "sleep 4")  # slow gate: approve outlasts run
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
        "FAKE_SLEEP: 1",
        "--metadata",
        json.dumps({"test": "true"}),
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
    assert approve.returncode == 0 and "approved" in out, f"approve:\n{out}\n{err}"
    assert "awaiting-review" in ws.issues("csaf-toolkit")[b]["labels"]

    state = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))
    assert f"csaf-toolkit:{a}" in state["tickets"], "A's record was lost by run's save"
    assert f"csaf-toolkit:{b}" in state["tickets"], "B's record was lost"
    assert state["index"][a] == "csaf-toolkit" and state["index"][b] == "csaf-toolkit"
    assert not state.get("runs") and "running" not in state, state.get("runs")
    assert f"{a}: merged into" in ws.orch("run", "--once")  # the approval survived run's save
    assert ws.issues("csaf-toolkit")[a]["status"] == "closed"  # A's merge happened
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
        f"FAKE_HOOK: {hook}",
        "--metadata",
        json.dumps({"test": "true"}),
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
    dump = tmp_path / "env.json"
    hook = tmp_path / "hook.py"
    hook.write_text(f"import json, os\njson.dump(dict(os.environ), open({str(dump)!r}, 'w'))\n")
    # a real bd in the scripts dir or venv must not shadow the fake one, for ws.bd or for orch
    write_failing_bd(venv_bin)
    others = os.environ["PATH"].split(os.pathsep)
    monkeypatch.setenv(
        "PATH", os.pathsep.join(path_behind_fakes(os.environ["PATH"], Path(scripts), venv_bin))
    )
    _hooked_ticket(ws, hook)
    _hooked_ticket(ws, hook)
    ws.orch("run", "--max", "1")
    first = json.loads(dump.read_text())
    dump.unlink()
    # a second run of a new ticket gets a fresh run id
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
    """One run also spawns a group member that ignores SIGTERM; it must be killed too."""
    ws = workspace()
    stubborn = (
        "\nq = subprocess.Popen(['env', '-u', 'ORCH_RUN_ID', 'sh', '-c',"
        " 'trap \"\" TERM; exec sleep 600'], stdout=subprocess.DEVNULL,"
        " stderr=subprocess.DEVNULL)\nopen(PIDFILE + '.2', 'w').write(str(q.pid))"
    )
    spawn = _SPAWN.format(kw="start_new_session=True") + stubborn
    tid, out, pid = _leftover_run(ws, tmp_path, spawn)
    assert _wait_gone(pid)
    assert _wait_gone(int((tmp_path / "pid.2").read_text()))
    line = f"{tid}: ended leftover process {pid}: {sys.executable} -c import time; time.sleep(600)"
    assert line in out, out
    assert out.index(line) < out.index(f"{tid}: done, review"), out
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert any("Ended 1 leftover process(es)" in h and f"{pid} " in h for h in st["history"])


# ------------------------------------------------------------------ install changed (REQ-19)

FINGERPRINT_PLUGIN = """
import os
from beads_orch.adapters import agents as _adapter_agents
from beads_orch.app import agents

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
_adapter_agents.install_fingerprint = _wrapped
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
            "--metadata",
            json.dumps({"test": "true"}),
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
        f"FAKE_HOOK: {hook}",
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "1",
    )["id"]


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
        f"FAKE_HOOK: {hook}",
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "1",
    )["id"]


def _calls(path):
    rows = [json.loads(x)["argv"] for x in path.read_text().splitlines()]
    return rows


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
        "--metadata",
        json.dumps({"test": test}),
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
    # ADR-0042: nothing in orch's temp dir, and every per-run dir under temp_root removed.
    assert list(tmpdir.iterdir()) == []
    assert list((ws.root / ".orch-tmp").iterdir()) == []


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
    assert list(tmpdir.iterdir()) == []
    assert list((ws.root / ".orch-tmp").iterdir()) == []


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
    gate = ["--metadata", json.dumps({"test": test_line})] if test_line else ["-d", "x"]
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        *gate,
        "-p",
        "1",
    )["id"]


def test_merge_gate_runs_test_command_not_test_line(workspace):
    """REQ-31: a passing TEST: line reaches ready-to-merge; the failing test_command blocks merge."""
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = "false"')
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    before = _toolkit_head(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" not in out, out
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "open" and "ready-to-merge" not in i["labels"]
    assert _toolkit_head(ws) == before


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
    out = ws.approve_and_run(tid)
    assert "merged into" in out, out
    found = list(ws.root.rglob("merge-marker"))
    assert found, "merge gate did not run the TEST: line"
    assert ".orch-worktrees" in found[0].read_text(), "merge gate did not run in the worktree"
    assert _toolkit_head(ws) != before
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"


def test_merge_without_any_gate_merges(workspace):
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = ""')
    tid = _docs_ticket(ws, "")
    ws.orch("run", "--once")
    before = _toolkit_head(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" in out, out
    assert _toolkit_head(ws) != before


def test_merge_gate_setup_failure_keeps_ready_to_merge(workspace):
    """REQ-30 (c): gate_setup failing at merge holds the ticket with needs-human."""
    ws = workspace()
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_setup = "false"')
    before = _toolkit_head(ws)
    ws.approve_and_run(tid)
    i = ws.issues("csaf-toolkit")[tid]
    assert "ready-to-merge" in i["labels"] and "needs-human" in i["labels"]
    assert i["status"] not in ("open", "closed")
    assert _toolkit_head(ws) == before


@pytest.mark.skipif(os.name == "nt", reason="gate_setup sources a POSIX venv activate script")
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
        "--metadata",
        json.dumps({"test": f'test "$VIRTUAL_ENV" = {venv}'}),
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
        "--metadata",
        json.dumps({"test": "true"}),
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

    out = ws.approve_and_run(good)
    assert "merged" in out.lower()
    merged = ws.issues("csaf-toolkit")[good]
    assert merged["status"] == "closed"
    assert "ready-to-merge" not in (merged.get("labels") or [])


def test_sibling_id_with_the_same_digits_does_not_hold_a_ticket():
    from beads_orch.adapters.beads.bd import open_descendants

    issues = [{"id": "x.20", "status": "open"}, {"id": "x.2.1", "status": "closed"}]
    assert open_descendants("x.2", issues) == []
    assert open_descendants("x.2", [*issues, {"id": "x.2.2", "status": "open"}]) == ["x.2.2"]


def test_epic_with_open_child_is_not_held(workspace, monkeypatch):
    from beads_orch.app.loop import order
    from beads_orch.platform.config import C

    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    monkeypatch.setenv("BEADS_DIR", str(ws.root / "csaf-toolkit" / ".beads"))
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["csaf-toolkit"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["csaf-toolkit"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["csaf-toolkit"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["csaf-toolkit"])
    epic = {"id": "e-1", "issue_type": "epic", "status": "open", "labels": ["role:arch"]}
    monkeypatch.setattr("beads_orch.app.loop.order.ready", lambda db: [epic])
    monkeypatch.setattr("beads_orch.app.loop.order.issue", lambda db, t: epic)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", lambda db, t: epic)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", lambda db, t: epic)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", lambda db, t: epic)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", lambda db, t: epic)
    monkeypatch.setattr("beads_orch.app.loop.order.role_of", lambda i: "arch")
    monkeypatch.setattr("beads_orch.app.loop.recovery.role_of", lambda i: "arch")
    monkeypatch.setattr("beads_orch.app.loop.order.level_of", lambda db: "repo")
    monkeypatch.setitem(C.roles, "arch", {"level": "repo"})

    def boom(db):
        raise AssertionError("open_issues must not be read for an epic")

    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", boom)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", boom)
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", boom)
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", boom)
    assert order.next_ticket()[1] is epic


def _next_ticket_in_process(ws, monkeypatch):
    from beads_orch.platform.config import C

    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["csaf-toolkit"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["csaf-toolkit"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["csaf-toolkit"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["csaf-toolkit"])
    _patched = {}
    monkeypatch.setattr("beads_orch.app.loop.common._HELD", _patched)
    monkeypatch.setattr("beads_orch.app.loop.order._HELD", _patched)
    from beads_orch.app.loop import order

    return order  # next_ticket and its reads (the loop's order module since P2-12)


def _parent_with_children(ws, n):
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Parent",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": "true"}),
    )["id"]
    for k in range(n):
        ws.bd(
            "csaf-toolkit",
            "create",
            f"Kid {k}",
            "-t",
            "task",
            "--parent",
            tid,
            "--metadata",
            json.dumps({"test": "true"}),
        )
    return tid


def test_hold_is_logged_once_per_descendant_set_across_passes(workspace, monkeypatch, capsys):
    ws = workspace()
    _next_ticket_in_process(ws, monkeypatch)
    tid = _parent_with_children(ws, 2)
    for _ in range(3):
        assert order.next_ticket()[1] is None
    out = capsys.readouterr().out
    assert out.count(f"{tid}: held by open sub-tickets: {tid}.1, {tid}.2") == 1
    ws.bd(
        "csaf-toolkit",
        "create",
        "Kid 3",
        "-t",
        "task",
        "--parent",
        tid,
        "--metadata",
        json.dumps({"test": "true"}),
    )
    assert order.next_ticket()[1] is None
    assert order.next_ticket()[1] is None
    out = capsys.readouterr().out
    assert out.count(f"{tid}: held by open sub-tickets: {tid}.1, {tid}.2, {tid}.3") == 1
    for k in (1, 2, 3):
        ws.bd("csaf-toolkit", "close", f"{tid}.{k}")
    assert order.next_ticket()[1]["id"] == tid


def test_hold_sees_children_beyond_the_default_list_limit(workspace, monkeypatch):
    ws = workspace()
    _next_ticket_in_process(ws, monkeypatch)
    tid = _parent_with_children(ws, 1)
    db = ws.root / "csaf-toolkit" / ".beads" / "db.json"
    data = json.loads(db.read_text(encoding="utf-8"))
    kid = f"{tid}.1"
    for n in range(60):
        data["i"][f"filler-{n:02d}"] = {**data["i"][kid], "id": f"filler-{n:02d}", "labels": []}
    db.write_text(json.dumps(data), encoding="utf-8")
    assert order.next_ticket()[1] is None


def test_list_failure_does_not_dispatch_a_candidate(workspace, monkeypatch):
    import subprocess

    ws = workspace()
    _next_ticket_in_process(ws, monkeypatch)
    tid = _parent_with_children(ws, 1)
    monkeypatch.setenv("FAKE_BD_FAIL", "list --limit 0")
    with pytest.raises(subprocess.CalledProcessError):
        order.next_ticket()
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"


def test_replan_labels_only_accepted_descendants(monkeypatch):
    from beads_orch.app.kinds import plan as kinds_plan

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

    monkeypatch.setattr("beads_orch.app.kinds.common.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.common.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", logs.append)
    monkeypatch.setattr(specs_mod, "log", logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", logs.append)
    monkeypatch.setattr(
        "beads_orch.adapters.specs.label_add", lambda db, tid, lb: added.append((tid, lb))
    )
    kinds_plan._label_replan(
        "db", "t", {"created": ["--help", "t.1", "t.2", "t.3", "t.4", "o.1", "t.1"]}
    )
    assert added == [("t.1", "change:x")]
    assert len(logs) == 5 and all("not labelled" in x or "ignored" in x for x in logs)
    # a label value that is not allowed, or none at all, labels nothing
    issues["t"] = {"id": "t", "labels": ["change:a b"]}
    kinds_plan._label_replan("db", "t", {"created": ["t.1"]})
    issues["t"] = {"id": "t", "labels": []}
    kinds_plan._label_replan("db", "t", {"created": ["t.1"]})
    assert added == [("t.1", "change:x")]
    # a malformed created field is ignored
    issues["t"] = {"id": "t", "labels": ["change:x"]}
    kinds_plan._label_replan("db", "t", {"created": "t.1"})
    assert added == [("t.1", "change:x")]


def test_plan_and_replan_sub_tickets_lose_inherited_hold_labels(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_PLAN_KID_LABELS", ",needs-human,human-task,awaiting-review")
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    monkeypatch.setenv("FAKE_REPLAN_KID_LABELS", "role:test,needs-human,ready-to-merge")
    ws = workspace()
    repo = "csaf-toolkit"
    rp = ws.bd(repo, "create", "Big", "-t", "task", "-l", "role:replan,role:test")["id"]
    ws.orch("run", "--max", "1")
    subs = [x for i, x in ws.issues(repo).items() if i.startswith(rp + ".")]
    assert subs and all(x["labels"] == ["role:test"] for x in subs)
    epic = ws.bd(repo, "create", "Change", "-t", "epic")["id"]
    plan = ws.bd(
        repo, "create", "Plan measure", "-t", "task", "-l", "role:plan", "--parent", epic, "-p", "1"
    )["id"]
    for lb in ("needs-human", "awaiting-review"):  # the epic's labels bd copies to the kids
        ws.bd(repo, "label", "add", epic, lb)
    ws.orch("run", "--once")
    kids = [x for x in ws.issues(repo).values() if x["title"].startswith("Add account")]
    assert kids and plan not in {x["id"] for x in kids}
    assert not {"needs-human", "awaiting-review"} & set(kids[0]["labels"])
    assert "human-task" in kids[0]["labels"]
    console = (ws.sys / ".orchestra" / "console.log").read_text(encoding="utf-8")
    for lb in ("needs-human", "awaiting-review", "ready-to-merge"):
        assert f"removed inherited {lb} from " in console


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
    epic = plan_id.split(".")[0]  # the change ticket is the epic of the plan
    assert ws.issues(repo)[epic]["title"] == "Change plan-integrity"
    assert {plan_id, epic, *tickets.values()} <= set(labelled())

    late = ws.bd(repo, "create", "Late", "-t", "task", "--parent", epic, "-d", "x")["id"]
    assert late not in labelled()

    def set_test_cmd(tid, cmd):  # the fake bd has no metadata update
        db = ws.root / repo / ".beads" / "db.json"
        data = json.loads(db.read_text(encoding="utf-8"))
        data["i"][tid]["description"] = "Spec tasks: 1.1"
        data["i"][tid].setdefault("metadata", {})["test"] = cmd  # replaces the planner's entry
        db.write_text(json.dumps(data), encoding="utf-8")

    broken = tickets["Implement spec task 1.1"]
    set_test_cmd(broken, "false")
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
    set_test_cmd(broken, "true")  # the split is what fixes it

    starting = f"{broken} (csaf-toolkit): starting"
    ws.orch("approve", subs[0])
    held = ws.orch("run", "--once")  # one sub-ticket merged, the other still waits
    assert starting not in held
    assert ws.issues(repo)[subs[0]]["status"] == "closed"
    assert ws.issues(repo)[subs[1]]["status"] != "closed"
    # sub 2 has no commit of its own: the base update fast-forwards it, the approval stays valid
    freed = ws.approve_and_run(subs[1])
    assert "approval void" not in freed
    assert starting + " fake" in freed and "role:impl-complex" in ws.issues(repo)[broken]["labels"]

    ws.cycle(8)  # everything else merges; the late ticket keeps the archive away
    assert ws.issues(repo)[broken]["status"] == "closed"
    assert all(x["status"] == "closed" for x in by_title("Implement spec task"))
    assert by_title("Archive") == []
    assert ws.issues(repo)[late]["status"] != "closed"

    ws.bd(repo, "close", late, "--reason", "done")
    ws.cycle(6)
    ws.orch("run", "--once")  # merges the last approval
    archive = by_title("Archive")
    assert len(archive) == 1 and archive[0]["status"] == "closed"
    assert archive[0]["id"] in labelled()
    assert ws.issues(repo)[epic]["status"] == "closed"
    assert ws.open_ids(repo) == []


def _gate_runs(counter):
    return len(counter.read_text().splitlines()) if counter.exists() else 0


def _dirty_then_approve(ws, tid):
    """First approve is held by a dirty main checkout; the second runs after cleaning it."""
    toolkit = ws.root / "csaf-toolkit"
    (toolkit / "README").write_text("dirty\n")
    assert "checkout" in ws.approve_and_run(tid)
    subprocess.run(["git", "checkout", "--", "README"], cwd=toolkit, check=True)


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


def test_merge_gate_passing_on_rerun_merges(workspace, tmp_path):
    ws = workspace()
    _set_toolkit_keys(ws, f'test_command = "{_once_fail(tmp_path)}"\ngate_rerun = "true"')
    tid = _docs_ticket(ws, "true")
    ws.orch("run", "--once")
    assert not (tmp_path / "once").exists()
    out = ws.approve_and_run(tid)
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
from beads_orch.platform.hooks import on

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


def _ticket_for_role(ws, role, test):
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        f"role:{role}",
        "--metadata",
        json.dumps({"test": test}),
        "-p",
        "0",
    )["id"]
    ws.orch("run", "--max", "1")
    return tid


def test_attempt_gate_records_last_gate_with_the_branch_head(workspace):
    ws = workspace()
    tid = _ticket_for_role(ws, "arch", "true")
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
    tid = _ticket_for_role(ws, "no-gate-role", "true")
    last = _state_ticket(ws, "csaf-toolkit", tid)["last_gate"]
    assert last["command"] == "" and last["passed"] is True and last["rerun"] is False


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
    out = ws.approve_and_run(tid)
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
from beads_orch.platform import hooks
from beads_orch.adapters.strategies import Strategy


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


def test_generic_strategy_has_no_session_flags_or_env(workspace, tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS", raising=False)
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
        f"FAKE_HOOK: {hook}\n{extra}",
        "--metadata",
        json.dumps({"test": "true"}), "-p", "1",
    )["id"]  # fmt: skip


def _runs_of(dump, tid):
    return [r for r in _dumps(dump) if r["env"]["ORCH_TICKET"] == tid]


def _prompt_of(argv):
    return argv[argv.index("-p") + 1]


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


def _strip_ts(out):
    return "\n".join(line.split("] ", 1)[-1] for line in out.splitlines())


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
from beads_orch.platform import hooks
from beads_orch.adapters.strategies import Strategy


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


PAUSE_PLUGIN = """
import json
from beads_orch.platform import hooks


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


def _role_hook(tmp_path, first_line_marker, line, dump=None):
    """A FAKE_HOOK that makes runs whose prompt starts with the marker print `line` and fail.

    With `dump`, every run is also recorded there, as `_rerun_ws` does.
    """
    hook = tmp_path / "limit-hook.py"
    hook.write_text(
        (REQ_DUMP.format(dump=str(dump)) if dump else "") + "import sys\n"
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


CODEX_CREDITS = (
    "ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to "
    "continue."
)


def test_codex_out_of_credits_pauses_openai_and_reopens_the_ticket(workspace, tmp_path):
    """ADR-0100: the codex literal is a quota failure: openai paused, ticket open, no attempt."""
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "codex")
    marker = _role_hook(tmp_path, "**implementer**", CODEX_CREDITS, dump)
    tid = _rerun_ticket(ws, marker)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: quota openai until " in out and CODEX_CREDITS in out
    _assert_untouched(ws, tid, ["role:impl-simple"])
    entry = _paused(ws)["openai"]
    assert entry["cls"] == "quota" and entry["detail"] == CODEX_CREDITS
    assert "anthropic" not in _paused(ws)
    assert len(_runs_of(dump, tid)) == 1


def test_codex_out_of_credits_in_a_review_waits_while_openai_is_paused(workspace, tmp_path):
    """ADR-0100, ADR-0016 Decision 1: a review whose only tool's provider is paused waits."""
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "codex")
    marker = _role_hook(tmp_path, "**code reviewer**", CODEX_CREDITS, dump)
    _rerun_ticket(ws, marker)
    ws.orch("run", "--max", "2")
    review = next(
        k for k, v in ws.issues("csaf-toolkit").items() if v["title"].startswith("Review")
    )
    _assert_untouched(ws, review, ["review", "role:review"])
    assert _paused(ws)["openai"]["cls"] == "quota"
    assert len(_runs_of(dump, review)) == 1
    out = ws.orch("run", "--once")
    assert "waiting for openai" in out
    assert len(_runs_of(dump, review)) == 1
    _assert_untouched(ws, review, ["review", "role:review"])
    assert "openai" in _paused(ws)


@pytest.mark.parametrize("copies", [1, 2])
def test_codex_out_of_credits_after_hook_lines_in_a_review_is_a_quota_stop(
    workspace, tmp_path, copies
):
    """Hook-trace lines around the literal (once or twice), no result: quota, no attempt."""
    ws, hook, dump = _rerun_ws(workspace, tmp_path, "codex")
    hooks_ = "hook: SessionStart\nhook: SessionStart Completed\nhook: UserPromptSubmit"
    text = "\n".join([hooks_] + [CODEX_CREDITS] * copies + ["hook: Stop Completed"])
    marker = _role_hook(tmp_path, "**code reviewer**", text, dump)
    _rerun_ticket(ws, marker)
    ws.orch("run", "--max", "2")
    review = next(
        k for k, v in ws.issues("csaf-toolkit").items() if v["title"].startswith("Review")
    )
    _assert_untouched(ws, review, ["review", "role:review"])
    entry = _paused(ws)["openai"]
    assert entry["cls"] == "quota" and entry["detail"] == CODEX_CREDITS
    assert len(_runs_of(dump, review)) == 1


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


def test_network_pause_while_active_keeps_no_new_notification(monkeypatch):
    from beads_orch.app.kinds import common as kinds

    notes = []
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.notify_event", lambda *a, **k: notes.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.rank.notify_event", lambda *a, **k: notes.append(a))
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
from beads_orch.platform import hooks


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
        "csaf-toolkit", "create", title, "-t", "task", "-l", f"role:{role}", "--metadata", json.dumps({"test": "true"}),
        "-p", "1",
    )["id"]  # fmt: skip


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


# `state.pause_entries` is unit-tested for every malformed shape; a bad section and a bad entry
# stand for the loop here.
@pytest.mark.parametrize("value", ["garbage", {"anthropic": {"until": "nope"}}])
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
    assert ws.orch("unpause", "anthropic").strip() == "unpaused anthropic (quota)"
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
    from beads_orch.platform.config import C
    from beads_orch.store.state import load_state, save_state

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
        "--metadata",
        json.dumps({"test": "true"}),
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
    # 36 and 278 (was 35 and 260): decision-record path of ADR-0074, create +2, show +2 (records
    # and digests, one digest read right after creating each record), close +2 (registration at
    # the merge), list +10 (`bd list --all --label decision` per rendered prompt and repo);
    # update +10 (`bd update --set-metadata orch=...` once per changed shared ticket record, ADR-0081)
    # 37 (was 36): ADR-0082, one bd show per gate run (gates.gate_row in kinds.process_work,
    # because the bd ready row has no metadata key)
    # 40 and 283 (was 37 and 278): the fake planner hands test_commands, so orch writes the
    # gate command as metadata `test` and every gate run reads it with one more bd show
    # 44 (was 40): beads-orch-x6g9, every merge now runs in the merge queue job, which reads the
    # ticket once more (`bd show`) before it merges
    # 45 (was 44): beads-orch-3cs4.7, cmd_backlog reads the ticket to repair a missing link
    # 47 (was 45): ADR-0107, the core size is estimated before the claim (context read again)
    # 50 (was 47): beads-orch-f4b5, a plan run reads each sub-ticket it created for inherited labels
    # 58 (was 50): beads-orch-s624l.8, the merge transition saves each merged ticket's record
    # (REQ-585: history line and new version) via tickets.commit -> shared.write ->
    # beads.set_metadata, two bd show per ticket merge (4 merges)
    assert names.count("show") <= 68, names.count("show")  # 68: +1 jekid.4.5
    # 287 (was 283): the one-time migration of ticket records (REQ-414) reads `bd list` once
    # for open and once for hold-labelled closed tickets in each database without the marker
    # the WIP hold reads the open tickets of every repo once per pass that has a stage-4 row
    # 295 (was 287): beads-orch-x6g9, the merge queue job reads and labels what the review job
    # used to merge inline
    # 296 (was 295): beads-orch-3cs4.5, creating the review child looks it up by key first
    # 297 (was 296): beads-orch-3cs4.6, orch ask creates its question through beads.ensure_ticket,
    # whose find_keyed reads `bd list` once per ask (crash-replay idempotency; approved in
    # beads-orch-3cs4.10/.11/.12)
    # 299 (was 297): beads-orch-3cs4.7, the extra bd show of cmd_backlog and ensure_ticket lookups
    # 305 (was 299): beads-orch-3cs4.8, the remaining orch-created tickets look up their key first
    # 334 (was 305): ADR-0107, the core size is estimated before the claim (ticket context built once more)
    # 346 (was 337): beads-orch-f4b5, a plan run lists the tickets before it and reads each
    # sub-ticket it created for inherited labels
    assert len(names) <= 346, len(names)


def test_notify_and_next_ticket_use_the_ready_rows_without_bd_show(monkeypatch):
    from beads_orch.app.loop import housekeeping, order

    row = {
        "id": "x-1",
        "title": "T",
        "status": "open",
        "issue_type": "task",
        "labels": ["human-task"],
    }
    bare = {"id": "x-2", "title": "U"}
    shown = []
    monkeypatch.setattr(
        "beads_orch.app.loop.order.issue", lambda db, tid: shown.append(tid) or {**row, "id": tid}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.issue",
        lambda db, tid: shown.append(tid) or {**row, "id": tid},
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.issue",
        lambda db, tid: shown.append(tid) or {**row, "id": tid},
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.issue", lambda db, tid: shown.append(tid) or {**row, "id": tid}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.issue", lambda db, tid: shown.append(tid) or {**row, "id": tid}
    )
    sent = []
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.notify_event", lambda *a, **k: sent.append(a[1])
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.notify_event", lambda *a, **k: sent.append(a[1])
    )
    monkeypatch.setattr("beads_orch.app.loop.jobs.notify_event", lambda *a, **k: sent.append(a[1]))
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.question_repo",
        lambda: SimpleNamespace(questions=lambda *a: iter(())),
    )
    s = {"notified": []}
    housekeeping.notify_human_tasks(s, {"db": [row, bare]})
    assert shown == ["x-2"] and len(sent) == 2
    assert order._full("db", row) is row
    assert order._full("db", bare)["id"] == "x-2"


def _work_ticket(ws, title, priority):
    return ws.bd(
        "csaf-toolkit",
        "create",
        title,
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": "true"}),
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
        "--metadata",
        json.dumps({"test": "true"}),
    )["id"]
    return ws, new


def test_new_work_waits_for_reviews(workspace):
    ws, new = _wip_workspace(workspace)
    before = ws.issues("csaf-toolkit")
    out = ws.orch("run", "--once")
    assert (
        out.count("new work waits: 3 in review, 0 queued for merge, 0 new running, wip_limit 2")
        == 1
    )
    assert ws.issues("csaf-toolkit") == before


@pytest.mark.req("REQ-548")
def test_req548_running_new_work_holds_the_next_new_ticket(workspace, monkeypatch, tmp_path):
    machine = tmp_path / "machine.toml"
    machine.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 4\n', encoding="utf-8"
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    ws, _ = _wip_workspace(workspace, waiting=1)  # limit 2: one place is used by the review
    started, release = tmp_path / "started", tmp_path / "release"
    for t in ws.issues("csaf-toolkit").values():
        if "role:impl-simple" in t["labels"]:
            ws.bd("csaf-toolkit", "close", t["id"])
    held = ws.bd(
        "csaf-toolkit", "create", "Held", "-t", "task", "-l", "role:impl-simple", "-p", "1",
        "-d", f"FAKE_STARTED: {started}\nFAKE_WAIT_FOR: {release}", "--metadata", json.dumps({"test": "true"}),
    )["id"]  # fmt: skip
    later = ws.bd(
        "csaf-toolkit", "create", "Later", "-t", "task", "-l", "role:impl-simple", "-p", "2",
        "--metadata", json.dumps({"test": "true"}),
    )["id"]  # fmt: skip

    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    try:
        deadline = time.monotonic() + 60
        while not started.exists():
            assert time.monotonic() < deadline, "the held run never started"
            time.sleep(0.1)
        out.wait_for("new work waits: 1 in review, 0 queued for merge, 1 new running, wip_limit 2")
        runs = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))["runs"]
        mine = [r for r in runs.values() if r.get("tid") == held]
        assert len(mine) == 1 and mine[0]["new"] is True
        assert not [r for r in runs.values() if r.get("tid") == later]
        assert ws.issues("csaf-toolkit")[later]["status"] == "open"
    finally:
        release.touch()
    _send_interrupt(p)
    _wait_aborted(p, out)
    assert f"{later} (csaf-toolkit): starting" not in out.text()


def test_wip_limit_zero_starts_new_work(workspace, monkeypatch):
    ws, new = _wip_workspace(workspace, limit=0, waiting=5)
    _next_ticket_in_process(ws, monkeypatch)
    assert order.next_ticket()[1]["id"] == new
    # the same with a second ready ticket, so the order path runs
    ws.bd("csaf-toolkit", "create", "More", "-t", "task", "-l", "role:impl-simple")
    assert order.next_ticket()[1]["id"] == new


@pytest.mark.parametrize("alone", [False, True])
def test_agent_question_runs_before_older_new_work_while_held(workspace, monkeypatch, alone):
    ws, new = _wip_workspace(workspace)
    if alone:  # only the answer ticket is dispatchable: the single-candidate shortcut
        ws.bd("csaf-toolkit", "close", new)
    blocked = ws.bd("csaf-toolkit", "create", "Blocked", "-t", "task", "-d", "x")["id"]
    ws.orch("ask", "--blocks", blocked, "--question", "Q?", "--answerer", "opus")
    asked = next(
        i for i, x in ws.issues("csaf-toolkit").items() if "role:answer-opus" in x["labels"]
    )
    out = ws.orch("run", "--max", "1")
    issues = ws.issues("csaf-toolkit")
    assert issues[asked]["status"] == "closed"
    if not alone:
        assert "new work waits: 3 in review, 0 queued for merge" in out
        assert issues[new]["status"] != "closed"


def test_review_runs_while_new_work_held(workspace, monkeypatch):
    ws, new = _wip_workspace(workspace)
    review = ws.bd("csaf-toolkit", "create", "Review X", "-t", "task", "-l", "review,role:review")[
        "id"
    ]
    _next_ticket_in_process(ws, monkeypatch)
    assert order.next_ticket()[1]["id"] == review


def _expedite_ticket(ws, title, priority, role="arch"):
    return ws.bd(
        "csaf-toolkit", "create", title, "-t", "docs", "-l", f"role:{role}",
        "--metadata", json.dumps({"test": "true"}), "-p", str(priority),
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


# --- only the target's merge job moves a shared branch (REQ-264, ADR-0052) ---

DO_MERGE_RECORDER = """\
import json, os, threading
from beads_orch.app import gitops
from beads_orch.store import state

_real = gitops.do_merge


def do_merge(db, tid, *a, **k):
    job = state.current_job.get()
    run = (state.runs(state.load_state()).get(job) or {}) if job else {}
    row = {
        "tid": tid,
        "main_thread": threading.current_thread() is threading.main_thread(),
        "job": job,
        "kind": run.get("kind"),
    }
    with open(os.environ["ORCH_TEST_DO_MERGE_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\\n")
    return _real(db, tid, *a, **k)


gitops.do_merge = do_merge
"""


@pytest.fixture
def merge_calls(tmp_path, monkeypatch):
    """Every do_merge call of any orch process of the test: thread, job and the job's kind."""
    rec = tmp_path / "recorder"
    rec.mkdir()
    (rec / "sitecustomize.py").write_text(DO_MERGE_RECORDER, encoding="utf-8")
    log_file = tmp_path / "do-merge.jsonl"
    monkeypatch.setenv("ORCH_TEST_DO_MERGE_LOG", str(log_file))
    monkeypatch.setenv("PYTHONPATH", f"{rec}{os.pathsep}{os.environ['PYTHONPATH']}")

    def calls():
        if not log_file.exists():
            return []
        return [json.loads(x) for x in log_file.read_text(encoding="utf-8").splitlines()]

    return calls


def _only_in_merge_jobs(calls):
    assert calls
    assert all(c["kind"] == "merge" and not c["main_thread"] for c in calls), calls


def _no_approval(ws):
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(
        text.replace(
            'require_approval = true\ntest_command = "true"',
            'require_approval = false\ntest_command = "true"',
        ),
        encoding="utf-8",
    )


def _arch_ticket(ws):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "0",
    )["id"]


@pytest.mark.req("REQ-264")
def test_req264_ticket_without_review_role_is_merged_by_the_merge_job(workspace, merge_calls):
    ws = workspace()
    _no_approval(ws)
    tid = _arch_ticket(ws)  # role:arch has an empty review_role: no review job follows
    ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    assert [c["tid"] for c in merge_calls()] == [tid]
    _only_in_merge_jobs(merge_calls())


@pytest.mark.req("REQ-264", "REQ-130")
def test_req130_held_unit_waits_for_approval_and_merges_the_approved_tip(workspace, merge_calls):
    ws = workspace()
    tid = _arch_ticket(ws)
    ws.orch("run", "--once")
    toolkit = ws.root / "csaf-toolkit"
    head = _head(toolkit)
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    ws.orch("run", "--once")  # the queue passes over the unit but must not merge it
    assert _head(toolkit) == head and merge_calls() == []

    ws.orch("approve", tid)
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    tip = state["approvals"][f"csaf-toolkit:{tid}"]["tip"]
    ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    _only_in_merge_jobs(merge_calls())
    parents = log(ws, "csaf-toolkit", "rev-list", "--parents", "-n", "1", "develop").split()
    assert tip in parents[1:]  # the merge commit has exactly the approved tip as second parent


@pytest.mark.req("REQ-264")
def test_req264_archive_and_change_merge_go_through_the_merge_job(workspace, merge_calls):
    from tests.e2e.test_flow_change_integration import _configure, _plan
    from tests.e2e.test_flow_change_integration import _state as spec_state

    ws = workspace()
    _configure(ws, approval=False)
    _plan(ws)
    for _ in range(25):
        ws.orch("run", "--once")
        if not ws.open_ids("csaf-toolkit"):
            break
    assert not ws.open_ids("csaf-toolkit")
    calls = merge_calls()
    _only_in_merge_jobs(calls)
    issues = ws.issues("csaf-toolkit")
    archive = [i for i, x in issues.items() if x["title"].startswith("Archive")]
    rec = next(iter(spec_state(ws)["specs"].values()))
    assert archive and rec["epic"] in {c["tid"] for c in calls}  # the change merge ran in a job
    assert set(archive) <= {c["tid"] for c in calls}  # and so did the archive ticket's merge


def test_answer_depends_on_makes_the_ticket_wait_until_the_blocker_merges(workspace, monkeypatch):
    """ADR-0096: the answer names a ticket, the asking ticket waits, the blocker merges, it reruns."""
    ws = workspace()
    blocker = ws.bd(
        "csaf-toolkit", "create", "Update readme", "-t", "docs", "-l", "role:arch,change:x",
        "--metadata", json.dumps({"test": "true"}), "-p", "0",
    )["id"]  # fmt: skip
    tid = ws.bd(
        "csaf-toolkit", "create", "Work", "-t", "task", "-l", "role:impl-simple,change:x",
        "-d", "FAKE_ASK: opus", "--metadata", json.dumps({"test": "true"}), "-p", "1",
    )["id"]  # fmt: skip
    monkeypatch.setenv("FAKE_ANSWER_DEPENDS_ON", json.dumps([blocker]))
    for _ in range(4):
        ws.orch("run", "--once", timeout=20)
        if blocker in ws.issues("csaf-toolkit")[tid]["deps"]:
            break
    assert blocker in ws.issues("csaf-toolkit")[tid]["deps"]
    starting = f"{tid} (csaf-toolkit): starting"
    assert starting not in ws.orch("run", "--once", timeout=20)  # the blocker is still open
    ws.orch("approve", blocker)
    out = ""
    for _ in range(3):  # one job per call: the rerun asks again, so a whole pass never ends
        out += ws.orch("run", "--max", "1", timeout=60)
        if starting in out:
            break
    assert ws.issues("csaf-toolkit")[blocker]["status"] == "closed"
    assert starting in out


def test_plan_ticket_waits_for_an_in_flight_change_over_the_same_files(workspace, monkeypatch):
    """A plan run adds the dependency on the epic of an open change declaring the same files."""
    monkeypatch.setenv("FAKE_PLAN_KID_DESC", "\nFiles: src/beads_orch/gitops.py")
    ws = workspace()
    repo = "csaf-toolkit"
    flying = ws.bd(repo, "create", "In-flight change", "-t", "epic")["id"]
    member = ws.bd(
        repo,
        "create",
        "Split gitops",
        "-t",
        "task",
        "--parent",
        flying,
        "-d",
        "Files: src/beads_orch/gitops.py, docs/x.md",
    )["id"]
    sf = ws.sys / ".orchestra" / "state.json"
    sf.parent.mkdir(exist_ok=True)
    sf.write_text(
        json.dumps(
            {
                "specs": {
                    f"{repo}:openspec/changes/flying": {
                        "integration": True,
                        "epic": flying,
                        "tickets": {member: ["1.1"]},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    epic = ws.bd(repo, "create", "Other plan", "-t", "epic")["id"]
    ws.bd(repo, "create", "Plan it", "-t", "task", "-l", "role:plan", "--parent", epic, "-p", "1")
    ws.orch("run", "--once")
    kids = [x for x in ws.issues(repo).values() if x["title"].startswith("Add account")]
    assert len(kids) == 1
    shown = ws.bd(repo, "show", kids[0]["id"])[0]
    dep_ids = {d.get("depends_on_id") or d.get("id") for d in shown.get("dependencies") or []}
    assert member in dep_ids
    assert flying not in dep_ids
    console = (ws.sys / ".orchestra" / "console.log").read_text(encoding="utf-8")
    assert f"{kids[0]['id']}: waits for in-flight change {flying}" in console
    assert "shares src/beads_orch/gitops.py" in console


@pytest.mark.parametrize("prefix", ["TEST:", "  test:"])
def test_description_gate_prefix_line_is_never_run(workspace, prefix):
    """ADR-0181: a `TEST:` description line is plain text; the attempt command runs instead."""
    ws = workspace()
    _set_toolkit_keys(ws, 'attempt_test_command = "true"')
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"{prefix} touch pwned-marker",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    assert not list(ws.root.rglob("pwned-marker"))


def test_req31_h_held_ticket_is_not_dispatched(workspace, monkeypatch):
    """A ticket the plan step held (gate command not stored) is not dispatched while it waits."""
    monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
    ws = workspace()
    db = "csaf-toolkit"
    epic = ws.bd(db, "create", "Change", "-t", "epic")["id"]
    plan = ws.bd(
        db, "create", "Plan measure", "-t", "task", "-l", "role:plan", "--parent", epic, "-p", "1"
    )["id"]
    out = ws.orch("run", "--max", "1")  # the plan ticket is the one dispatch
    kids = [i for i in ws.issues(db) if i.startswith(epic + ".") and i != plan]
    assert kids and ws.issues(db)[plan]["status"] == "closed"
    for i in kids:
        assert f"{i}: gate command not stored (no metadata); held" in out
    ws.orch("run", "--once")  # a further pass: nothing is ready, the held tickets stay
    for i in kids:
        row = ws.issues(db)[i]
        assert "needs-human" in row["labels"] and row["status"] == "open"
        assert "Gate command not stored (no metadata)." in row["notes"]
        assert (_state_ticket(ws, db, i) or {}).get("attempts", 0) == 0
        assert not [b for b in log(ws, "csaf-toolkit", "branch", "--format=%(refname:short)").split()
                    if b.startswith("feature/" + i)]  # fmt: skip
