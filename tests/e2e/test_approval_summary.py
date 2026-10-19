"""The review summary of a merge waiting under the approval policy (ADR-0024 Decision 4)."""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_approval_policy import _entry, _notes, _passes, _ticket, _ws
from tests.e2e.test_flow_change_integration import REPO, _git, _state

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
        f"{tid} ({REPO}): Update readme",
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


def test_a_failed_summary_leaves_the_unit_waiting(workspace, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_SUMMARY_FAIL", "1")
    ws, notes = _ws(workspace, tmp_path, table=SUMMARY_ROLE)
    tid = _ticket(ws, "Update readme", SENSITIVE)
    out = _passes(ws, 5)
    assert f"{tid}: summary failed: no valid result" in out
    sm = _summary(ws, tid)
    assert sm["status"] == "failed" and sm["reason"] == "no valid result"
    issue = ws.issues(REPO)[tid]
    assert issue["status"] != "closed" and "ready-to-merge" in issue["labels"]
    assert "No summary available (no valid result)." in ws.orch("pending")
    assert _comments(ws, tid) == []
    (sent,) = _notes(notes)
    assert "no summary available" in sent["text"].splitlines()
    assert _summary_dirs(ws) == []


@pytest.mark.parametrize(("summary", "reason"), [(5, "no valid result"), ("   ", "empty summary")])
def test_a_summary_that_is_not_text_or_is_blank_fails(workspace, tmp_path, summary, reason):
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import json, os\n"
        'if "**change summarizer**" in p.splitlines()[0]:\n'
        f'    json.dump({{"status": "done", "summary": {summary!r}}}, '
        'open(os.environ["ORCH_RESULT_FILE"], "w"))\n'
        "    EXIT = 0\n",
        encoding="utf-8",
    )
    ws, _notes_file = _ws(workspace, tmp_path, table=SUMMARY_ROLE)
    tid = _ticket(ws, f"Update readme FAKE_HOOK: {hook}", SENSITIVE)
    out = _passes(ws, 5)
    assert f"{tid}: summary failed: {reason}" in out
    sm = _summary(ws, tid)
    assert sm["status"] == "failed" and sm["reason"] == reason and sm["text"] is None
    assert _comments(ws, tid) == []
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]


def test_without_a_summary_role_nothing_runs_and_the_hold_notifies(workspace, tmp_path):
    ws, notes = _ws(workspace, tmp_path)
    tid = _ticket(ws, "Update readme", SENSITIVE)
    out = _passes(ws, 5)
    assert "summary" not in _agent_roles(ws)
    sm = _summary(ws, tid)
    assert sm["status"] == "skipped" and sm["reason"] == "no summary role configured"
    assert f"{tid}: summary skipped: no summary role configured" in out
    (sent,) = _notes(notes)
    assert sent["text"].splitlines()[2] == "no summary available"


def test_a_long_summary_is_cleaned_and_cut(workspace, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_SUMMARY_LONG", "1")
    ws, _ = _ws(workspace, tmp_path, table=SUMMARY_ROLE)
    tid = _ticket(ws, "Update readme", SENSITIVE)
    _passes(ws, 5)
    text = _summary(ws, tid)["text"]
    assert text == "?[31m" + "x" * (4000 - 5) + "\n[cut by orch at 4000 characters]"
    assert "\x1b" not in text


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


def test_mode_true_runs_no_summary(workspace, tmp_path):
    ws, _ = _ws(workspace, tmp_path, approval="true", table=SUMMARY_ROLE)
    tid = _ticket(ws, "Update readme")
    _passes(ws, 5)
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    assert "summary" not in _agent_roles(ws)
    assert "approval_summary" not in _state(ws)["tickets"][f"{REPO}:{tid}"]


INSTALL_PLUGIN = """
import contextlib
import os

from beads_orch import agents, kinds

_orig = agents.install_fingerprint
_wt = kinds.summary_worktree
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
kinds.summary_worktree = _mark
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
