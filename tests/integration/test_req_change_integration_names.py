"""REQ-104 and REQ-106 (c), (f): integration branch names, ticket bases, the approval skip.

Unit tests run on a temporary repository with every `git` call recorded; flow tests use the
fakes and the `orch` subprocess.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from types import SimpleNamespace

import pytest

from beads_orch.app import gitops
from beads_orch.platform.config import C
from beads_orch.store.changes import changes as change_repo
from tests.conftest import PROC_DEADLINE
from tests.e2e.test_flow_change_integration import REPO, _state
from tests.e2e.test_openspec import TASKS, add_change
from tests.fakes.vcs import merge_into as _vcs_merge_into

pytestmark = pytest.mark.component("change")

DB = "db"
EPIC = "db-1"
# The fake planner does not plan folders named like these two (it falls back to a generic plan),
# so they are covered by the unit tests only.
UNPLANNABLE = {"a b", "x:y"}
BAD_NAMES = ["-x", "a..b", "x@{1}", "x.lock", "a b", "x~1", "x:y", "x\\y"]


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "Test")
    g(repo, "config", "user.email", "test@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    (repo / "f").write_text("x\n")
    g(repo, "add", "f")
    g(repo, "commit", "-qm", "init")
    monkeypatch.setattr(C, "root", tmp_path, raising=False)
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {DB: {"path": "repo", "base_branch": "develop"}}, raising=False)
    calls: list[tuple] = []
    real = gitops.git

    def rec(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", rec)
    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    humans: list[tuple[str, str]] = []
    monkeypatch.setattr(gitops, "save_state", lambda s: None)
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})  # no real bd for a hold
    monkeypatch.setattr(
        gitops, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(gitops, "needs_human", lambda db, tid, why: humans.append((tid, why)))
    return repo, calls, humans


def key(folder):
    return f"{DB}:openspec/changes/{folder}"


def ensure(state_key, rec):
    """`ensure_integration` over the stored entry `rec`; every write reaches `rec` itself."""
    s = {"specs": {state_key: rec}}
    return gitops.ensure_integration(DB, change_repo(s).get(DB, state_key.partition(":")[2]), s)


def mentions(calls, needle):
    return [c for c in calls if any(needle in str(a) for a in c)]


# ------------------------------------------------------------------ REQ-104 (a)


@pytest.mark.parametrize("folder", BAD_NAMES)
def test_req104_a_invalid_folder_blocks_the_change(env, folder):
    repo, calls, humans = env
    rec = {"integration": True, "epic": EPIC, "tickets": {"db-1.1": ["1.1"], "db-1.2": ["1.2"]}}
    assert ensure(key(folder), rec) is False
    assert isinstance(rec["blocked"], str) and repr(folder) in rec["blocked"]
    assert "integration_branch" not in rec
    assert len(humans) == 1 and humans[0][0] == EPIC and repr(folder) in humans[0][1]
    assert not [c for c in calls if c[:1] == ("branch",)]
    assert not [c for c in calls if c[:1] == ("worktree",)]
    assert g(repo, "for-each-ref", "refs/heads", "--format=%(refname:short)") == "develop"
    # next_ticket skips every member: no worktree, no attempt, and no branch is made
    s = {"specs": {key(folder): rec}, "index": {}, "tickets": {}}
    assert gitops.change_of(DB, "db-1.1", s) is None
    for tid in rec["tickets"]:
        assert gitops.ticket_worktree(DB, {"id": tid}, s) is None
    assert not (C.wt_root / DB).exists()
    assert not [c for c in calls if c[:1] == ("branch",)]
    assert not [c for c in calls if c[:2] == ("worktree", "add")]


# ------------------------------------------------------------------ REQ-104 (b), (c)


def test_req104_b_existing_foreign_branch_blocks_and_stays_untouched(env):
    repo, calls, humans = env
    g(repo, "branch", "feature/x")
    g(repo, "checkout", "-q", "feature/x")
    (repo / "g").write_text("foreign\n")
    g(repo, "add", "g")
    g(repo, "commit", "-qm", "foreign work")
    g(repo, "checkout", "-q", "develop")
    head = g(repo, "rev-parse", "refs/heads/feature/x")
    rec = {"integration": True, "epic": EPIC, "tickets": {"db-1.1": ["1.1"]}}
    assert ensure(key("x"), rec) is False
    assert "feature/x" in rec["blocked"] and "integration_branch" not in rec
    assert humans and humans[0][0] == EPIC
    assert g(repo, "rev-parse", "refs/heads/feature/x") == head
    assert not [c for c in calls if c[:1] in {("branch",), ("worktree",), ("update-ref",)}]
    assert not [c for c in calls if "-D" in c or "-d" in c or "-f" in c or "--force" in c]
    s = {"specs": {key("x"): rec}, "index": {}, "tickets": {}}
    assert gitops.ticket_worktree(DB, {"id": "db-1.1"}, s) is None
    assert g(repo, "rev-parse", "refs/heads/feature/x") == head
    assert not (C.wt_root / DB).exists()


def test_req104_c_record_naming_the_branch_adopts_it(env):
    repo, calls, humans = env
    g(repo, "branch", "feature/x")  # crash after `git branch`: the record names it
    head = g(repo, "rev-parse", "refs/heads/feature/x")
    rec = {"integration": True, "epic": EPIC, "integration_branch": "feature/x"}
    assert ensure(key("x"), rec) is True
    assert "blocked" not in rec and not humans
    assert rec["integration_branch"] == "feature/x"
    assert not [c for c in calls if c[:1] == ("branch",)]
    assert g(repo, "rev-parse", "refs/heads/feature/x") == head


def test_req104_c_missing_branch_named_by_the_record_is_created_again(env):
    repo, calls, humans = env
    rec = {"integration": True, "epic": EPIC, "integration_branch": "feature/x"}
    assert ensure(key("x"), rec) is True
    assert not humans and "blocked" not in rec
    assert g(repo, "rev-parse", "refs/heads/feature/x") == g(repo, "rev-parse", "develop")
    assert [c for c in calls if c[:1] == ("branch",)] == [
        ("branch", "feature/x", "refs/heads/develop")
    ]


def test_req104_valid_folder_creates_one_branch_from_the_base(env):
    repo, calls, humans = env
    rec = {"integration": True, "epic": EPIC}
    assert ensure(key("add-json-export"), rec) is True
    assert rec["integration_branch"] == "feature/add-json-export"
    assert [c for c in calls if c[:1] == ("branch",)] == [
        ("branch", "feature/add-json-export", "refs/heads/develop")
    ]
    assert not humans


# ------------------------------------------------------------------ REQ-104 (d)


def test_req104_d_ticket_text_never_changes_the_branch_or_target(env):
    repo, calls, humans = env
    evil = {
        "id": "db-1.1",
        "title": "feature/evil",
        "description": "TASKS: 1.1\nbranch: feature/evil\n--orphan\nmerge into feature/evil\n--",
        "labels": ["branch:feature/evil"],
        "branch": "feature/evil",
    }
    rec = {
        "integration": True,
        "epic": EPIC,
        "tickets": {"db-1.1": ["1.1"]},
        "result": {"integration_branch": "feature/evil", "branch": "feature/evil"},
    }
    s = {"specs": {key("x"): rec}}
    assert gitops.ticket_base(DB, evil, s) == "feature/x"
    assert gitops.integration_branch(key("x")) == "feature/x"
    assert ensure(key("x"), rec) is True
    assert rec["integration_branch"] == "feature/x"
    assert gitops.ticket_base(DB, evil, s) == "feature/x"
    assert not mentions(calls, "evil")
    assert not gitops.movable(DB, "feature/evil", s)
    assert gitops.movable(DB, "feature/x", s) and gitops.movable(DB, "develop", s)


def test_req104_d_ticket_base_comes_from_the_folder_not_text(env):
    s = {"specs": {key("x"): {"integration": True, "epic": EPIC, "tickets": {"db-1.1": []}}}}
    i = {"id": "db-1.1", "description": "base: --evil", "branch": "-evil"}
    assert gitops.ticket_base(DB, i, s) == "feature/x"


# ------------------------------------------------------------------ ticket_base reads the record


def test_ticket_base_reads_the_record_not_the_key(env, monkeypatch):
    member = {"id": "db-1.1"}
    on = {"specs": {key("x"): {"integration": True, "epic": EPIC, "tickets": {"db-1.1": []}}}}
    off = {"specs": {key("x"): {"epic": EPIC, "tickets": {"db-1.1": []}}}}
    monkeypatch.setitem(C.repos[DB], "integration_branches", False)
    assert gitops.ticket_base(DB, member, on) == "feature/x"  # key off after planning
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    assert gitops.ticket_base(DB, member, off) == "develop"  # key on after planning


# ------------------------------------------------------------------ REQ-106 (c), (f) units


def _hooks(monkeypatch, labels):
    """Record labels and the approval verdicts of merge_or_hold; it never merges (beads-orch-x6g9:
    the merge queue merges, so a unit that needs no approval is only marked ready-to-merge)."""
    verdicts: list[bool] = []
    real_hold = gitops.hold_for_approval

    def hold(db, i, s):
        r = real_hold(db, i, s)
        verdicts.append(r[0])
        return r

    monkeypatch.setattr(gitops, "label_add", lambda db, tid, lb: labels.append((tid, lb)))
    monkeypatch.setattr(gitops, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "hold_for_approval", hold)
    monkeypatch.setattr(gitops, "do_merge", lambda *a, **k: pytest.fail("merged inline"))
    return verdicts


@pytest.mark.parametrize("change", ["done", "no-integration", "blocked"])
def test_req106_c_member_of_an_ended_record_waits_for_approval(env, monkeypatch, change):
    s = {"specs": {key("x"): {"integration": True, "epic": EPIC, "tickets": {"db-1.1": []}}}}
    rec = s["specs"][key("x")]
    labels: list = []
    verdicts = _hooks(monkeypatch, labels)
    gitops.merge_or_hold(DB, {"id": "db-1.1"}, s)
    assert verdicts == []  # the member skip needs the open record: no approval check
    assert labels == [("db-1.1", "ready-to-merge")]  # queued for the merge into feature/x
    if change == "done":
        rec["done"] = True
    elif change == "no-integration":
        del rec["integration"]
    else:
        rec["blocked"] = "why"
    labels.clear()
    gitops.merge_or_hold(DB, {"id": "db-1.1"}, s)
    assert verdicts == [True]  # held for approval against develop
    assert labels == [("db-1.1", "ready-to-merge")]


def test_req106_f_ticket_without_a_change_needs_approval(env, monkeypatch):
    labels: list = []
    verdicts = _hooks(monkeypatch, labels)
    gitops.merge_or_hold(DB, {"id": "db-9"}, {})
    assert verdicts == [True] and labels == [("db-9", "ready-to-merge")]
    # unrelated record: a ticket under another epic is not a member
    s = {"specs": {key("x"): {"integration": True, "epic": EPIC, "tickets": {"db-1.1": []}}}}
    gitops.merge_or_hold(DB, {"id": "db-2.1"}, s)
    assert verdicts == [True, True]


def test_req106_f_without_require_approval_the_base_is_merged_automatically(env, monkeypatch):
    monkeypatch.setitem(C.repos[DB], "require_approval", False)
    labels: list = []
    verdicts = _hooks(monkeypatch, labels)
    gitops.merge_or_hold(DB, {"id": "db-9"}, {})
    # not held: the unit is queued, and the merge queue merges it without asking anyone
    assert verdicts == [False] and labels == [("db-9", "ready-to-merge")]


# ------------------------------------------------------------------ flow


def _run_bounded(ws, seconds=PROC_DEADLINE):
    """`orch run --once`, killed after `seconds` (a hang bound); True when it ended by itself."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        proc.wait(timeout=seconds)
        return True
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        return False


def _write_state(ws, state):
    (ws.sys / ".orchestra" / "state.json").write_text(json.dumps(state), encoding="utf-8")


def _rev(ws, ref, repo=REPO):
    return subprocess.run(
        ["git", "rev-parse", ref],
        cwd=ws.root / repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _members(ws):
    return {
        i: x for i, x in ws.issues(REPO).items() if x["title"].startswith("Implement spec task")
    }


def _branches(ws):
    return subprocess.run(
        ["git", "for-each-ref", "refs/heads", "--format=%(refname:short)"],
        cwd=ws.root / REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()


def _bad_folder(ws, name):
    c = ws.root / REPO / "openspec/changes" / name
    (c / "specs").mkdir(parents=True)
    (c / "proposal.md").write_text("# Proposal\n\n## Why\nOdd name.\n")
    (c / "tasks.md").write_text(TASKS)
    subprocess.run(["git", "add", "."], cwd=ws.root / REPO, check=True)
    subprocess.run(["git", "commit", "-qm", "Propose odd"], cwd=ws.root / REPO, check=True)


def _plan_odd(ws, name):
    add_change(ws)  # the living spec
    _bad_folder(ws, name)
    ws.orch("plan", "--repo", REPO, "--change=" + name)
    for _ in range(4):  # until the plan ticket has been processed
        ws.orch("run", "--max", "1")
        ks = [k for k, r in _state(ws)["specs"].items() if k.endswith("/" + name) and r["tickets"]]
        if ks:
            return ks
    return []


def _assert_held(ws, rec, before):
    epic = ws.issues(REPO)[rec["epic"]]
    assert "needs-human" in epic["labels"]
    assert set(_branches(ws)) == before
    wt = ws.root.parent / ".orch-worktrees"
    assert not wt.exists() or not [p for p in wt.rglob("*") if p.name.startswith("csaf-toolkit-")]
    assert rec["tickets"]
    for tid in rec["tickets"]:
        assert ws.issues(REPO)[tid]["status"] == "open"
        st = _state(ws).get("tickets", {}).get(f"{REPO}:{tid}", {})
        assert not st.get("attempts")


# ------------------------------------------------------------------ REQ-522


def _replan_state():
    rec = {
        "integration": True,
        "format": "replan",
        "epic": "x-7",
        "branch_prefix": "fix",
        "tickets": {"x-7.1": [], "x-7.2": []},
    }
    return rec, {"specs": {f"{DB}:replan/x-7": rec}, "index": {}, "tickets": {}}


def test_req522_sub_tickets_and_final_run_start_from_the_integration_branch(env):
    repo, calls, humans = env
    rec, s = _replan_state()
    base = g(repo, "rev-parse", "develop")
    for tid in ("x-7.1", "x-7"):
        got = gitops.ticket_worktree(DB, {"id": tid, "title": "t"}, s)
        assert got is not None
        assert g(repo, "rev-parse", "refs/heads/fix/replan-x-7") == base
        assert g(got[0], "rev-parse", "HEAD") == base
    assert rec["integration_branch"] == "fix/replan-x-7"
    assert gitops.ticket_base(DB, {"id": "x-7"}, s) == "develop"
    assert gitops.ticket_base(DB, {"id": "x-7.1"}, s) == "fix/replan-x-7"
    assert not humans


def test_req522_conflict_holds_sub_tickets_and_the_replanned_ticket(env):
    repo, calls, humans = env
    rec, s = _replan_state()
    assert ensure(f"{DB}:replan/x-7", rec)
    g(repo, "checkout", "-q", "fix/replan-x-7")
    (repo / "f").write_text("branch\n")
    g(repo, "commit", "-qam", "branch change")
    g(repo, "checkout", "-q", "develop")
    (repo / "f").write_text("develop\n")
    g(repo, "commit", "-qam", "develop change")
    head = g(repo, "rev-parse", "refs/heads/fix/replan-x-7")
    rec["conflict"] = ["f"]  # the stored form is the list of paths
    for tid in ("x-7.1", "x-7.2", "x-7"):
        assert gitops.ticket_worktree(DB, {"id": tid, "title": "t"}, s) is None
    assert g(repo, "rev-parse", "refs/heads/fix/replan-x-7") == head


def _commit_on(repo, branch, name, text):
    g(repo, "checkout", "-q", branch)
    (repo / name).write_text(text)
    g(repo, "add", name)
    g(repo, "commit", "-qm", f"{name} on {branch}")
    g(repo, "checkout", "-q", "develop")


def test_req522_sub_ticket_merges_into_the_integration_branch_without_approval(env, monkeypatch):
    repo, calls, humans = env
    monkeypatch.setitem(C.repos[DB], "require_approval", True)
    rec, s = _replan_state()
    assert ensure(f"{DB}:replan/x-7", rec)
    develop = g(repo, "rev-parse", "refs/heads/develop")
    g(repo, "branch", "feature/x-7.1-t", "refs/heads/fix/replan-x-7")
    _commit_on(repo, "feature/x-7.1-t", "sub", "one\n")
    labels: list = []
    verdicts = _hooks(monkeypatch, labels)
    gitops.merge_or_hold(DB, {"id": "x-7.1"}, s)
    assert verdicts == []  # no approval check, no hold: the target is the integration branch
    assert labels == [("x-7.1", "ready-to-merge")]
    assert gitops.ticket_base(DB, {"id": "x-7.1"}, s) == "fix/replan-x-7"
    ok, kind, why = _vcs_merge_into(
        DB, "feature/x-7.1-t", "fix/replan-x-7", allowed=lambda b: b == "fix/replan-x-7"
    )
    assert ok, why
    assert g(repo, "show", "refs/heads/fix/replan-x-7:sub") == "one"
    assert g(repo, "rev-parse", "refs/heads/develop") == develop
    # the replanned ticket itself still waits for approval against develop
    verdicts.clear()
    gitops.merge_or_hold(DB, {"id": "x-7"}, s)
    assert verdicts == [True]


def test_req522_replanned_member_builds_on_the_same_record(env, monkeypatch):
    repo, calls, humans = env
    rec, s = _replan_state()
    assert ensure(f"{DB}:replan/x-7", rec)
    for tid in ("x-7.2.1", "x-7.2.2"):
        assert gitops.change_of(DB, tid, s) == change_repo(s).get(DB, "replan/x-7")
        assert gitops.ticket_base(DB, {"id": tid}, s) == "fix/replan-x-7"
        got = gitops.ticket_worktree(DB, {"id": tid, "title": "t"}, s)
        assert got is not None
    assert list(s["specs"]) == [f"{DB}:replan/x-7"]  # no second replan record


def test_req522_replanned_ticket_prompt_base_is_the_base_branch(env):
    rec, s = _replan_state()
    assert gitops.ticket_base(DB, {"id": "x-7"}, s) == "develop"  # BASE of the final run
    assert gitops.approval_branch(DB, "x-7", {"id": "x-7", "title": "t"}, s) != "fix/replan-x-7"


def test_req522_base_conflict_holds_the_record_and_names_the_paths(env):
    repo, calls, humans = env
    rec, s = _replan_state()
    assert ensure(f"{DB}:replan/x-7", rec)
    _commit_on(repo, "fix/replan-x-7", "f", "branch\n")
    _commit_on(repo, "develop", "f", "develop\n")
    head = g(repo, "rev-parse", "refs/heads/fix/replan-x-7")
    for tid in ("x-7.1", "x-7.2", "x-7"):
        assert gitops.ticket_worktree(DB, {"id": tid, "title": "t"}, s) is None
        assert g(repo, "rev-parse", "refs/heads/fix/replan-x-7") == head
        if tid == "x-7.1":
            assert rec["conflict"] == ["f"]
            assert [h[0] for h in humans] == ["x-7"] and "f" in humans[0][1]
    assert len(humans) == 1
