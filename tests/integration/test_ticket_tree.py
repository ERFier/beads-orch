"""REQ-246 to REQ-249: reviews and defect fixes are created below their ticket (ADR-0041)."""

from __future__ import annotations

import json
import re
import subprocess

import pytest

from beads_orch.adapters.git import ops

DB = "csaf-toolkit"
BODY = "TEST: true\n"


def _ticket(ws, title, labels, description=BODY):
    return ws.bd(DB, "create", title, "-t", "task", "-l", labels, "-d", description)["id"]


def _children(ws, tid, label):
    return {
        i: x for i, x in ws.issues(DB).items() if i.startswith(tid + ".") and label in x["labels"]
    }


def test_req246_review_of_top_level_ticket(workspace):
    ws = workspace()
    tid = _ticket(ws, "Add thing", "role:impl-simple")
    ws.orch("run", "--once")
    reviews = _children(ws, tid, "review")
    assert list(reviews) == [f"{tid}.1"]
    assert reviews[f"{tid}.1"]["description"].startswith(f"Review of {tid} on branch ")


def test_req246_defect_fix_below_tester_ticket(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    tid = _ticket(ws, "Test thing", "role:test")
    ws.orch("run", "--once")
    fix = f"{tid}.1"
    assert "role:impl-complex" in ws.issues(DB)[fix]["labels"]
    assert ws.issues(DB)[tid]["deps"] == []  # no blocks edge: the parent link holds it
    assert not [a for a in _argvs(log) if a[:2] == ["dep", "add"] and tid in a and fix in a]
    held = ws.orch("run", "--once")
    assert f"{tid}: held by open sub-tickets: {fix}" in held
    assert f"{tid}: defects reported" not in held
    ws.bd(DB, "close", fix)
    again = ws.orch("run", "--once")
    assert f"{tid}: defects reported → {tid}.2" in again


def test_req247_review_below_refused_parent(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, "Add thing", "role:impl-simple")
    monkeypatch.setenv("FAKE_BD_FAIL", f"--parent {tid}")
    out = ws.orch("run", "--once")
    lines = [x for x in out.splitlines() if "not created below" in x]
    assert len(lines) == 1
    assert f'{tid}: child "Review Add thing" not created below {tid}:' in lines[0]
    issues = ws.issues(DB)
    (rid,) = [i for i, x in issues.items() if "review" in x["labels"]]
    assert not rid.startswith(tid + ".")
    assert [tid, "related"] in issues[rid]["links"]
    # the review run found its ticket through s["reviews"], not through the id
    assert issues[rid]["status"] == "closed"
    assert issues[rid]["close_reason"] == "Approved"
    assert "awaiting-review" not in issues[tid]["labels"]


def test_req247_fallback_fix_keeps_blocks_dependency(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    tid = _ticket(ws, "Test thing", "role:test")
    monkeypatch.setenv("FAKE_BD_FAIL", f"--parent {tid}")
    ws.orch("run", "--once")
    (fix,) = [i for i, x in ws.issues(DB).items() if "role:impl-complex" in x["labels"]]
    assert not fix.startswith(tid + ".")
    assert ws.issues(DB)[tid]["deps"] == [fix]
    blocks = [a for a in _argvs(log) if a[:2] == ["dep", "add"] and "--type" not in a]
    assert blocks == [["dep", "add", tid, fix]]


def test_req249_replan_after_review_rounds(workspace, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    starts = tmp_path / "starts.log"
    hook = tmp_path / "count.py"  # the only undotted ticket is the parent
    hook.write_text(
        f"if '.' not in tid:\n    open({str(starts)!r}, 'a').write('x')\n", encoding="utf-8"
    )
    ws = workspace()
    body = BODY + f"REVIEW: changes_requested\nFAKE_HOOK: {hook}\n"
    tid = _ticket(ws, "Add thing", "role:impl-complex", body)
    ws.orch("run", "--max", "7")
    issues = ws.issues(DB)
    reviews = _children(ws, tid, "review")
    assert len(reviews) >= 2 and all(x["status"] == "closed" for x in reviews.values())
    subs = [i for i, x in issues.items() if x["title"].startswith("Sub ")]
    assert subs and all(issues[s]["status"] != "closed" for s in subs)
    held = ws.orch("run", "--once")
    assert f"{tid}: held by open sub-tickets: {', '.join(sorted(subs))}" in held
    repo = ws.root / DB
    kept = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname) %(objectname)", f"refs/orch/replanned/{tid}/"],
        cwd=repo, capture_output=True, text=True, check=True,
    ).stdout.split()  # fmt: skip
    assert kept[0] == f"refs/orch/replanned/{tid}/1"  # the parent's tip survives its branch
    base = subprocess.run(
        ["git", "rev-list", "--count", f"develop..{kept[1]}"],
        cwd=repo, capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    assert int(base) >= 1
    for sub in subs:
        ws.bd(DB, "close", sub)
    before = len(reviews)
    runs = len(starts.read_text(encoding="utf-8"))
    out = ws.orch("run", "--once")
    assert len(starts.read_text(encoding="utf-8")) > runs  # the parent's agent ran again
    assert f"{tid}: held by" not in out
    assert f"{tid} ({DB}): starting" in out  # dispatch resumes once the replan children close
    assert "role:impl-complex" in ws.issues(DB)[tid]["labels"]
    assert len(_children(ws, tid, "review")) >= before
    assert all(x["status"] == "closed" for x in _children(ws, tid, "review").values())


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
    # This also covers the ticket-tree scenario "Review of a labelled work ticket".
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    hook = tmp_path / "plant.py"
    # the agent plants the label on its own ticket; a review's prompt names a dotted id
    hook.write_text(
        "import subprocess\n"
        "if '.' not in tid:\n"
        f"    subprocess.run(['bd', 'label', 'add', tid, {planted!r}], check=True)\n",
        encoding="utf-8",
    )
    ws = workspace()
    extra = "security-sensitive,branch:docs,change:tree"
    body = f"TEST: true\nFAKE_HOOK: {hook}\n"
    work = _ticket(ws, "Add thing", f"role:impl-simple,{extra}", body)
    tester = _ticket(ws, "Test thing", f"role:test,{extra}", body)
    ws.orch("run", "--once")
    for tid in (work, tester):  # the plant reached the fake bd before the children were created
        assert ["label", "add", tid, planted] in _argvs(log)
    (review,) = [a for a in _creates(log, "Review ") if f"Review of {work}" in a[a.index("-d") + 1]]
    (fix,) = _creates(log, "Fix defect")
    assert f"found by {tester}" in fix[1]
    argvs = _argvs(log)
    for tid, child in ((work, review), (tester, fix)):
        assert argvs.index(["label", "add", tid, planted]) < argvs.index(child)
        assert "--no-inherit-labels" in child
    assert _labels_of(review) == ["role:security-review", "review", "change:tree"]
    assert _labels_of(fix) == ["role:impl-complex", "change:tree"]


def _question_creates(log):
    return [a for a in _argvs(log) if a[0] == "create" and "question" in _labels_of(a)]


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
    ws.orch("run", "--once")
    (plan,) = _creates(log, "Plan security measures from ")
    assert plan[1] == f"Plan security measures from {sec}"
    assert "--no-inherit-labels" not in plan
    assert plan[plan.index("--parent") + 1] == epic


@pytest.mark.parametrize("below_epic", [True, False])
def test_req246_req248_question_keeps_root_parent(workspace, tmp_path, monkeypatch, below_epic):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    args = ["-l", "role:impl-simple", "-d", "FAKE_ASK: human\nTEST: true"]
    epic = ws.bd(DB, "create", "Epic", "-t", "epic")["id"] if below_epic else None
    if epic:
        args += ["--parent", epic]
    asker = ws.bd(DB, "create", "Ask thing", "-t", "task", *args)["id"]
    ws.orch("run", "--once")
    (qid,) = [i for i, x in ws.issues(DB).items() if "question" in x["labels"]]
    (question,) = [a for a in _question_creates(log) if any(asker in x for x in a)]
    assert "--no-inherit-labels" not in question
    if epic:
        assert question[question.index("--parent") + 1] == epic
    else:
        assert "--parent" not in question
    assert not qid.startswith(asker + ".")


def test_req249_approved_review_closes_before_the_merge(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    toml = ws.sys / "orch.toml"
    head, sep, rest = toml.read_text(encoding="utf-8").partition("[repos.csaf-toolkit]\n")
    rest = re.sub(r"require_approval = .*\n", "require_approval = false\n", rest, count=1)
    toml.write_text(head + sep + rest, encoding="utf-8")
    tid = _ticket(ws, "Add thing", "role:impl-simple")
    rid = f"{tid}.1"
    out = ws.orch("run", "--once")
    # the review run merged without a later approval; its closed review never held the merge
    assert "Open sub-tickets" not in out
    assert f"{tid}: held by" not in out
    issues = ws.issues(DB)
    assert issues[tid]["status"] == "closed"
    assert issues[rid]["status"] == "closed"
    assert "Approved" in json.dumps(issues[rid])
    closes = [a[1] for a in _argvs(log) if a[0] == "close"]
    assert closes.index(rid) < closes.index(tid)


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


def _repo(tmp_path, monkeypatch):
    """A temp repo `develop` + branch `feature/x` with one commit, wired as repo `r`."""
    from beads_orch.app import gitops

    def g(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    g("init", "-q", "-b", "develop")
    for k, v in (("user.name", "t"), ("user.email", "t@example.com")):
        g("config", k, v)
    g("commit", "-q", "--allow-empty", "-m", "base")
    g("checkout", "-q", "-b", "feature/x")
    g("commit", "-q", "--allow-empty", "-m", "work")
    from beads_orch.adapters import git as adapters_git

    monkeypatch.setattr("beads_orch.adapters.git.ops.ref_dir", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.gitops.ref_dir", lambda db: tmp_path)
    monkeypatch.setattr(adapters_git, "ref_dir", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    return gitops, g


def test_replan_failed_ref_write_raises_and_keeps_branch(tmp_path, monkeypatch):
    gitops, _ = _repo(tmp_path, monkeypatch)
    real = gitops.git

    def failing(*a, **k):
        if a[0] == "update-ref":
            return subprocess.CompletedProcess(a, 1, "", "cannot lock ref")
        return real(*a, **k)

    from beads_orch.adapters import git as adapters_git

    monkeypatch.setattr("beads_orch.app.gitops.git", failing)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", failing)
    monkeypatch.setattr("beads_orch.app.gitops.git", failing)
    monkeypatch.setattr(adapters_git, "git", failing)
    with pytest.raises(ops.KeepError):
        ops.keep_replanned("r", "t-1", "feature/x")
    assert gitops.git("rev-parse", "--verify", "refs/heads/feature/x", cwd=tmp_path).stdout


def test_prune_replanned_deletes_the_kept_refs(tmp_path, monkeypatch):
    gitops, _ = _repo(tmp_path, monkeypatch)
    assert ops.keep_replanned("r", "t-1", "feature/x") == "refs/orch/replanned/t-1/1"
    ops.prune_replanned("r", "t-1")
    assert ops.replanned_refs("r", "t-1") == []


def test_replan_failed_enumeration_raises_and_keeps_earlier_tips(tmp_path, monkeypatch):
    gitops, g = _repo(tmp_path, monkeypatch)
    assert ops.keep_replanned("r", "t-1", "feature/x") == "refs/orch/replanned/t-1/1"
    g("commit", "-q", "--allow-empty", "-m", "second attempt")
    before = ops.replanned_refs("r", "t-1")
    real = gitops.git

    def failing(*a, **k):
        if a[0] == "for-each-ref":
            return subprocess.CompletedProcess(a, 128, "", "fatal")
        return real(*a, **k)

    monkeypatch.setattr("beads_orch.app.gitops.git", failing)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", failing)
    monkeypatch.setattr("beads_orch.app.gitops.git", failing)
    with pytest.raises(ops.KeepError):
        ops.keep_replanned("r", "t-1", "feature/x")
    monkeypatch.setattr("beads_orch.app.gitops.git", real)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", real)
    monkeypatch.setattr("beads_orch.app.gitops.git", real)
    assert ops.replanned_refs("r", "t-1") == before


def test_replan_missing_or_empty_branch_keeps_nothing(tmp_path, monkeypatch):
    gitops, g = _repo(tmp_path, monkeypatch)
    assert ops.keep_replanned("r", "t-1", "feature/nope") is None
    g("branch", "empty", "develop")
    assert ops.keep_replanned("r", "t-1", "empty") is None
    assert ops.replanned_refs("r", "t-1") == []


@pytest.mark.parametrize(
    ("rows", "pruned"),
    [
        ([("t-1", "closed"), ("t-1.1", "closed")], True),
        ([("t-1", "closed"), ("t-1.1", "open")], False),
        ([("t-9", "closed")], False),  # ticket not found: keep
        (None, False),  # status unreadable: keep
    ],
)
def test_replanned_refs_pruned_when_tree_closed_without_merge(tmp_path, monkeypatch, rows, pruned):
    gitops, g = _repo(tmp_path, monkeypatch)
    assert ops.keep_replanned("r", "t-1", "feature/x") == "refs/orch/replanned/t-1/1"
    g("update-ref", "refs/orch-rescue/t-1", "feature/x")

    def issues(db):
        if rows is None:
            raise RuntimeError("bd down")
        return [{"id": i, "status": st} for i, st in rows]

    monkeypatch.setattr(gitops, "all_issues", issues)
    gitops.prune_closed_replanned("r")
    assert bool(ops.replanned_refs("r", "t-1")) is not pruned
    assert gitops.git("rev-parse", "--verify", "refs/orch-rescue/t-1", cwd=tmp_path).stdout


def test_replan_children_do_not_inherit_role_replan(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    monkeypatch.setenv("FAKE_REPLAN_INHERIT", "1")
    ws = workspace()
    _ticket(ws, "Big thing", "role:replan,role:test")
    ws.orch("run", "--once")
    subs = {i: x for i, x in ws.issues(DB).items() if x["title"].startswith("Sub ")}
    assert len(subs) == 2
    assert all(x["labels"] == ["role:test"] for x in subs.values())
    grand = [x for x in ws.issues(DB).values() if x["title"].startswith("Grand of ")]
    assert [x["labels"] for x in grand] == [["role:test"]]  # unlisted descendant, cleaned too
    ws.orch("run", "--once")
    issues = ws.issues(DB)
    # dispatched as test tickets (a defect fix below each), not replanned again
    assert not [
        x for x in issues.values() if x["title"].startswith("Sub ") and "." in x["title"][6:]
    ]
    # the sub-ticket with the unlisted grandchild waits for it; the grandchild and the other
    # sub-ticket run as test tickets
    fixes = [x["title"] for i, x in issues.items() if x["title"].startswith("Fix defect")]
    assert len(fixes) == 2
    assert f"{grand[0]['id']}.1" in issues


def test_unfinished_replan_children_do_not_keep_role_replan(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    monkeypatch.setenv("FAKE_REPLAN_INHERIT", "1")
    monkeypatch.setenv("FAKE_REPLAN_UNFINISHED", "1")
    ws = workspace()
    tid = _ticket(ws, "Big thing", "role:replan,role:test")
    ws.orch("run", "--once")
    created = [x for i, x in ws.issues(DB).items() if i.startswith(tid + ".")]
    assert len(created) >= 3  # the sub-tickets and the unlisted grandchild
    assert all("role:replan" not in x["labels"] for x in created)


def _replan_env(monkeypatch, extra=None, kid_labels=None):
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    monkeypatch.setenv("FAKE_REPLAN_INHERIT", "1")
    if extra is not None:
        monkeypatch.setenv("FAKE_REPLAN_EXTRA_CREATED", json.dumps(extra))
    if kid_labels:
        monkeypatch.setenv("FAKE_REPLAN_KID_LABELS", kid_labels)


def test_replan_cleanup_ignores_ids_outside_the_subtree(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, "Big thing", "role:replan,role:test")
    sibling = _ticket(ws, "Sibling", "role:replan,role:test")
    ws.bd(DB, "close", sibling)  # not dispatched in the same pass; its labels stay observable
    prefix = ws.issues(DB)[tid]["id"]
    _replan_env(monkeypatch, extra=[sibling, prefix + "x.1", "../" + sibling, prefix])
    before = sorted(ws.issues(DB)[sibling]["labels"])
    ws.orch("run", "--once")
    issues = ws.issues(DB)
    assert sorted(issues[sibling]["labels"]) == before == ["role:replan", "role:test"]
    subtree = {
        i: x["labels"]
        for i, x in issues.items()
        if i.startswith(tid + ".") and x["title"].startswith(("Sub ", "Grand "))
    }
    assert subtree
    assert all(lb == ["role:test"] for lb in subtree.values()), subtree  # still cleaned


def test_replan_cleanup_keeps_role_replan_when_it_is_the_only_role(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, "Big thing", "role:replan,role:test")
    _replan_env(monkeypatch, kid_labels="role:replan")
    ws.orch("run", "--max", "1")  # one replan; the kids would be replanned again forever
    subs = [x for i, x in ws.issues(DB).items() if i.startswith(tid + ".")]
    assert subs and all(x["labels"] == ["role:replan"] for x in subs)


def _direct_subs(ws, tid):
    return {
        i: x
        for i, x in ws.issues(DB).items()
        if i.startswith(tid + ".") and i.count(".") == tid.count(".") + 1
    }


def test_replan_cleanup_keeps_planner_human_task(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, "Big thing", "role:replan,role:test")
    _replan_env(monkeypatch, kid_labels="role:test,human-task,needs-human")
    ws.orch("run", "--max", "1")
    subs = _direct_subs(ws, tid)
    assert subs
    console = (ws.sys / ".orchestra" / "console.log").read_text(encoding="utf-8")
    for i, x in subs.items():
        assert "role:test" in x["labels"] and "human-task" in x["labels"]
        assert f"{tid}: removed inherited needs-human from {i}" in console
        assert "removed inherited human-task" not in console


@pytest.mark.parametrize(
    "extra",
    [[None, 7, 1.5, True, [], {}, {"id": "x"}, "", "  ", "a b\n", "\x00", "-rf"]],
    ids=["malformed"],
)
def test_replan_cleanup_ignores_malformed_created_entries(workspace, monkeypatch, extra):
    ws = workspace()
    tid = _ticket(ws, "Big thing", "role:replan,role:test")
    _replan_env(monkeypatch, extra=extra)
    out = ws.orch("run", "--once")
    assert "Traceback" not in out
    subs = [
        x["labels"]
        for i, x in ws.issues(DB).items()
        if i.startswith(tid + ".") and x["title"].startswith(("Sub ", "Grand "))
    ]
    assert len(subs) == 3 and all(lb == ["role:test"] for lb in subs)


HOOK = """\
import subprocess
for verb, label in (("remove", "role:replan"), ("remove", "role:test"), ("add", "role:impl-simple")):
    subprocess.run(["bd", "label", verb, tid, label], check=True, capture_output=True)
"""


def test_replan_cleanup_leaves_the_replanned_ticket_its_roles(workspace, monkeypatch, tmp_path):
    ws = workspace()
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK, encoding="utf-8")
    tid = _ticket(ws, "Big thing", "role:replan,role:test", BODY + f"FAKE_HOOK: {hook}\n")
    _replan_env(monkeypatch)
    ws.orch("run", "--once")
    issues = ws.issues(DB)
    # the replanner swapped its own roles; the run's guard and the cleanup keep exactly that
    assert sorted(issues[tid]["labels"]) == ["role:impl-simple"]
    subtree = [
        x["labels"]
        for i, x in issues.items()
        if i.startswith(tid + ".") and x["title"].startswith(("Sub ", "Grand "))
    ]
    assert len(subtree) == 3 and all(lb == ["role:test"] for lb in subtree)  # still cleaned


FAIL_ONCE_HOOK = (
    "import os, sys\n"
    "m = {marker!r}\n"
    "if not os.path.exists(m):\n"
    "    open(m, 'w').close()\n"
    "    print('progress on stdout', flush=True)\n"
    "    sys.stderr.write('Failed to authenticate. API Error: 403\\n')\n"
    "    EXIT = 1\n"
)


@pytest.mark.parametrize("labels", ["role:plan", "role:replan,role:test"])
def test_plan_and_replan_without_result_file_are_retried_then_done(
    workspace, monkeypatch, tmp_path, labels
):
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    hook = tmp_path / "hook.py"
    hook.write_text(FAIL_ONCE_HOOK.format(marker=str(tmp_path / "seen")))
    ws = workspace()
    desc = f"{BODY}FAKE_HOOK: {hook}\n"
    if labels == "role:plan":
        epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
        tid = ws.bd(
            DB, "create", "Plan it", "-t", "task", "-l", labels, "-d", desc, "--parent", epic
        )["id"]
    else:
        tid = _ticket(ws, "Big thing", labels, desc)
    out = ws.orch("run", "--once")
    assert out.count(f"{tid} (csaf-toolkit): starting") == 2  # the second run is the retry
    assert (
        f"{tid}: {'plan' if labels == 'role:plan' else 'replan'} run failed (no result file" in out
    )
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]
    assert (tmp_path / "seen").exists()
    assert "done" in out or "created" in out
