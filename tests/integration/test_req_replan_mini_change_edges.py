"""Security and edge cases of the replanned mini change (ADR-0105, REQ-521..REQ-523).

Temporary git repos with every subprocess argv recorded; Beads, the gate and notifications are
faked in-process. These tests add the invariants the scenario tests do not show: untrusted ids,
hostile branch names, a foreign branch, no push and no tag, one move of the base branch, a ticket
closed by hand, malformed state and idempotence.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops, specs
from beads_orch.app import merge as app_merge
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform.config import C
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.merges import steps as merge_steps

pytestmark = pytest.mark.component("change")

DB = "db"
KEY = f"{DB}:replan/x-7"
PARENT = {"id": "x-7", "title": "Parent", "issue_type": "bug", "labels": []}
HOSTILE = ("x-9.1", "--db=/tmp/x")


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, name, text):
    (Path(repo) / name).write_text(text)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)


def rev(repo, name):
    return g(repo, "rev-parse", f"refs/heads/{name}")


def row(tid, role="impl"):
    return {"id": tid, "status": "open", "labels": [f"role:{role}"]}


class Env:
    def __init__(self, repo):
        self.repo = repo
        self.argv: list[list[str]] = []
        self.rows: list[dict] = []
        self.logs: list[str] = []
        self.humans: list[tuple[str, str]] = []
        self.closed: list[str] = []

    def git_calls(self):
        return [a[1:] for a in self.argv if a and Path(a[0]).name == "git"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "Test")
    g(repo, "config", "user.email", "test@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    commit(repo, "f", "x\n")
    e = Env(repo)
    monkeypatch.setattr(C, "root", tmp_path, raising=False)
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "qdir", tmp_path / "data" / "questions", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"bug": "fix"}}, raising=False)
    monkeypatch.setattr(
        C,
        "repos",
        {DB: {"path": "repo", "base_branch": "develop", "integration_branches": True}},
        raising=False,
    )
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(
        C,
        "roles",
        {"impl": {"kind": "work"}, "replan": {"kind": "replan"}, "review": {"kind": "review"}},
        raising=False,
    )
    real = subprocess.Popen.__init__

    def record(self, args, *a, **kw):
        if isinstance(args, list | tuple):
            e.argv.append([str(x) for x in args])
        real(self, args, *a, **kw)

    monkeypatch.setattr(subprocess.Popen, "__init__", record)
    monkeypatch.setattr("beads_orch.app.gitops.save_state", lambda s: None)
    monkeypatch.setattr(
        "beads_orch.app.gitops.needs_human", lambda db, tid, why: e.humans.append((tid, why))
    )
    monkeypatch.setattr("beads_orch.app.gitops.open_issues", lambda db: e.rows)
    monkeypatch.setattr("beads_orch.app.gitops.issue", lambda db, tid: {"id": tid, "title": "t"})
    monkeypatch.setattr("beads_orch.app.gitops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.gitops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.gitops.bd_close", lambda db, tid, why: e.closed.append(tid))
    monkeypatch.setattr("beads_orch.app.gitops.label_rm", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.label_add", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.emit", lambda *a, **k: None)

    def run_gate(db, i, path, merge=False, st=None, **kw):
        assert Path(path).is_dir()
        return True, "", "code"

    monkeypatch.setattr(gates, "run_gate", run_gate)
    return e


def fresh_state(**extra):
    return {"specs": {}, "index": {}, "tickets": {}, **extra}


def replan_rec(prefix="fix", **extra):
    return {
        "format": "replan",
        "epic": "x-7",
        "integration": True,
        "branch_prefix": prefix,
        "tickets": {"x-7.1": [], "x-7.2": []},
        **extra,
    }


def branches(repo):
    return set(g(repo, "for-each-ref", "refs/heads", "--format=%(refname:short)").split())


# ------------------------------------------------------------------ untrusted ids


def test_req521_record_lists_only_open_descendants_read_from_bd_list(env):
    # ids a replanner's result may list (outside x-7, option-like) are not in `bd list` below x-7
    env.rows = [row("x-7.1"), row("x-7.2"), *(row(h) for h in HOSTILE), row("x-70.1"), row("x-7")]
    s = fresh_state()
    assert gitops.open_replan_change(DB, PARENT, s) == KEY
    rec = s["specs"][KEY]
    assert rec["tickets"] == {"x-7.1": [], "x-7.2": []}
    assert rec["epic"] == "x-7" and rec["branch_prefix"] == "fix"
    for tid in ("x-7.1", "x-7.2"):
        assert gitops.ticket_worktree(DB, {"id": tid, "title": "t"}, s) is not None
    dump = json.dumps(s)
    flat = [" ".join(c) for c in env.git_calls()]
    for bad in HOSTILE:
        assert bad not in dump
        assert not [c for c in flat if bad in c]
        assert not [a for a in env.argv if bad in " ".join(a)]


# ------------------------------------------------------------------ branch name (REQ-104 (g))


@pytest.mark.parametrize("prefix", ["-x", "a..b", "x@{1}", "a b"])
def test_req522_hostile_branch_label_holds_the_record(env, prefix):
    env.rows = [row("x-7.1"), row("x-7.2")]
    parent = {**PARENT, "labels": [f"branch:{prefix}"]}
    s = fresh_state()
    assert gitops.open_replan_change(DB, parent, s) == KEY
    rec = s["specs"][KEY]
    assert rec["branch_prefix"] == prefix  # stored as read; refused when the branch is made
    before = branches(env.repo)
    for tid in ("x-7.1", "x-7.2", "x-7"):
        assert gitops.ticket_worktree(DB, {"id": tid, "title": "t"}, s) is None
    assert isinstance(rec["blocked"], str) and "x-7" in rec["blocked"]
    assert "integration_branch" not in rec
    # the change is held; a member it cannot take is held too (one needs-human each, cx32s.5)
    assert {h[0] for h in env.humans} >= {"x-7"} and {h[0] for h in env.humans} <= {
        "x-7",
        "x-7.1",
        "x-7.2",
    }
    assert branches(env.repo) == before == {"develop"}
    assert not [c for c in env.git_calls() if c[:1] == ["branch"] or c[:2] == ["worktree", "add"]]
    assert not (C.wt_root / DB).exists()
    assert gitops.change_of(DB, "x-7.1", s) is None  # held records do not dispatch


def test_req522_foreign_branch_blocks_and_stays_unchanged(env):
    g(env.repo, "branch", "fix/replan-x-7")
    g(env.repo, "checkout", "-q", "fix/replan-x-7")
    commit(env.repo, "human", "human work\n")
    g(env.repo, "checkout", "-q", "develop")
    head = rev(env.repo, "fix/replan-x-7")
    env.argv.clear()  # drop the test's own setup calls
    s = fresh_state(specs={KEY: replan_rec()})
    for tid in ("x-7.1", "x-7"):
        assert gitops.ticket_worktree(DB, {"id": tid, "title": "t"}, s) is None
    rec = s["specs"][KEY]
    assert "was not created by orch" in rec["blocked"] and "integration_branch" not in rec
    assert [h[0] for h in env.humans][:1] == ["x-7"]
    assert rev(env.repo, "fix/replan-x-7") == head
    assert not [c for c in env.git_calls() if c[:1] == ["branch"] or c[:2] == ["worktree", "add"]]
    assert not [c for c in env.git_calls() if "-D" in c or "-f" in c or "--force" in c]
    assert not (C.wt_root / DB).exists()


# ------------------------------------------------------------------ the whole mini change


def run_mini_change(env, s):
    """Open, merge one member, merge the replanned ticket; returns the develop ids seen."""
    env.rows = [row("x-7.1"), row("x-7.2")]
    assert gitops.open_replan_change(DB, PARENT, s) == KEY
    seen = {"start": rev(env.repo, "develop")}
    path, _ = gitops.ticket_worktree(DB, {"id": "x-7.1", "title": "one"}, s)
    commit(path, "sub1.py", "one\n")
    env.rows = [row("x-7.2")]
    assert gitops.do_merge(DB, "x-7.1", s) == (True, "", "")
    seen["member"] = rev(env.repo, "develop")
    seen["integration"] = rev(env.repo, "fix/replan-x-7")
    env.rows = []
    path, _ = gitops.ticket_worktree(DB, {"id": "x-7", "title": "Parent"}, s)
    commit(path, "own.py", "own\n")
    assert gitops.do_merge(DB, "x-7", s) == (True, "", "")
    seen["end"] = rev(env.repo, "develop")
    return seen


def test_req523_base_branch_moves_once_and_nothing_is_pushed_or_tagged(env):
    s = fresh_state(tickets={})
    seen = run_mini_change(env, s)
    # member merges move only the integration branch; develop moves by the replanned merge only
    assert seen["member"] == seen["start"]
    assert seen["integration"] != seen["start"]
    parents = g(env.repo, "rev-list", "--parents", "-n1", seen["end"]).split()[1:]
    assert len(parents) == 2 and parents[0] == seen["start"]
    assert g(env.repo, "rev-list", "--count", f"{seen['start']}..develop", "--first-parent") == "1"
    files = set(g(env.repo, "ls-tree", "--name-only", "develop").split())
    assert {"sub1.py", "own.py"} <= files
    assert "fix/replan-x-7" not in branches(env.repo) and s["specs"][KEY]["done"] is True
    calls = env.git_calls()
    # develop is checked out in the test repo, so its one move is the fast-forward of that
    # checkout to the merge commit; the member merge moved the unchecked-out integration branch
    ffs = [c for c in calls if c[:1] == ["merge"]]
    assert [c[1:2] for c in ffs] == [["--ff-only"]] and seen["end"] in ffs[0]
    refs = [c for c in calls if c[:1] == ["update-ref"] and "-d" not in c]
    assert refs and all("refs/heads/fix/replan-x-7" in c for c in refs)
    deletes = [c for c in calls if c[:1] == ["branch"] and ("-D" in c or "-d" in c)]
    # only branches orch made: the two ticket branches and the integration branch, never develop
    assert {c[-1] for c in deletes} == {
        "fix/replan-x-7",
        s["tickets"][f"{DB}:x-7"]["branch"],
        s["tickets"][f"{DB}:x-7.1"]["branch"],
    }
    for c in calls:
        assert c[:1] not in (["push"], ["tag"], ["send-pack"], ["fetch"], ["remote"])
        assert "push" not in c and "--tags" not in c
    assert g(env.repo, "tag", "--list") == ""
    assert not [a for a in env.argv if Path(a[0]).name == "git" and "push" in a]


def test_req523_review_request_pushes_only_the_replanned_tickets_branch(env, monkeypatch, tmp_path):
    remote = tmp_path / "origin.git"
    g(tmp_path, "init", "-q", "--bare", str(remote))
    g(env.repo, "remote", "add", "origin", str(remote))
    g(env.repo, "push", "-q", "origin", "develop")  # test setup: the published base
    monkeypatch.setitem(C.repos[DB], "review_requests", {"provider": "none", "remote": "origin"})
    env.argv.clear()
    s = fresh_state(tickets={})
    env.rows = [row("x-7.1"), row("x-7.2")]
    assert gitops.open_replan_change(DB, PARENT, s) == KEY
    path, _ = gitops.ticket_worktree(DB, {"id": "x-7", "title": "Parent"}, s)
    commit(path, "own.py", "own\n")
    member_branch = gitops.approval_branch(DB, "x-7.1", {"id": "x-7.1", "title": "one"}, s)
    own_branch = gitops.approval_branch(DB, "x-7", {"id": "x-7", "title": "Parent"}, s)
    assert own_branch == s["tickets"][f"{DB}:x-7"]["branch"]
    assert "fix/replan-x-7" not in (own_branch, member_branch)
    tip = gitops.approval_tip(DB, "x-7", {"id": "x-7", "title": "Parent"}, s)
    assert tip == rev(env.repo, own_branch)
    got = ops.push_review_branch(DB, own_branch, tip)
    assert got.ok, got.reason
    pushes = [c for c in env.git_calls() if c[:1] == ["push"]]
    assert len(pushes) == 1 and not [a for a in pushes[0] if "replan" in a and "x-7-" not in a]
    assert "--force" not in pushes[0] and "--tags" not in pushes[0]
    heads = g(remote, "for-each-ref", "refs/heads", "--format=%(refname:short)").split()
    assert sorted(heads) == sorted(["develop", own_branch])
    assert g(remote, "tag", "--list") == ""


# ------------------------------------------------------------------ closed by hand


def test_req523_closed_by_hand_keeps_merged_work_and_replay_logs_nothing(env):
    env.rows = [row("x-7.1"), row("x-7.2")]
    s = fresh_state(tickets={})
    assert gitops.open_replan_change(DB, PARENT, s) == KEY
    path, _ = gitops.ticket_worktree(DB, {"id": "x-7.1", "title": "one"}, s)
    commit(path, "sub1.py", "one\n")
    env.rows = [row("x-7.2")]
    assert gitops.do_merge(DB, "x-7.1", s) == (True, "", "")
    tip = rev(env.repo, "fix/replan-x-7")
    env.logs.clear()
    argv_before = len(env.argv)
    gitops.finish_closed_replans(DB, s, lambda t: t == "x-7")
    assert s["specs"][KEY]["done"] is True
    assert env.logs == [f"{KEY}: x-7 closed without a merge; fix/replan-x-7 kept"]
    assert rev(env.repo, "fix/replan-x-7") == tip and "sub1.py" in g(
        env.repo, "ls-tree", "--name-only", "fix/replan-x-7"
    )
    gitops.finish_closed_replans(DB, s, lambda t: t == "x-7")
    assert len(env.logs) == 1  # a replayed pass logs nothing new
    assert not [c for c in env.git_calls()[argv_before:] if c[:1] in (["branch"], ["update-ref"])]
    assert gitops.movable(DB, "fix/replan-x-7", s) is False  # a done record is not movable


# ------------------------------------------------------------------ malformed state


@pytest.mark.parametrize("tickets", ["x-7.1,x-7.2", 7, None])
@pytest.mark.parametrize("prefix", [None, 5, ["fix"], {"a": 1}, ""])
def test_req521_malformed_replan_record_never_stops_the_pass(env, monkeypatch, tickets, prefix):
    rec = replan_rec(prefix=prefix, tickets=tickets)
    s = fresh_state(specs={KEY: rec})
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, t: False)
    monkeypatch.setattr(specs.pool, "slot0_leased", lambda: False)
    specs.sync_specs(s)
    gitops.change_of(DB, "x-7", s, held=True)
    found = gitops.replan_record_of(DB, "x-7", s, held=True)
    assert found == change_repo(s).get(DB, "replan/x-7")
    assert gitops.integration_branch(KEY, found) == "feature/replan-x-7"
    gitops.finish_closed_replans(DB, s, lambda t: False)
    assert not rec.get("done")
    gitops.finish_closed_replans(DB, s, lambda t: True)
    assert rec["done"] is True


# ------------------------------------------------------------------ idempotence


def test_req521_open_twice_gives_the_same_record_and_one_log_line_per_run(env):
    env.rows = [row("x-7.2"), row("x-7.1")]
    s = fresh_state()
    assert gitops.open_replan_change(DB, PARENT, s) == KEY
    first = json.dumps(s, sort_keys=True)
    assert len(env.logs) == 1
    assert gitops.open_replan_change(DB, PARENT, s) == KEY
    assert json.dumps(s, sort_keys=True) == first
    assert len(env.logs) == 2 and env.logs[0] == env.logs[1]
    assert list(s["specs"]) == [KEY]


def test_req523_epic_closed_before_its_merge_is_recorded_is_merged_not_abandoned(env, monkeypatch):
    # the parent's close lands before the mini-change effect records the merge (a pass reads the close
    # first): the closed epic is merged, because its integration branch is in develop
    monkeypatch.setattr(app_merge.GitMergeEffects, "after_close", lambda *a: None)  # the crash
    s = fresh_state(tickets={})
    run_mini_change(env, s)
    assert s["specs"][KEY].get("done") is not True
    env.logs.clear()
    unit = UnitRef(UnitKind.TICKET, DB, "x-7")
    assert merge_steps(s).get(unit) is not None  # the crash left the step
    gitops.finish_closed_replans(DB, s, lambda t: t == "x-7")  # the service finishes it (REQ-656)
    assert s["specs"][KEY].get("done") is not True and env.logs == []
    merge_steps(s).drop(unit)
    gitops.finish_closed_replans(DB, s, lambda t: t == "x-7")
    assert s["specs"][KEY]["done"] is True
    assert env.logs == [f"{KEY}: x-7 merged into develop; fix/replan-x-7 deleted"]
    assert "fix/replan-x-7" not in branches(env.repo)
    assert "own.py" in g(env.repo, "ls-tree", "--name-only", "develop")
    gitops.finish_closed_replans(DB, s, lambda t: t == "x-7")
    assert len(env.logs) == 1  # a replayed pass logs nothing new


def test_req521_plan_epic_with_two_tickets_merges_into_one_integration_branch(env):
    epic = {"id": "x-7", "title": "Measures", "issue_type": "epic", "labels": []}
    s = fresh_state()
    env.rows = [row("x-7.1"), row("x-7.2")]
    assert gitops.open_replan_change(DB, epic, s) == KEY  # as the plan run opens it, after close
    assert list(s["specs"]) == [KEY]
    start = rev(env.repo, "develop")
    for n in (1, 2):
        path, _ = gitops.ticket_worktree(DB, {"id": f"x-7.{n}", "title": "t"}, s)
        commit(path, f"sub{n}.py", "x\n")
        env.rows = [row("x-7.2")] if n == 1 else []
        assert gitops.do_merge(DB, f"x-7.{n}", s) == (True, "", "")
        assert rev(env.repo, "develop") == start
    path, _ = gitops.ticket_worktree(DB, {"id": "x-7", "title": "Measures"}, s)
    commit(path, "own.py", "own\n")
    assert gitops.do_merge(DB, "x-7", s) == (True, "", "")
    assert g(env.repo, "rev-list", "--count", f"{start}..develop", "--first-parent") == "1"
    files = set(g(env.repo, "ls-tree", "--name-only", "develop").split())
    assert {"sub1.py", "sub2.py", "own.py"} <= files
