"""require_approval = "policy" in both merge paths (ADR-0024 Decision 3 and 5), end to end."""

from __future__ import annotations

import json

from tests.e2e.test_flow_change_integration import (
    KEY,
    REPO,
    _configure,
    _drive_to_epic,
    _git,
    _plan,
    _rev,
    _state,
)

NOTIFY_PLUGIN = """
import json
from beads_orch.platform import hooks


@hooks.on("notify")
def record(text, title):
    with open({path!r}, "a", encoding="utf-8") as f:
        f.write(json.dumps({{"text": text, "title": title}}) + "\\n")
"""


def _ws(workspace, tmp_path, approval='"policy"', table="", integration=False, review=True):
    ws = workspace(plugin_files=["plugins/n.py"])
    (ws.sys / "plugins").mkdir()
    notes = tmp_path / "notes.jsonl"
    (ws.sys / "plugins" / "n.py").write_text(NOTIFY_PLUGIN.format(path=str(notes)))
    if integration:
        _configure(ws, approval=True)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace("require_approval = true\n", f"require_approval = {approval}\n", 1)
    if not review:  # no change security review: the change goes on to its change merge
        text = text.replace('security_review_role = "security-review"', 'security_review_role = ""')
    toml.write_text(text + table, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Policy", repo="sys")
    return ws, notes


def _ticket(ws, title, labels="role:impl-simple"):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", labels, "-d", "TEST: true")["id"]


def _passes(ws, n=3):
    return ws.passes(n)


def _notes(path):
    if not path.exists():
        return []
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if r["title"] == "Ready to merge"]


def _entry(ws, tid):
    return _state(ws)["tickets"][f"{REPO}:{tid}"]


def test_policy_low_score_ticket_merges_and_keeps_its_decision(workspace, tmp_path):
    ws, notes = _ws(workspace, tmp_path)
    tid = _ticket(ws, "Update readme")
    out = _passes(ws, 4)
    assert ws.issues(REPO)[tid]["status"] == "closed", out
    merged = out.index(f"{tid}: merged into {REPO}/develop")
    assert out.index(f"{tid}: merged automatically, score 0 < 40") > merged
    assert "waiting for approval" not in out
    assert _notes(notes) == []
    a = _entry(ws, tid)["approval"]
    assert a["human"] is False and a["score"] == 0


def test_policy_security_sensitive_ticket_waits_notifies_once_and_approve_merges(
    workspace, tmp_path
):
    ws, notes = _ws(workspace, tmp_path)
    tid = _ticket(ws, "Update readme", "role:impl-simple,security-sensitive")
    develop = _rev(ws, "develop")
    out = _passes(ws, 4)
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    line = f"{tid}: ready to merge, waiting for approval (score 40/40; rules: label:security-sensitive)"
    assert out.count(line) == 1
    sent = _notes(notes)
    assert len(sent) == 1 and sent[0]["title"] == "Ready to merge"
    assert sent[0]["text"].splitlines() == [
        f"{tid} Update readme ({REPO})",
        "score 40/40; rules: label:security-sensitive",
        "no summary available",
        f"→ orch approve {tid}",
    ]
    assert _rev(ws, "develop") == develop
    out = ws.approve_and_run(tid)
    assert f"merged into {REPO}/develop" in out
    assert ws.issues(REPO)[tid]["status"] == "closed"
    assert _entry(ws, tid)["approval"]["human"] is True


def test_stale_approval_of_a_merged_unit_is_dropped_without_a_removal_line(workspace, tmp_path):
    ws, _notes = _ws(workspace, tmp_path)
    tid = _ticket(ws, "Update readme", "role:impl-simple,security-sensitive")
    _passes(ws, 4)
    assert "merged into" in ws.approve_and_run(tid)
    assert ws.issues(REPO)[tid]["status"] == "closed"
    # the entry a pass saved while the merge ran (the field report's race): the unit is closed
    path = ws.sys / ".orchestra" / "state.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    entry = {"by": "alice", "at": "2026-11-13T00:00:00Z", "tip": "1" * 40}
    data["approvals"] = {f"{REPO}:{tid}": entry}
    path.write_text(json.dumps(data), encoding="utf-8")
    out = ws.orch("run", "--once")
    assert _state(ws)["approvals"] == {}
    assert f"{tid}: stale approval dropped, unit is closed" in out
    assert "approval removed" not in out


def test_policy_change_with_a_sensitive_ticket_waits_for_approve_of_the_epic(workspace, tmp_path):
    ws, notes = _ws(workspace, tmp_path, integration=True, review=False)
    _plan(ws)
    ws.orch("run", "--max", "1")  # the planner creates the member tickets
    members = [x["id"] for x in ws.issues(REPO).values() if x["title"].startswith("Implement")]
    assert members
    ws.bd(REPO, "label", "add", members[0], "security-sensitive")
    develop = _rev(ws, "develop")
    epic = _drive_to_epic(ws)
    eid = epic["id"]
    assert "ready-to-merge" in epic["labels"] and _rev(ws, "develop") == develop
    _passes(ws, 2)
    assert _rev(ws, "develop") == develop
    assert _entry(ws, eid)["approval"]["human"] is True
    sent = [
        n
        for n in _notes(notes)
        if n["text"].startswith(f"{eid} ") and f"({REPO}): change" in n["text"]
    ]
    assert len(sent) == 1
    assert ws.approve_and_run(eid)
    assert ws.issues(REPO)[eid]["status"] == "closed"
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"
    assert _state(ws)["specs"][KEY]["change_merge"] == "merged"
