"""REQ-413: orch claims the tickets it runs under its own instance id (ADR-0081 Decision 6)."""

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app.kinds import delegate, work
from beads_orch.platform.config import C
from beads_orch.store import state

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"
HOOK = """import json, os, subprocess
out = subprocess.run(['bd', 'show', os.environ['ORCH_TICKET'], '--json'],
                     capture_output=True, text=True, check=True).stdout
seen = {'actor': os.environ.get('BEADS_ACTOR'), 'issue': json.loads(out)[0]}
open(os.environ['SEEN_FILE'], 'w').write(json.dumps(seen))
"""


def _instance(ws) -> str:
    return (ws.sys / ".orchestra" / "instance").read_text().strip()


def _ticket(ws, tmp_path, name="claims"):
    hook = tmp_path / "hook.py"
    hook.write_text(f"if 'implementer' in p.splitlines()[0]:\n    exec({HOOK!r})\n")
    return ws.bd(
        DB,
        "create",
        name,
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": "true"}),
        "-d",
        f"FAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]


def test_req413_claimed_by_orch(workspace, tmp_path, monkeypatch):
    ws = workspace()
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("SEEN_FILE", str(seen))
    monkeypatch.setenv("BEADS_ACTOR", "operator-x")  # not the agent's either
    _ticket(ws, tmp_path)
    ws.orch("run", "--once")
    run = json.loads(seen.read_text())
    assert run["issue"]["status"] == "in_progress"
    assert run["issue"]["assignee"] == _instance(ws) != ""
    assert run["actor"] is None  # the agent never gets BEADS_ACTOR


def test_req413_claimed_by_a_person(workspace, tmp_path, capfd):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    ws.bd(DB, "update", tid, "--status", "in_progress", "--assignee", "alice")
    C.__init__()
    C.load(ws.sys / "orch.toml")
    before = ws.issues(DB)[tid]
    beads._claim_logged.clear()
    for _ in range(2):  # two passes
        assert beads.claimed(DB, tid) is False
    assert ws.issues(DB)[tid] == before
    assert capfd.readouterr().out.count(f"{tid}: claimed by alice, skipped") == 1


def test_req413_refused_claim_counts_no_attempt_over_several_passes(
    workspace, tmp_path, monkeypatch, capfd
):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    beads._claim_logged.clear()
    monkeypatch.setattr(beads, "claim", lambda db, t: "alice")
    s = state.load_state()
    for _ in range(3):  # three passes, each reads the ticket again
        work.process_work(DB, beads.issue(DB, tid), "impl-simple", C.roles["impl-simple"], s)
    st = s["tickets"].get(f"{DB}:{tid}", {})
    assert st.get("attempts", 0) == 0 and not st.get("history")
    i = ws.issues(DB)[tid]
    assert i["status"] == "open" and not i.get("assignee")
    assert capfd.readouterr().out.count(f"{tid}: claimed by alice, skipped") == 1


def test_req413_released(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    assert beads.claimed(DB, tid)
    assert ws.issues(DB)[tid]["assignee"] == _instance(ws)
    beads.label_add(DB, tid, "awaiting-review")
    beads.set_status(DB, tid, "open")
    i = ws.issues(DB)[tid]
    assert "awaiting-review" in i["labels"]
    assert i["status"] == "open" and not i["assignee"]


def test_req413_a_persons_assignee_survives_set_status(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    ws.bd(DB, "update", tid, "--status", "in_progress", "--assignee", "alice")
    beads.set_status(DB, tid, "open")
    assert ws.issues(DB)[tid]["assignee"] == "alice"


def test_req413_failing_claim_does_not_stop_the_loop(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    monkeypatch.setenv("FAKE_BD_FAIL", "--claim")
    out = ws.orch("run", "--once")
    assert f"{tid}: claim failed, retrying later" in out, out
    assert ws.issues(DB)[tid]["status"] == "open"


def test_req413_held_work_package_is_not_delegated(workspace, tmp_path, capfd):
    ws = workspace()
    wp = ws.bd("sys", "create", "WP", "-t", "feature", "-l", f"role:delegate,repo:{DB}", "-d", "x")[
        "id"
    ]
    ws.bd("sys", "update", wp, "--status", "in_progress", "--assignee", "alice")
    C.__init__()
    C.load(ws.sys / "orch.toml")
    state = {"wps": {}}
    delegate.process_delegate("sys", ws.issues("sys")[wp], "delegate", {}, state)
    assert f"{wp}: claimed by alice, skipped" in capfd.readouterr().out
    assert not ws.issues(DB), "no epic or plan ticket was created in the target repo"
    assert "awaiting-repo" not in ws.issues("sys")[wp]["labels"] and not state["wps"]


FOREIGN = "orch-0123456789ab"


def _in_progress(ws, tmp_path, assignee, extra=()):
    tid = _ticket(ws, tmp_path, "recover")
    ws.bd(DB, "update", tid, "--status", "in_progress", "--assignee", assignee)
    for lb in extra:
        ws.bd(DB, "label", "add", tid, lb)
    return tid


@pytest.mark.parametrize("own", [True, False], ids=["claim-without-record", "another-instance"])
def test_recovery_claim(workspace, tmp_path, own):
    ws = workspace()
    ws.orch("run", "--once")
    tid = _in_progress(ws, tmp_path, _instance(ws) if own else FOREIGN)
    out = ws.orch("run", "--once")
    i = ws.issues(DB)[tid]
    if own:
        assert f"recovered interrupted run: {tid} (claim)" in out, out
        assert f"{tid}: failed attempt 1 " in out, out  # the recovery counted no attempt
    else:
        assert f"claimed by another orch instance {FOREIGN}: {tid}" in out, out
        assert i["status"] == "in_progress" and i["assignee"] == FOREIGN
        assert f"Claimed by another orch instance {FOREIGN}: {tid}" in ws.orch("status")


def test_recovery_claim_with_hold_label_is_unchanged(workspace, tmp_path):
    ws = workspace()
    ws.orch("run", "--once")
    tid = _in_progress(ws, tmp_path, _instance(ws), extra=["needs-human"])
    before = ws.issues(DB)[tid]
    out = ws.orch("run", "--once")
    assert "recovered interrupted run" not in out, out
    assert ws.issues(DB)[tid] == before


def test_req656_claimed_ticket_with_a_merged_step_is_closed_not_reopened(workspace, tmp_path):
    def git(*args, cwd):
        r = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
        return r.stdout

    ws = workspace()
    ws.orch("run", "--once")
    tid = _in_progress(ws, tmp_path, _instance(ws))
    repo = ws.root / DB
    branch = f"feature/{tid}-recover"
    git("switch", "-qc", branch, cwd=repo)
    (repo / "f.txt").write_text("x\n")
    git("add", ".", cwd=repo)
    git("commit", "-qm", "work", cwd=repo)
    tip = git("rev-parse", "HEAD", cwd=repo).strip()
    git("switch", "-q", "develop", cwd=repo)
    git("merge", "-q", "--no-ff", "-m", f"Merge {branch}", branch, cwd=repo)
    path = ws.sys / ".orchestra" / "state.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["merges"] = {
        f"ticket:{DB}:{tid}": {
            "schema": 1, "unit": f"ticket:{DB}:{tid}", "kind": "ticket-into-base",
            "source": branch, "target": "develop", "pinned": tip, "at": "2026-11-07T00:00:00Z",
        }
    }  # fmt: skip
    path.write_text(json.dumps(doc), encoding="utf-8")
    out = ws.orch("run", "--once")
    assert f"{tid}: recovered: merged into" in out, out
    assert ws.issues(DB)[tid]["status"] == "closed"
    assert f"recovered interrupted run: {tid} (claim)" not in out, out
