"""REQ-41 (a)-(f) and REQ-42 (a)-(d): open descendants hold dispatch and merge, offline."""

from __future__ import annotations

import subprocess

import pytest

from beads_orch.app.agents import render
from beads_orch.platform.config import C
from tests.e2e.test_flow import _next_ticket_in_process, _parent_with_children, _state_ticket

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"


def _create(ws, title, *args):
    return ws.bd(DB, "create", title, "-t", "task", *args)["id"]


# ------------------------------------------------------------------ REQ-41


def test_req41_a_replan_children_hold_then_dispatch_as_impl_complex(workspace, monkeypatch):
    """Scenario: Replan with sub-tickets (the original waits, then runs as impl-complex)."""
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    ws = workspace()
    root = _create(ws, "Root")  # no role: never dispatched itself
    first = _create(ws, "First", "--parent", root)
    ws.bd(DB, "close", first)
    tid = _create(
        ws,
        "Add broken thing",
        "--parent",
        root,
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "false"}',
    )
    assert tid == f"{root}.2"
    out = ws.orch("run", "--max", "5")
    assert "escalated impl-complex → replan" in out
    kids = [f"{tid}.1", f"{tid}.2"]
    assert all(ws.issues(DB)[k]["status"] != "closed" for k in kids)
    before = _state_ticket(ws, DB, tid)
    held = ws.orch("run", "--once")
    assert f"{tid}: held by open sub-tickets: {kids[0]}, {kids[1]}" in held
    assert ws.issues(DB)[tid]["status"] == "open"
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]
    assert _state_ticket(ws, DB, tid) == before
    ws.bd(DB, "close", kids[0])
    assert _state_ticket(ws, DB, tid) == before
    ws.orch("run", "--once")
    assert _state_ticket(ws, DB, tid) == before, "one open child still holds the ticket"
    ws.bd(DB, "close", kids[1])
    ws.orch("run", "--once")  # no human step in between
    assert "role:impl-complex" in ws.issues(DB)[tid]["labels"]
    assert _state_ticket(ws, DB, tid) != before


def test_req41_b_open_sibling_with_same_digits_does_not_hold(workspace, monkeypatch):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    root = _create(ws, "Root")
    tid = None
    for n in range(1, 21):
        if n == 2:
            tid = _create(
                ws,
                "Held?",
                "--parent",
                root,
                "-l",
                "role:impl-simple",
                "--metadata",
                '{"test": "true"}',
            )
            ws.bd(DB, "update", tid, "--status", "open")
        else:
            other = _create(ws, f"Sibling {n}", "--parent", root)
            if n != 20:
                ws.bd(DB, "close", other)
    assert tid == f"{root}.2"
    assert f"{root}.20" in ws.open_ids(DB)
    got = loop.next_ticket()[1]
    assert got is not None and got["id"] == tid


def test_req41_c_hold_log_once_per_child_set(workspace, monkeypatch, capsys):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    tid = _parent_with_children(ws, 1)
    for _ in range(3):
        assert loop.next_ticket()[1] is None
    out = capsys.readouterr().out
    assert out.count(f"{tid}: held by open sub-tickets: {tid}.1\n") == 1
    ws.bd(DB, "create", "Kid 2", "-t", "task", "--parent", tid, "--metadata", '{"test": "true"}')
    for _ in range(2):
        assert loop.next_ticket()[1] is None
    out = capsys.readouterr().out
    assert out.count(f"{tid}: held by open sub-tickets: {tid}.1, {tid}.2\n") == 1


def test_req41_c_hold_log_truncates_long_child_lists(workspace, monkeypatch, capsys):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    _parent_with_children(ws, 22)
    assert loop.next_ticket()[1] is None
    out = capsys.readouterr().out
    assert "(+2 more)" in out
    line = next(x for x in out.splitlines() if "held by open sub-tickets" in x)
    shown = line.split("sub-tickets: ", 1)[1].split(" (+")[0].split(", ")
    assert len(shown) == 20 and shown == sorted(shown)


def test_req41_d_epic_with_open_children_is_not_skipped(workspace, monkeypatch):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    epic = ws.bd(
        DB, "create", "Epic", "-t", "epic", "-l", "role:arch", "--metadata", '{"test": "true"}'
    )["id"]
    _create(ws, "Kid", "--parent", epic)
    # the fake `bd ready` never lists epics (like a bd that hides them): offer it explicitly
    monkeypatch.setattr("beads_orch.app.loop.order.ready", lambda db: [{"id": epic}])
    assert epic in [x["id"] for x in loop.open_issues(DB)]
    got = loop.next_ticket()[1]
    assert got is not None and got["id"] == epic


def test_req41_e_list_failure_does_not_dispatch_held_candidate(workspace, monkeypatch):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    tid = _parent_with_children(ws, 1)
    monkeypatch.setenv("FAKE_BD_FAIL", "list")
    with pytest.raises((subprocess.CalledProcessError, RuntimeError)):
        loop.next_ticket()
    assert ws.issues(DB)[tid]["status"] == "open"
    assert "in_progress" not in {x["status"] for x in ws.issues(DB).values()}


def test_req41_f_replanner_prompt_has_no_dep_add_on_the_ticket(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    rendered = render({"prompt": "replanner.md"}, DB, TICKET="x-1")
    assert "bd dep add $TICKET" not in rendered
    assert "bd dep add x-1" not in rendered
    assert "bd dep add <later> <earlier>" in rendered


# ------------------------------------------------------------------ REQ-42


def _develop(ws):
    return subprocess.run(
        ["git", "rev-parse", "develop"],
        cwd=ws.root / DB,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _ready_ticket(ws, tmp_path):
    """A ready-to-merge ticket; afterwards the merge gate command writes a marker file."""
    tid = ws.bd(
        DB,
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        '{"test": "true"}',
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues(DB)[tid]["labels"]
    marker = tmp_path / "merge-gate-ran"
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'test_command = "true"', f'test_command = "touch {marker}"', 1
        ),
        encoding="utf-8",
    )
    return tid, marker


def _held_asserts(ws, tid, kid, marker, before_head, attempts, out):
    i = ws.issues(DB)[tid]
    assert i["status"] != "closed"
    assert "ready-to-merge" in i["labels"] and "needs-human" in i["labels"]
    assert _develop(ws) == before_head
    assert not marker.exists()
    assert _state_ticket(ws, DB, tid)["attempts"] == attempts
    assert kid in out
    notify = out[out.index("NOTIFY Merge blocked") :]
    assert kid in notify


def test_req42_a_approve_with_open_child_holds_the_merge(workspace, tmp_path):
    ws = workspace()
    tid, marker = _ready_ticket(ws, tmp_path)
    attempts = _state_ticket(ws, DB, tid)["attempts"]
    kid = _create(ws, "Follow-up", "--parent", tid)
    head = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" not in out
    _held_asserts(ws, tid, kid, marker, head, attempts, out)
    assert "role:arch" in ws.issues(DB)[tid]["labels"]


def test_req42_b_closed_child_and_cleared_hold_merges(workspace, tmp_path):
    ws = workspace()
    tid, marker = _ready_ticket(ws, tmp_path)
    kid = _create(ws, "Follow-up", "--parent", tid)
    ws.approve_and_run(tid)
    ws.bd(DB, "close", kid)
    ws.bd(DB, "label", "remove", tid, "needs-human")
    head = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" in out
    i = ws.issues(DB)[tid]
    assert i["status"] == "closed"
    assert "ready-to-merge" not in i["labels"] and "needs-human" not in i["labels"]
    assert _develop(ws) != head
    assert marker.exists()


def test_req42_c_pending_merge_without_approval_holds_not_sends_back(workspace, tmp_path):
    ws = workspace()
    tid, marker = _ready_ticket(ws, tmp_path)
    attempts = _state_ticket(ws, DB, tid)["attempts"]
    kid = _create(ws, "Follow-up", "--parent", tid)
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            "require_approval = true", "require_approval = false", 1
        ),
        encoding="utf-8",
    )
    head = _develop(ws)
    out = ws.orch("run", "--once")
    _held_asserts(ws, tid, kid, marker, head, attempts, out)
    assert "sent back" not in out


def test_req42_d_list_failure_during_approve_does_not_merge(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid, marker = _ready_ticket(ws, tmp_path)
    head = _develop(ws)
    ws.orch("approve", tid)
    monkeypatch.setenv("FAKE_BD_FAIL", "list")
    out = ws.orch("run", "--once", check=False)
    assert "No module named" not in out
    assert "CalledProcessError" in out and "'list', '--limit'" in out
    assert "merged into" not in out
    assert _develop(ws) == head
    assert not marker.exists()
    assert ws.issues(DB)[tid]["status"] != "closed"
