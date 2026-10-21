"""orch approve records an approval bound to the branch tip and does nothing else (ADR-0030)."""

from __future__ import annotations

import json
import re
import subprocess

import pytest

DB = "csaf-toolkit"
BRANCH = "feature/work"
WRITE_VERBS = {"create", "update", "close", "label", "dep", "remember", "comment"}


def _git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return r.stdout.strip()


def _state(ws):
    return ws.sys / ".orchestra" / "state.json"


def _read(ws):
    f = _state(ws)
    return json.loads(f.read_text()) if f.exists() else {}


def _write(ws, **sections):
    s = _read(ws) | sections
    _state(ws).parent.mkdir(exist_ok=True)
    _state(ws).write_text(json.dumps(s))


def _ticket(ws, labels, *, branch=True, epic=False):
    repo = ws.root / DB
    tid = ws.bd(
        DB,
        "create",
        "Work",
        "-t",
        "epic" if epic else "task",
        "-l",
        ",".join(labels),
        "-p",
        "1",
    )["id"]
    if branch:
        _git(repo, "branch", BRANCH, "main")
    if epic:
        _write(
            ws,
            specs={
                f"{DB}:openspec/changes/c": {
                    "epic": tid,
                    "integration_branch": BRANCH,
                    "change_merge": "pending",
                }
            },
        )
    else:
        _write(ws, tickets={f"{DB}:{tid}": {"branch": BRANCH}})
    return tid


@pytest.fixture
def ws(workspace, monkeypatch, tmp_path):
    w = workspace()
    w.log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(w.log))
    return w


def _verbs(ws):
    if not ws.log.exists():
        return []
    return [json.loads(x)["argv"][:2] for x in ws.log.read_text().splitlines()]


@pytest.mark.parametrize(
    "case",
    ["ready", "not-ready", "unknown", "no-branch", "repeat", "held", "epic"],
)
def test_approve_records_tip_and_changes_nothing_else(ws, case):
    repo = ws.root / DB
    labels = {
        "not-ready": ["role:implementer"],
        "held": ["ready-to-merge", "needs-human"],
    }.get(case, ["ready-to-merge"])
    tid = _ticket(ws, labels, branch=case != "no-branch", epic=case == "epic")
    if case == "unknown":
        tid = "nope-1"
    refs = _git(repo, "for-each-ref", "refs/heads")
    first = ws.orch("approve", tid) if case == "repeat" else ""
    if case == "repeat":
        assert f"{tid}: approved;" in first
    ws.log.unlink(missing_ok=True)
    before = _read(ws).get("approvals", {})
    out = ws.orch("approve", tid)
    entries = _read(ws).get("approvals", {})
    assert _git(repo, "for-each-ref", "refs/heads") == refs
    if case in {"not-ready", "unknown"}:
        assert f"{tid}: not ready to merge, skipped." in out and not entries
        return
    if case == "no-branch":
        assert f"{tid}: cannot read the tip of feature/" in out and not entries
        return
    (entry,) = entries.values()
    assert list(entries) == [f"{DB}:{tid}"]
    assert set(entry) == {"by", "at", "tip"} and entry["by"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", entry["at"])
    assert entry["tip"] == _git(repo, "rev-parse", BRANCH) and len(entry["tip"]) == 40
    if case == "repeat":
        assert f"{tid}: already approved by {entry['by']} at {entry['at']};" in out
        assert entries == before
        assert not [v for v in _verbs(ws) if v[0] in WRITE_VERBS]
        return
    assert f"{tid}: approved; orch run merges it at its next pass." in out
    removed = [v for v in _verbs(ws) if v[0] == "label"]
    writes = [v for v in _verbs(ws) if v[0] in WRITE_VERBS]
    assert writes == removed == ([["label", "remove"]] if case == "held" else [])
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]
    assert "ready-to-merge" in ws.issues(DB)[tid]["labels"]
    assert _read(ws).get("tickets", {}).get(f"{DB}:{tid}", {}).get("branch", BRANCH) == BRANCH
