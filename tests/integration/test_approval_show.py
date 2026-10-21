"""`orch status` and `orch pending` show stored approval decisions (ADR-0024 Decision 7)."""

from __future__ import annotations

import json

import pytest

REPO = "csaf-toolkit"
DECISION = (
    "score 55/40; rules: adr-dir:docs/adr; top: contract-files 25, diff-size 18, review-rounds 10"
)


def _entry(human=True, **kw):
    e = {
        "v": 1,
        "human": human,
        "score": 55,
        "threshold": 40,
        "rules": ["adr-dir:docs/adr"],
        "contributions": [
            ["contract-files", 25],
            ["diff-size", 18],
            ["review-rounds", 10],
            ["x", 1],
        ],
        "fingerprint": {"tip": "a" * 40, "config": "c"},
        "error": None,
    }
    return e | kw


def _ticket(ws, title="Tighten the gate shell", labels="ready-to-merge"):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", labels)["id"]


def _state(ws, tid, approval=None, summary=None):
    t = {}
    if approval is not None:
        t["approval"] = approval
    if summary is not None:
        t["approval_summary"] = summary
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"tickets": {f"{REPO}:{tid}": t}}), encoding="utf-8")
    return f


def _after(out, row_prefix):
    lines = out.splitlines()
    i = next(n for n, line in enumerate(lines) if line.startswith(row_prefix))
    return lines[i:]


def test_waiting_ticket_in_status(workspace):
    ws = workspace()
    tid = _ticket(ws)
    f = _state(ws, tid, _entry())
    before = f.read_text(encoding="utf-8")
    lines = ws.orch("status").splitlines()
    i = lines.index(f"   Ready to merge: {tid}")
    assert lines[i + 1] == f"     {tid}: {DECISION}"
    assert f.read_text(encoding="utf-8") == before


def test_status_no_line_for_non_human_or_missing_entry(workspace):
    ws = workspace()
    a, b = _ticket(ws), _ticket(ws)
    _state(ws, a, _entry(human=False))
    lines = ws.orch("status").splitlines()
    i = lines.index(f"   Ready to merge: {a}, {b}")
    assert not lines[i + 1].startswith("     ")


def test_pending_done_summary(workspace):
    ws = workspace()
    tid = _ticket(ws)
    f = _state(ws, tid, _entry(), {"status": "done", "text": "one\ntwo"})
    before = f.read_text(encoding="utf-8")
    out = _after(ws.orch("pending"), tid)
    assert out[:5] == [
        f"{tid} ({REPO}): Tighten the gate shell",
        f"   {DECISION}",
        "   Summary (agent-written, not used for the decision):",
        "     one",
        "     two",
    ]
    assert f.read_text(encoding="utf-8") == before


def test_pending_summary_states(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _state(ws, tid, _entry(), {"status": "pending"})
    assert _after(ws.orch("pending"), tid)[2] == "   Summary not written yet."
    _state(ws, tid, _entry(), {"status": "failed", "reason": "no valid result"})
    assert _after(ws.orch("pending"), tid)[2] == "   No summary available (no valid result)."
    _state(ws, tid, _entry(), {"status": "skipped", "reason": "disabled"})
    assert _after(ws.orch("pending"), tid)[2] == "   No summary available (disabled)."


def test_pending_missing_or_invalid_summary(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _state(ws, tid, _entry(human=True))
    assert _after(ws.orch("pending"), tid)[2] == "   Summary not written yet."
    _state(ws, tid, _entry(human=True), {"status": 5})
    assert _after(ws.orch("pending"), tid)[2] == "   Summary not written yet."
    _state(ws, tid, _entry(human=False))
    assert _after(ws.orch("pending"), tid)[2:] == []


def test_pending_mode_true_has_no_extra_lines(workspace):
    ws = workspace()
    tid = _ticket(ws)
    assert ws.orch("pending").splitlines() == [f"{tid} ({REPO}): Tighten the gate shell"]


def test_pending_cleans_terminal_escapes(workspace):
    ws = workspace()
    tid = _ticket(ws, title="T\x1b[31mred\x1b]52;c;x\x07\r‮")
    closed = _ticket(ws, title="C\x1b[0m")
    ws.bd(REPO, "close", closed)
    entry = _entry(rules=["r\x1b[2J"])
    _state(ws, tid, entry, {"status": "done", "text": "a\x1b]52;c;x\x07b\r\nc‮"})
    for cmd in ("pending", "status"):
        out = ws.orch(cmd)
        assert "\x1b" not in out and "‮" not in out and "\r" not in out
    out = ws.orch("pending")
    assert "     a?]52;c;x?b" in out
    assert "rules: r?[2J" in out


APPROVAL = {"by": "alice", "at": "2026-10-21T10:00:00Z", "tip": "b" * 40}
APPROVED = "approved by alice at 2026-10-21T10:00:00Z, merges at the next pass of orch run"


def _write(ws, state):
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(state), encoding="utf-8")


def test_approved_ticket_in_status_and_pending(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _write(
        ws,
        {
            "approvals": {f"{REPO}:{tid}": APPROVAL},
            "tickets": {f"{REPO}:{tid}": {"approval": _entry()}},
        },
    )
    lines = ws.orch("status").splitlines()
    i = lines.index(f"   Ready to merge: {tid}")
    assert lines[i + 1 :][:2] == [f"     {tid}: {DECISION}", f"     {tid}: {APPROVED}"]
    out = _after(ws.orch("pending"), tid)
    assert out[:3] == [
        f"{tid} ({REPO}): Tighten the gate shell",
        f"   {APPROVED}",
        f"   {DECISION}",
    ]


@pytest.mark.parametrize("labels", ["ready-to-merge", "ready-to-merge,needs-human"])
def test_approved_change_epic_in_status(workspace, labels):
    ws = workspace()
    epic = ws.bd(REPO, "create", "x", "-t", "epic", "-l", labels)["id"]
    _write(
        ws,
        {
            "specs": {
                f"{REPO}:openspec/changes/x": {
                    "integration_branch": "feature/x",
                    "epic": epic,
                    "change_merge": "pending",
                }
            },
            "approvals": {f"{REPO}:{epic}": APPROVAL},
        },
    )
    out = ws.orch("status")
    assert f"  feature/x  change x (epic {epic}): {APPROVED}" in out.splitlines()
    assert "waiting for approval" not in out


def test_approval_fields_are_cleaned(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _write(
        ws,
        {"approvals": {f"{REPO}:{tid}": {"by": "x\x1b[2J", "at": "t\x07", "tip": "b" * 40}}},
    )
    for cmd in ("status", "pending"):
        out = ws.orch(cmd)
        assert "\x1b" not in out and "\x07" not in out
        assert "approved by x?[2J at t?," in out


def test_displayed_ids_are_cleaned_and_cut(workspace):
    ws = workspace()
    tid = _ticket(ws)
    epic = ws.bd(REPO, "create", "x", "-t", "epic", "-l", "ready-to-merge")["id"]
    bad = "t-1\x1b[2J" + "z" * 100
    f = ws.root / REPO / ".beads" / "db.json"
    esc = json.dumps(bad)[1:-1]
    text = f.read_text(encoding="utf-8").replace(tid, esc).replace(epic, esc + "e")
    f.write_text(text, encoding="utf-8")
    _write(
        ws,
        {
            "specs": {
                f"{REPO}:openspec/changes/x": {
                    "integration_branch": "feature/x",
                    "epic": bad + "e",
                    "change_merge": "pending",
                }
            },
            "approvals": {f"{REPO}:{bad}": APPROVAL},
            "tickets": {f"{REPO}:{bad}": {"approval": _entry()}},
        },
    )
    for cmd in ("status", "pending"):
        out = ws.orch(cmd)
        assert "\x1b" not in out
        assert "z" * 81 not in out
        assert "t-1?[2J" in out
