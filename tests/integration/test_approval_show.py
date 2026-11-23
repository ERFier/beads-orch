"""`orch status` and `orch pending` show stored approval decisions (ADR-0024 Decision 7)."""

from __future__ import annotations

import json
import subprocess

import pytest

pytestmark = pytest.mark.component("tracker")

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


UNREADABLE = "   tip unreadable"


def _needs(tid):
    return f"   needs your approval → orch approve {tid}"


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
    assert lines[i + 1] == f"     {tid}: needs your approval → orch approve {tid}"
    assert lines[i + 2] == f"     {tid}: {DECISION}"
    assert f.read_text(encoding="utf-8") == before


def test_status_no_line_for_non_human_or_missing_entry(workspace):
    ws = workspace()
    a, b = _ticket(ws), _ticket(ws)
    _state(ws, a, _entry(human=False))
    lines = ws.orch("status").splitlines()
    i = lines.index(f"   Ready to merge: {a}, {b}")
    assert lines[i + 1] == f"     {a}: needs your approval → orch approve {a}"
    assert lines[i + 2] == f"     {b}: needs your approval → orch approve {b}"
    assert not any(DECISION in line for line in lines)


def test_pending_done_summary(workspace):
    ws = workspace()
    tid = _ticket(ws)
    f = _state(ws, tid, _entry(), {"status": "done", "text": "one\ntwo"})
    before = f.read_text(encoding="utf-8")
    out = _after(ws.orch("pending"), tid)
    assert out[:7] == [
        f"{tid} ({REPO}): Tighten the gate shell",
        _needs(tid),
        UNREADABLE,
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
    assert _after(ws.orch("pending"), tid)[4] == "   Summary not written yet."
    _state(ws, tid, _entry(), {"status": "failed", "reason": "no valid result"})
    assert _after(ws.orch("pending"), tid)[4] == "   No summary available (no valid result)."
    _state(ws, tid, _entry(), {"status": "skipped", "reason": "disabled"})
    assert _after(ws.orch("pending"), tid)[4] == "   No summary available (disabled)."


def test_pending_missing_or_invalid_summary(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _state(ws, tid, _entry(human=True))
    assert _after(ws.orch("pending"), tid)[4] == "   Summary not written yet."
    _state(ws, tid, _entry(human=True), {"status": 5})
    assert _after(ws.orch("pending"), tid)[4] == "   Summary not written yet."
    _state(ws, tid, _entry(human=False))
    assert _after(ws.orch("pending"), tid)[4:] == []


def test_pending_mode_true_has_no_extra_lines(workspace):
    ws = workspace()
    tid = _ticket(ws)
    assert ws.orch("pending").splitlines() == [
        f"{tid} ({REPO}): Tighten the gate shell",
        _needs(tid),
        UNREADABLE,
    ]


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
APPROVED = "approved by alice at 2026-10-21T10:00:00Z (tip bbbbbbbbbbbb), merges at the next pass of orch run"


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
    assert lines[i + 1 :][:3] == [
        f"     {tid}: needs your approval → orch approve {tid}",
        f"     {tid}: {DECISION}",
        f"     {tid}: {APPROVED}",
    ]
    out = _after(ws.orch("pending"), tid)
    assert out[:5] == [
        f"{tid} ({REPO}): Tighten the gate shell",
        _needs(tid),
        UNREADABLE,
        f"   {APPROVED}",
        f"   {DECISION}",
    ]


@pytest.mark.parametrize("labels", ["ready-to-merge", "ready-to-merge,needs-human"])
def test_change_epic_with_an_approval_for_another_tip_needs_approval_again(workspace, labels):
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
    # The stored approval names another tip than the integration branch has now.
    assert (
        f"  feature/x  change x (epic {epic}): needs your approval → orch approve {epic}"
        in out.splitlines()
    )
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
        assert "approved by x?[2J at t? (tip bbbbbbbbbbbb)," in out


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
    assert "orch approve t-1?[2J" in ws.orch("pending")


def _git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return r.stdout.strip()


def _branch_ticket(ws, branch="feature/work"):
    tid = _ticket(ws)
    _git(ws.root / REPO, "branch", branch, "main")
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"tickets": {f"{REPO}:{tid}": {"branch": branch}}}), encoding="utf-8")
    return tid, f


@pytest.mark.req("REQ-276")
def test_req276_pending_shows_the_tip_before_approval(workspace):
    ws = workspace()
    tid, f = _branch_ticket(ws)
    tip12 = _git(ws.root / REPO, "rev-parse", "feature/work")[:12]
    before = f.read_bytes()
    assert _after(ws.orch("pending"), tid)[:3] == [
        f"{tid} ({REPO}): Tighten the gate shell",
        _needs(tid),
        f"   tip {tip12}",
    ]
    assert f.read_bytes() == before
    other = _ticket(ws, title="No branch")
    assert _after(ws.orch("pending"), other)[:3] == [
        f"{other} ({REPO}): No branch",
        _needs(other),
        UNREADABLE,
    ]


@pytest.mark.req("REQ-276")
def test_req276_branch_moved_after_the_approval(workspace):
    ws = workspace()
    tid, f = _branch_ticket(ws)
    repo = ws.root / REPO
    old12 = _git(repo, "rev-parse", "feature/work")[:12]
    ws.orch("approve", tid)
    tree = _git(repo, "rev-parse", "feature/work^{tree}")
    new = _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit-tree",
        tree,
        "-p",
        "feature/work",
        "-m",
        "move",
    )
    _git(repo, "update-ref", "refs/heads/feature/work", new)
    before = f.read_bytes()
    out = _after(ws.orch("pending"), tid)
    assert out[2] == f"   tip {new[:12]}"
    assert f"(tip {old12})" in out[3]
    assert f.read_bytes() == before


def _set_branch(ws, repo, tid, branch):
    _git(ws.root / repo, "branch", branch, "main")
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    s = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    s.setdefault("tickets", {})[f"{repo}:{tid}"] = {"branch": branch}
    f.write_text(json.dumps(s), encoding="utf-8")


@pytest.mark.req("REQ-276")
@pytest.mark.parametrize("oid", ["a" * 40, "0123456789ab" + "c" * 52])
def test_req276_tip_is_cut_to_12_for_sha1_and_sha256(workspace, oid):
    ws = workspace()
    tid = _ticket(ws)
    _write(ws, {"approvals": {f"{REPO}:{tid}": APPROVAL | {"tip": oid}}})
    out = ws.orch("pending")
    assert f"(tip {oid[:12]})," in out
    assert oid[:13] not in out


@pytest.mark.req("REQ-276")
def test_req276_non_hex_stored_tip_is_not_shown(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _write(ws, {"approvals": {f"{REPO}:{tid}": APPROVAL | {"tip": "\x1b[2Jevil" + "b" * 40}}})
    for cmd in ("status", "pending"):
        out = ws.orch(cmd)
        assert "\x1b" not in out
        assert "approved by" not in out
        assert "evil" not in out


@pytest.mark.req("REQ-276")
def test_req276_each_pending_row_has_its_own_tip_line(workspace):
    ws = workspace()
    a = _ticket(ws, title="First")
    b = ws.bd("csaf-pipeline", "create", "Second", "-t", "task", "-l", "ready-to-merge")["id"]
    _set_branch(ws, REPO, a, "feature/a")
    _set_branch(ws, "csaf-pipeline", b, "feature/b")
    ws.bd(REPO, "close", ws.bd(REPO, "create", "Gone", "-t", "task", "-l", "ready-to-merge")["id"])
    out = ws.orch("pending").splitlines()
    tip_a = _git(ws.root / REPO, "rev-parse", "feature/a")[:12]
    tip_b = _git(ws.root / "csaf-pipeline", "rev-parse", "feature/b")[:12]
    assert out[out.index(f"{a} ({REPO}): First") + 2] == f"   tip {tip_a}"
    assert out[out.index(f"{b} (csaf-pipeline): Second") + 2] == f"   tip {tip_b}"
    closed = [i for i, line in enumerate(out) if "(closed" in line]
    assert len(closed) == 1
    assert not out[closed[0] + 1 :] or not out[closed[0] + 1].startswith("   tip")
    assert sum(line.startswith("   tip") for line in out) == 2


@pytest.mark.req("REQ-276")
def test_req276_pending_runs_no_writing_git_command(workspace, monkeypatch, tmp_path):
    import shutil

    ws = workspace()
    tid, _ = _branch_ticket(ws)
    real = shutil.which("git")
    shim = tmp_path / "gitshim"
    shim.mkdir()
    log = tmp_path / "git.log"
    (shim / "git").write_text(f'#!/bin/sh\necho "$@" >> {log}\nexec {real} "$@"\n')
    (shim / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}:" + __import__("os").environ["PATH"])
    refs = _git(ws.root / REPO, "for-each-ref")
    out = ws.orch("pending")
    assert f"{tid} ({REPO})" in out
    assert _git(ws.root / REPO, "for-each-ref") == refs
    cmds = log.read_text().splitlines()
    assert cmds, "the shim saw no git call"
    for line in cmds:
        words = line.split()
        assert not {"update-ref", "checkout", "merge", "commit", "branch", "fetch"} & set(words)


@pytest.mark.req("REQ-276")
def test_req276_branch_deleted_after_the_approval(workspace):
    ws = workspace()
    tid, f = _branch_ticket(ws)
    repo = ws.root / REPO
    old12 = _git(repo, "rev-parse", "feature/work")[:12]
    ws.orch("approve", tid)
    _git(repo, "branch", "-D", "feature/work")
    out = _after(ws.orch("pending"), tid)
    assert out[2] == UNREADABLE
    assert f"(tip {old12})" in out[3]
