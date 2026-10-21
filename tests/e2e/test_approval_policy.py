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
from beads_orch import hooks


@hooks.on("notify")
def record(text, title):
    with open({path!r}, "a", encoding="utf-8") as f:
        f.write(json.dumps({{"text": text, "title": title}}) + "\\n")
"""


def _ws(workspace, tmp_path, approval='"policy"', table="", integration=False):
    ws = workspace(plugin_files=["plugins/n.py"])
    (ws.sys / "plugins").mkdir()
    notes = tmp_path / "notes.jsonl"
    (ws.sys / "plugins" / "n.py").write_text(NOTIFY_PLUGIN.format(path=str(notes)))
    if integration:
        _configure(ws, approval=True)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace("require_approval = true\n", f"require_approval = {approval}\n", 1)
    toml.write_text(text + table, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Policy", repo="sys")
    return ws, notes


def _ticket(ws, title, labels="role:impl-simple"):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", labels, "-d", "TEST: true")["id"]


def _passes(ws, n=3):
    out = ""
    for _ in range(n):
        out += ws.orch("run", "--once")
    return out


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
        f"{tid} ({REPO}): Update readme",
        "score 40/40; rules: label:security-sensitive",
        "no summary available",
        f"→ orch approve {tid}",
    ]
    assert _rev(ws, "develop") == develop
    out = ws.approve_and_run(tid)
    assert f"merged into {REPO}/develop" in out
    assert ws.issues(REPO)[tid]["status"] == "closed"
    assert _entry(ws, tid)["approval"]["human"] is True


def test_policy_change_with_a_sensitive_ticket_waits_for_approve_of_the_epic(workspace, tmp_path):
    ws, notes = _ws(workspace, tmp_path, integration=True)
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
    sent = [n for n in _notes(notes) if f"{eid} ({REPO}): change" in n["text"]]
    assert len(sent) == 1
    assert ws.approve_and_run(eid)
    assert ws.issues(REPO)[eid]["status"] == "closed"
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"
    assert _state(ws)["specs"][KEY]["change_merge"] == "merged"


def test_policy_low_score_change_merges_with_the_epic_line(workspace, tmp_path):
    ws, _ = _ws(workspace, tmp_path, integration=True)
    _plan(ws)
    develop = _rev(ws, "develop")
    out = ""
    for _ in range(30):
        out += ws.orch("run", "--once")
        if _state(ws)["specs"][KEY].get("done"):
            break
    rec = _state(ws)["specs"][KEY]
    eid = rec["epic"]
    assert rec["change_merge"] == "merged", out
    assert f"{eid}: merged automatically, score " in out
    assert out.index(f"{eid}: change ") < out.index(f"{eid}: merged automatically")
    assert _rev(ws, "develop") != develop
    assert _entry(ws, eid)["approval"]["human"] is False


def test_policy_held_unit_stays_held_after_the_threshold_is_raised(workspace, tmp_path):
    table = "\n[repos.csaf-toolkit.approval]\nthreshold = 0\n"
    ws, _ = _ws(workspace, tmp_path, table=table)
    tid = _ticket(ws, "Update readme")
    out = _passes(ws, 3)
    assert f"{tid}: ready to merge, waiting for approval (score 0/0; rules: none)" in out
    toml = ws.sys / "orch.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("threshold = 0", "threshold = 100"))
    out = _passes(ws, 3)
    issue = ws.issues(REPO)[tid]
    assert issue["status"] != "closed" and "ready-to-merge" in issue["labels"], out
    assert "merged automatically" not in out
