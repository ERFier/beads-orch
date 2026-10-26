"""REQ-246 to REQ-249: reviews and defect fixes are created below their ticket (ADR-0041)."""

from __future__ import annotations

import json

DB = "csaf-toolkit"
BODY = "TEST: true\n"


def _ticket(ws, title, labels, description=BODY):
    return ws.bd(DB, "create", title, "-t", "task", "-l", labels, "-d", description)["id"]


def _children(ws, tid, label):
    return {
        i: x for i, x in ws.issues(DB).items() if i.startswith(tid + ".") and label in x["labels"]
    }


def _create_argv(log):
    rows = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [a for a in rows if a[0] == "create" and "-l" in a and "review" in a[a.index("-l") + 1]]


def test_req246_review_of_top_level_ticket(workspace):
    ws = workspace()
    tid = _ticket(ws, "Add thing", "role:impl-simple")
    ws.orch("run", "--once")
    reviews = _children(ws, tid, "review")
    assert list(reviews) == [f"{tid}.1"]
    assert reviews[f"{tid}.1"]["description"].startswith(f"Review of {tid} on branch ")


def test_req246_defect_fix_below_tester_ticket(workspace):
    ws = workspace()
    tid = _ticket(ws, "Test thing", "role:test")
    ws.orch("run", "--once")
    fix = f"{tid}.1"
    assert "role:impl-complex" in ws.issues(DB)[fix]["labels"]
    assert ws.issues(DB)[tid]["deps"] == []  # no blocks edge: the parent link holds it
    held = ws.orch("run", "--once")
    assert f"{tid}: held by open sub-tickets: {fix}" in held
    assert f"{tid}: defects reported" not in held
    ws.bd(DB, "close", fix)
    again = ws.orch("run", "--once")
    assert f"{tid}: defects reported → {tid}.2" in again


def test_req248_review_of_labelled_work_ticket(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    _ticket(ws, "Add thing", "role:impl-simple,branch:docs,security-sensitive,change:tree")
    ws.orch("run", "--once")
    (argv,) = _create_argv(log)
    assert "--no-inherit-labels" in argv
    labels = argv[argv.index("-l") + 1].split(",")
    assert labels == ["role:security-review", "review", "change:tree"]


def test_req247_review_below_refused_parent(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, "Add thing", "role:impl-simple")
    monkeypatch.setenv("FAKE_BD_FAIL", f"--parent {tid}")
    ws.orch("run", "--once")
    issues = ws.issues(DB)
    (rid,) = [i for i, x in issues.items() if "review" in x["labels"]]
    assert not rid.startswith(tid + ".")
    assert [tid, "related"] in issues[rid]["links"]
    # the review run found its ticket through s["reviews"], not through the id
    assert issues[rid]["status"] == "closed"
    assert issues[rid]["close_reason"] == "Approved"
    assert "awaiting-review" not in issues[tid]["labels"]


def test_req247_fallback_fix_keeps_blocks_dependency(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, "Test thing", "role:test")
    monkeypatch.setenv("FAKE_BD_FAIL", f"--parent {tid}")
    ws.orch("run", "--once")
    (fix,) = [i for i, x in ws.issues(DB).items() if "role:impl-complex" in x["labels"]]
    assert not fix.startswith(tid + ".")
    assert ws.issues(DB)[tid]["deps"] == [fix]


def test_req249_replan_after_review_rounds(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    ws = workspace()
    tid = _ticket(ws, "Add thing", "role:impl-complex", BODY + "REVIEW: changes_requested")
    ws.orch("run", "--max", "7")
    issues = ws.issues(DB)
    reviews = _children(ws, tid, "review")
    assert len(reviews) >= 2 and all(x["status"] == "closed" for x in reviews.values())
    subs = [i for i, x in issues.items() if x["title"].startswith("Sub ")]
    assert subs and all(issues[s]["status"] != "closed" for s in subs)
    held = ws.orch("run", "--once")
    assert f"{tid}: held by open sub-tickets: {', '.join(sorted(subs))}" in held
