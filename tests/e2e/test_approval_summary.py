"""The review summary of a merge waiting under the approval policy (ADR-0024 Decision 4)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from tests.e2e.test_approval_policy import _entry, _notes, _passes, _ticket, _ws
from tests.e2e.test_flow_change_integration import REPO, _git, _state

pytestmark = pytest.mark.component("tracker")

SUMMARY_ROLE = (
    '\n[roles.summary]\nlevel = "repo"\nkind = "summary"\ntool = "fake"\nprompt = "summary.md"\n'
)
SENSITIVE = "role:impl-simple,security-sensitive"


def _agent_roles(ws):
    f = ws.sys / ".orchestra" / "runs.jsonl"
    if not f.exists():
        return []
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    return [r["role"] for r in rows if r["type"] == "agent"]


def _summary(ws, tid):
    return _entry(ws, tid)["approval_summary"]


def _comments(ws, tid):
    return [c["text"] for c in ws.issues(REPO)[tid].get("comments", [])]


def _summary_dirs(ws):
    return list(ws.root.glob("**/_summary-*"))


def test_summary_runs_once_and_is_shown_commented_and_notified(workspace, tmp_path):
    ws, notes = _ws(workspace, tmp_path, table=SUMMARY_ROLE)
    tid = _ticket(ws, "Update readme", SENSITIVE)
    _passes(ws, 5)
    assert _agent_roles(ws).count("summary") == 1
    sm = _summary(ws, tid)
    assert sm["status"] == "done" and sm["tool"] == "fake" and sm["tip"]
    assert sm["text"].startswith(f"Changed: fake change of {tid}")
    pending = ws.orch("pending")
    assert "Summary (agent-written, not used for the decision):" in pending
    assert "Risk: none found" in pending
    (comment,) = _comments(ws, tid)
    assert comment.startswith("Review summary (agent-written, not used for the approval decision)")
    (sent,) = _notes(notes)
    assert sent["text"].splitlines() == [
        f"{tid} Update readme ({REPO})",
        "score 40/40; rules: label:security-sensitive",
        f"Changed: fake change of {tid}",
        "Risk: none found",
        "Third line",
        f"→ orch approve {tid}",
    ]
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    assert _summary_dirs(ws) == []
    _passes(ws, 2)
    assert _agent_roles(ws).count("summary") == 1


def test_a_moved_branch_tip_gets_a_new_decision_and_one_new_summary(workspace, tmp_path):
    ws, _ = _ws(workspace, tmp_path, table=SUMMARY_ROLE)
    tid = _ticket(ws, "Update readme", SENSITIVE)
    _passes(ws, 5)
    first = _summary(ws, tid)
    assert first["status"] == "done"
    branch = _state(ws)["tickets"][f"{REPO}:{tid}"]["branch"]
    tree = _git(ws, "rev-parse", f"{branch}^{{tree}}")
    new = _git(ws, "commit-tree", tree, "-p", branch, "-m", "Rework")
    _git(ws, "update-ref", f"refs/heads/{branch}", new)
    path = ws.sys / ".orchestra" / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    del state["tickets"][f"{REPO}:{tid}"]["approval"]
    path.write_text(json.dumps(state), encoding="utf-8")
    _passes(ws, 4)
    second = _summary(ws, tid)
    assert second["status"] == "done" and second["tip"] == new != first["tip"]
    assert _agent_roles(ws).count("summary") == 2
    assert _summary_dirs(ws) == []


def test_console_notification_indents_every_summary_line(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace("require_approval = true\n", 'require_approval = "policy"\n', 1)
    toml.write_text(text + SUMMARY_ROLE, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Policy", repo="sys")
    tid = _ticket(ws, "Update readme", SENSITIVE)
    out = _passes(ws, 5)
    lines = out.splitlines()
    assert any(x.startswith("    Risk: none found") for x in lines)
    assert not any(x.startswith(("Changed:", "Risk:", "Third line")) for x in lines)
    assert f"    \u2192 orch approve {tid}" in lines


def test_a_waiting_unit_gets_its_summary_once_a_role_is_added(workspace, tmp_path):
    ws, _ = _ws(workspace, tmp_path, table="")
    tid = _ticket(ws, "Update readme", SENSITIVE)
    _passes(ws, 5)
    assert _summary(ws, tid)["reason"] == "no summary role configured"
    assert "No summary available (no summary role configured)." in ws.orch("pending")
    toml = ws.sys / "orch.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + SUMMARY_ROLE, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Add summary role", repo="sys")
    assert "no summary role configured" not in ws.orch("pending")
    _passes(ws, 1)
    assert _summary(ws, tid)["status"] == "done"
    assert _agent_roles(ws).count("summary") == 1
    _passes(ws, 2)
    assert _agent_roles(ws).count("summary") == 1


def _pause_provider(ws, provider):
    f = ws.sys / ".orchestra" / "state.json"
    state = json.loads(f.read_text(encoding="utf-8"))
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    state.setdefault("paused", {})[provider] = {
        "until": until,
        "cls": "quota",
        "detail": "limit",
        "step": 0,
        "notified": True,
        "expired": False,
    }
    f.write_text(json.dumps(state), encoding="utf-8")


def test_a_summary_skipped_by_a_paused_provider_runs_once_after_unpause(workspace, tmp_path):
    ws, notes = _ws(workspace, tmp_path, table="")
    tid = _ticket(ws, "Update readme", SENSITIVE)
    _passes(ws, 5)
    toml = ws.sys / "orch.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + SUMMARY_ROLE, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Add summary role", repo="sys")
    _pause_provider(ws, "fake")
    before = len(_notes(notes))
    _passes(ws, 1)
    assert _summary(ws, tid)["reason"] == "no available tool (provider paused)"
    once = len(_notes(notes))
    assert once == before + 1
    _passes(ws, 3)
    assert len(_notes(notes)) == once  # the unchanged paused skip sends nothing more
    assert _agent_roles(ws).count("summary") == 0
    ws.orch("unpause")
    _passes(ws, 1)
    assert _summary(ws, tid)["status"] == "done"
    assert _agent_roles(ws).count("summary") == 1
    _passes(ws, 2)
    assert _agent_roles(ws).count("summary") == 1


INSTALL_PLUGIN = """
import contextlib
import os

import importlib as _importlib

_KM = [_importlib.import_module("beads_orch.app.kinds." + _n)
       for _n in ("common", "work", "review", "plan", "answer", "rank", "delegate", "summary")]


def _kget(name):
    return next(getattr(m, name) for m in _KM if hasattr(m, name))


def _kset(name, value):
    for m in [m for m in _KM if hasattr(m, name)] or _KM[:1]:
        setattr(m, name, value)
from beads_orch.adapters import agents as _adapter_agents
from beads_orch.app import agents

_orig = agents.install_fingerprint
_wt = _kget("summary_worktree")
_calls = []


def _changed(*a, **k):
    base = _orig(*a, **k)
    if os.path.exists({mark!r}):
        _calls.append(1)
        if len(_calls) > 1:  # the first call is the baseline of the summary run
            return base + (("version", "changed-by-test"),)
    return base


@contextlib.contextmanager
def _mark(*a, **k):
    with _wt(*a, **k) as cwd:
        open({mark!r}, "w").close()
        yield cwd


agents.install_fingerprint = _changed
_adapter_agents.install_fingerprint = _changed
_kset("summary_worktree", _mark)
"""


def test_req19_an_install_change_during_a_summary_stops_the_loop(workspace, tmp_path):
    ws, _ = _ws(workspace, tmp_path, table=SUMMARY_ROLE)
    mark = tmp_path / "mark"
    plugin = ws.sys / "plugins" / "n.py"
    plugin.write_text(
        plugin.read_text(encoding="utf-8") + INSTALL_PLUGIN.format(mark=str(mark)),
        encoding="utf-8",
    )
    tid = _ticket(ws, "Update readme", SENSITIVE)
    out = _passes(ws, 5)
    assert f"installation changed during run of {tid}" in out
    labels = ws.issues(REPO)[tid]["labels"]
    assert "needs-human" not in labels and "ready-to-merge" in labels
    assert _summary(ws, tid)["status"] == "failed"
    assert _summary_dirs(ws) == []
