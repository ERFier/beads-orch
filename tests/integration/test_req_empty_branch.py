"""REQ-101 (g), (h) and REQ-113 (f): a ticket whose branch equals its target closes unreviewed.

Run through the real `orch` with the fakes. A prompt containing `FAKE_NO_CHANGE` makes the fake
agent leave the branch untouched; the plugin records `closed_unchanged` and has a raising handler.
"""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_flow_change_integration import BRANCH, REPO, _configure, _git, _plan, _titled

HOOKS = """
import json
from pathlib import Path
from beads_orch.hooks import on

OUT = Path(__file__).with_name("seen.jsonl")

@on("closed_unchanged")
def raises(**kw):
    raise RuntimeError("closed boom")

@on("closed_unchanged")
def records(db, ticket, target, **kw):
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps({"db": db, "id": ticket["id"], "target": target}) + "\\n")
"""
NO_GATE = (
    '\n[roles.no-gate-impl]\nlevel = "repo"\nkind = "work"\ntool = "fake"\n'
    'prompt = "worker.md"\nrun_tests = false\nreview_role = "review"\n'
)


def _seen(ws):
    f = ws.sys / "plugins" / "seen.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def _workspace(workspace, extra_roles=""):
    ws = workspace(plugin_files=["plugins/hooks.py"], extra_roles=extra_roles)
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "hooks.py").write_text(HOOKS, encoding="utf-8")
    return ws


def _noop(ws, title="Do nothing", role="impl-simple", test="true"):
    return ws.bd(
        REPO,
        "create",
        title,
        "-t",
        "task",
        "-l",
        f"role:{role}",
        "-d",
        f"TEST: {test}\nFAKE_NO_CHANGE",
        "-p",
        "1",
    )["id"]


def _branches(ws, tid):
    return _git(ws, "branch", "--list", f"*{tid}*")


def _ticket_state(ws, tid):
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    return state["tickets"][f"{REPO}:{tid}"]


def _reviews(ws):
    return _titled(ws, "Review")


def test_req101_g_unchanged_member_closes_without_review(workspace):
    ws = _workspace(workspace)
    _configure(ws)
    _plan(ws)
    ws.orch("run", "--once", "--max", "1")  # the plan ticket creates the members
    path = ws.root / REPO / ".beads" / "db.json"
    db = json.loads(path.read_text(encoding="utf-8"))
    members = [i for i, x in db["i"].items() if x["title"].startswith("Implement spec task")]
    for i in members:
        db["i"][i]["description"] += "\nFAKE_NO_CHANGE"
    path.write_text(json.dumps(db), encoding="utf-8")
    develop = _git(ws, "rev-parse", "refs/heads/develop")
    out = ""
    for _ in range(8):
        out += ws.orch("run", "--once", "--max", "1")
        done = [x for x in _titled(ws, "Implement spec task").values() if x["status"] == "closed"]
        if done:
            break
    (first,) = done[:1]
    assert first["close_reason"].startswith("no change: already on feature/add-json-export")
    assert not _reviews(ws) and "ready-to-merge" not in first["labels"]
    assert "closed without review" in out
    assert _git(ws, "rev-parse", f"refs/heads/{BRANCH}") == develop
    assert _git(ws, "rev-parse", "refs/heads/develop") == develop
    assert not _branches(ws, first["id"])
    assert {"db": REPO, "id": first["id"], "target": BRANCH} in _seen(ws)


@pytest.mark.parametrize("gate", ["fails", "no-gate-role"])
def test_req101_h_attempt_gate_decides(workspace, gate):
    ws = _workspace(workspace, NO_GATE)
    if gate == "fails":
        tid = _noop(ws, test="false")
    else:
        tid = _noop(ws, role="no-gate-impl")
    ws.orch("run", "--once", "--max", "1")
    issue = ws.issues(REPO)[tid]
    assert issue["status"] != "closed" and not _seen(ws)
    if gate == "fails":
        assert _ticket_state(ws, tid)["attempts"] == 1
        assert _branches(ws, tid)
    else:
        assert len(_reviews(ws)) == 1 and "awaiting-review" in issue["labels"]


def test_req113_f_raising_closed_unchanged_handler(workspace):
    ws = _workspace(workspace)
    first, second = _noop(ws, "Do nothing one"), _noop(ws, "Do nothing two")
    out = ws.orch("run", "--once")
    issues = ws.issues(REPO)
    assert issues[first]["status"] == issues[second]["status"] == "closed"
    assert "hook raises for closed_unchanged failed" in out and "closed boom" in out
    assert {x["id"] for x in _seen(ws)} == {first, second}
