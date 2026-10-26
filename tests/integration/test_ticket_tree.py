"""REQ-246 to REQ-249: reviews and defect fixes are created below their ticket (ADR-0041)."""

from __future__ import annotations

import json

import pytest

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


def _argvs(log):
    return [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]


def _creates(log, title_prefix):
    return [a for a in _argvs(log) if a[0] == "create" and a[1].startswith(title_prefix)]


def _labels_of(argv):
    return argv[argv.index("-l") + 1].split(",") if "-l" in argv else []


def test_req248_invalid_change_label_is_not_copied(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    review_of = _ticket(ws, "Add thing", "role:impl-simple,change:a b")
    fix_of = _ticket(ws, "Test thing", "role:test,change:a b")
    ws.orch("run", "--once")
    (review,) = [
        a for a in _creates(log, "Review ") if f"Review of {review_of}" in a[a.index("-d") + 1]
    ]
    (fix,) = _creates(log, "Fix defect")
    assert f"found by {fix_of}" in fix[1]
    assert _labels_of(review) == ["role:review", "review"]
    assert _labels_of(fix) == ["role:impl-complex"]
    assert not any("change:" in x for x in review + fix)


@pytest.mark.parametrize("planted", ["needs-human", "ready-to-merge"])
def test_req248_planted_hold_labels_are_not_passed(workspace, tmp_path, monkeypatch, planted):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    _ticket(ws, "Add thing", f"role:impl-simple,security-sensitive,branch:docs,{planted}")
    _ticket(ws, "Test thing", f"role:test,security-sensitive,branch:docs,{planted}")
    ws.orch("run", "--once")
    created = _creates(log, "Review ") + _creates(log, "Fix defect")
    for argv in created:
        assert "--no-inherit-labels" in argv
        assert not {"needs-human", "ready-to-merge", "security-sensitive", "branch:docs"} & set(
            _labels_of(argv)
        )
        assert [x for x in _labels_of(argv) if x.startswith("role:")] != []
        assert len([x for x in _labels_of(argv) if x.startswith("role:")]) == 1


def test_req246_req248_question_and_mitigation_plan_keep_today_argv(
    workspace, tmp_path, monkeypatch
):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    epic = ws.bd("sys", "create", "Epic", "-t", "epic")["id"]
    sec = ws.bd(
        "sys",
        "create",
        "Model it",
        "-t",
        "task",
        "-l",
        "role:system-security-arch",
        "--parent",
        epic,
        "-d",
        "TEST: true",
    )["id"]
    asker = _ticket(ws, "Ask thing", "role:impl-simple", "FAKE_ASK: human\nTEST: true")
    ws.orch("run", "--once")
    (plan,) = _creates(log, "Plan security measures from ")
    assert plan[1] == f"Plan security measures from {sec}"
    assert "--no-inherit-labels" not in plan
    assert plan[plan.index("--parent") + 1] == epic
    questions = [
        a
        for a in _argvs(log)
        if a[0] == "create" and "question" in " ".join(_labels_of(a)) + a[1].lower()
    ]
    assert questions, f"no question create logged for {asker}"
    for argv in questions:
        assert "--no-inherit-labels" not in argv
        assert not any(x.startswith("--parent") for x in argv) or argv[
            argv.index("--parent") + 1
        ] in (
            asker,
            None,
        )


def test_req246_req247_dep_add_only_for_fallback_fix(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    tid = _ticket(ws, "Test thing", "role:test")
    ws.orch("run", "--once")
    fix = f"{tid}.1"
    deps = [a for a in _argvs(log) if a[:2] == ["dep", "add"]]
    assert not [a for a in deps if tid in a and fix in a]
    log.write_text("", encoding="utf-8")
    tid2 = _ticket(ws, "Test other", "role:test")
    monkeypatch.setenv("FAKE_BD_FAIL", f"--parent {tid2}")
    ws.orch("run", "--once")
    (fix2,) = [
        i
        for i, x in ws.issues(DB).items()
        if i.startswith("csaf")
        and "role:impl-complex" in x["labels"]
        and i != fix
        and not i.startswith(tid + ".")
    ]
    deps2 = [a for a in _argvs(log) if a[:2] == ["dep", "add"] and a[2:4] == [tid2, fix2]]
    assert len(deps2) == 1


def test_req247_refused_parent_logs_one_line_naming_parent(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, "Add thing", "role:impl-simple")
    monkeypatch.setenv("FAKE_BD_FAIL", f"--parent {tid}")
    out = ws.orch("run", "--once")
    lines = [x for x in out.splitlines() if "not created below" in x]
    assert len(lines) == 1
    assert f'{tid}: child "Review Add thing" not created below {tid}:' in lines[0]


def test_req249_approved_review_closes_before_the_merge(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    tid = _ticket(ws, "Add thing", "role:impl-simple")
    ws.orch("run", "--once")
    rid = f"{tid}.1"
    assert ws.issues(DB)[rid]["status"] == "closed"
    closes = [a[1] for a in _argvs(log) if a[0] == "close"]
    assert rid in closes
    assert tid not in closes or closes.index(rid) < closes.index(tid)
    held = ws.orch("run", "--once")
    assert f"{tid}: held by" not in held


def test_req249_open_fix_holds_merge_closed_review_does_not(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, "Test thing", "role:test")
    ws.orch("run", "--once")
    fix = f"{tid}.1"
    ws.bd(DB, "label", "add", tid, "ready-to-merge")
    out = ws.approve_and_run(tid)
    assert "merged into" not in out
    assert ws.issues(DB)[tid]["status"] != "closed"
    assert fix in out
