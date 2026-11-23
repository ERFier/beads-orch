"""REQ-106 (g): a change member whose merge gate fails in files it does not touch is held."""

from __future__ import annotations

import subprocess

import pytest

from beads_orch.app import approval, gitops
from beads_orch.app.gitops import C
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import merges
from beads_orch.store.tickets import tickets as ticket_repo

pytestmark = pytest.mark.component("gate")

_REAL_REOPEN = gitops.reopen_after_merge_failure
KEY = "db:openspec/changes/x"
FAIL = (
    "Acceptance gate failed (pytest). Failing tests: tests/e2e/test_pause.py::test_a. "
    "Reproduce with: pytest.\ntail"
)


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class World:
    def __init__(self, repo, monkeypatch):
        self.repo = repo
        self.state = {
            "index": {},
            "tickets": {},
            "specs": {KEY: {"integration": True, "tickets": {"x.24": [], "x.22.1": []}}},
        }
        self.issues = {
            "x.24": {"id": "x.24", "labels": ["change:x"], "status": "open"},
            "x.22.1": {
                "id": "x.22.1",
                "labels": ["change:x"],
                "status": "open",
                "description": "TEST: pytest tests/e2e/test_pause.py",
            },
        }
        self.deps = []
        self.labels = []
        self.sent = []
        self.dep_ok = True
        mp = monkeypatch
        mp.setattr(gitops, "change_members", lambda db, v: list(self.issues.values()))
        mp.setattr(gitops, "ready", lambda db: [{"id": "x.22.1"}])
        mp.setattr(gitops, "issue", lambda db, tid: self.issues[tid])
        mp.setattr(gitops, "depends_transitively", lambda db, a, b: self.cycle)
        mp.setattr(gitops, "dep_add", lambda *a: self.deps.append(a) or self.dep_ok)
        mp.setattr(gitops, "label_add", lambda *a: self.labels.append(a))
        mp.setattr(gitops, "reopen_after_merge_failure", lambda *a: self.sent.append(a))
        self.cycle = False

    def route(self, why=FAIL):
        return gitops.route_merge_failure("db", self.issues["x.24"], self.state, why, "gate")


@pytest.fixture
def world(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("one\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-qm", "init")
    g(repo, "checkout", "-q", "-b", "feature/x")
    g(repo, "checkout", "-q", "-b", "feature/x-24")
    (repo / "a.py").write_text("a\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-qm", "ticket")
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "feature/x")
    w = World(repo, monkeypatch)
    ticket_repo(w.state).put(
        ticket_repo(w.state).ticket("db", "x.24").evolve(branch="feature/x-24")
    )
    return w


def test_req106_g_stale_tests_with_open_fix_hold(world):
    assert world.route() == "waiting"
    assert world.deps == [("db", "x.24", "x.22.1", "blocks")]
    assert world.labels == [("db", "x.24", "ready-to-merge")]
    st = world.state["tickets"][gitops.key("db", "x.24")]
    assert st["sendbacks"] == 0
    assert st["history"] == ["Held behind x.22.1: merge gate failed in tests/e2e/test_pause.py"]
    assert world.sent == []


def test_sent_back_when_ticket_touches_the_failing_file(world):
    g(world.repo, "checkout", "-q", "feature/x-24")
    (world.repo / "tests" / "e2e").mkdir(parents=True)
    (world.repo / "tests/e2e/test_pause.py").write_text("x\n")
    g(world.repo, "add", "-A")
    g(world.repo, "commit", "-qm", "touch")
    assert world.route() == "sent back"
    assert world.deps == []


@pytest.mark.parametrize(
    "case", ["no-candidate", "no-failing-test", "cycle", "git-fails", "refused"]
)
def test_sent_back_as_before(world, case):
    why = FAIL
    if case == "no-candidate":
        world.issues["x.22.1"]["description"] = "TEST: pytest tests/other.py"
    elif case == "no-failing-test":
        why = "Acceptance gate failed (pytest).\ntail"
    elif case == "cycle":
        world.cycle = True
    elif case == "git-fails":
        ticket_repo(world.state).put(
            ticket_repo(world.state).ticket("db", "x.24").evolve(branch="feature/missing")
        )
    elif case == "refused":
        world.dep_ok = False
    assert world.route(why) == "sent back"
    assert world.labels == []
    assert world.sent


class Merge:
    """One ready-to-merge ticket `x.24` whose blockers and merge gate runs are scripted."""

    def __init__(self, monkeypatch, capsys):
        self.blockers = ["x.22.1"]
        self.merges = []
        self.capsys = capsys
        self.state = {"approvals": {}}
        row = {"id": "x.24", "labels": ["ready-to-merge"]}
        mp = monkeypatch
        loop._MERGE_BLOCKED.clear()
        mp.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["db"])
        mp.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["db"])
        mp.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["db"])
        mp.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["db"])
        mp.setattr("beads_orch.app.loop.order.open_issues", lambda db: [row])
        mp.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: [row])
        mp.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: [row])
        mp.setattr("beads_orch.app.loop.merges.open_issues", lambda db: [row])
        mp.setattr("beads_orch.app.loop.housekeeping.has_label", lambda db, x, lab: True)
        mp.setattr("beads_orch.app.loop.merges.has_label", lambda db, x, lab: True)
        mp.setattr("beads_orch.app.loop.order.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.housekeeping.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.recovery.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.merges.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.run.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.order.held_change", lambda db, tid, s: None)
        mp.setattr("beads_orch.app.loop.merges.held_change", lambda db, tid, s: None)
        mp.setattr("beads_orch.app.loop.merges.ticket_base", lambda db, x, s: "feature/x")
        mp.setattr("beads_orch.app.loop.merges.base_of", lambda db: "develop")
        mp.setattr("beads_orch.app.loop.merges.open_blockers", lambda db, i: list(self.blockers))
        mp.setattr(approval, "mode", lambda db: False)
        mp.setattr(approval, "forced", lambda s, db, tid: False)
        mp.setattr(
            "beads_orch.app.loop.merges.do_merge",
            lambda *a, **k: self.merges.append((a, k)) or (True, "", ""),
        )

    def run(self):
        merges._merge_pending_ready(self.state)
        return [x for x in self.capsys.readouterr().out.splitlines() if "merge waits" in x]


@pytest.fixture
def merge(monkeypatch, capsys):
    return Merge(monkeypatch, capsys)


def test_req106_g_blocker_open_two_passes(merge):
    assert len(merge.run()) == 1
    assert merge.run() == []
    assert merge.merges == []


def test_blocker_closed_merges_with_fresh_gate(merge):
    merge.run()
    merge.blockers = []
    assert merge.run() == []
    assert [a[3] for a, _ in merge.merges] == ["feature/x"]


def test_approved_unit_with_open_blocker_keeps_its_approval(merge, monkeypatch):
    entry = {"tip": "abc", "by": "me"}
    merge.state["approvals"] = {"db:x.24": entry}
    monkeypatch.setattr(merges, "_clean_approvals", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.approval_of", lambda s, db, tid: entry)
    assert len(merge.run()) == 1
    assert merge.merges == []
    assert merge.state["approvals"] == {"db:x.24": entry}


def test_blocking_set_change_logs_again_and_empty_logs_nothing(merge):
    assert len(merge.run()) == 1
    merge.blockers = ["x.22.1", "x.30"]
    assert len(merge.run()) == 1
    merge.blockers = []
    assert merge.run() == []
    assert ("db", "x.24") not in loop._MERGE_BLOCKED


def test_req95_j_one_diff_and_ids_only_as_text(world, monkeypatch):
    calls = []
    real = gitops.git

    def rec(*a, **k):
        calls.append(a)
        return real(*a, **k)

    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", rec)
    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    world.issues["-evil"] = {
        "id": "-evil",
        "labels": ["change:x"],
        "status": "open",
        "description": "TEST: pytest tests/e2e/test_pause.py",
    }
    world.issues["x.22.1"]["description"] = "TEST: pytest tests/other.py"
    assert world.route() == "sent back"
    world.issues["x.22.1"]["description"] = "TEST: pytest tests/e2e/test_pause.py"
    assert world.route() == "waiting"
    diffs = [a for a in calls if a[0] == "diff"]
    assert (
        diffs
        == [
            (
                "diff",
                "--name-only",
                "--no-renames",
                "-z",
                "refs/heads/feature/x...refs/heads/feature/x-24",
                "--",
            )
        ]
        * 2
    )
    assert world.deps == [("db", "x.24", "x.22.1", "blocks")]
    assert all(not str(arg).startswith("-evil") for call in world.deps for arg in call)


def test_req106_g_held_member_moves_no_branch(world):
    before = [g(world.repo, "rev-parse", b) for b in ("feature/x", "develop", "feature/x-24")]
    assert world.route() == "waiting"
    after = [g(world.repo, "rev-parse", b) for b in ("feature/x", "develop", "feature/x-24")]
    assert after == before


def test_req106_h_second_failure_without_candidate_is_sent_back(world, monkeypatch):
    for name in ("label_rm", "set_status", "notify_event"):
        monkeypatch.setattr(gitops, name, lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.wt_path", lambda db, tid: world.repo)
    monkeypatch.setattr("beads_orch.app.gitops.wt_path", lambda db, tid: world.repo)
    assert world.route() == "waiting"
    st = world.state["tickets"][gitops.key("db", "x.24")]
    assert st["sendbacks"] == 0
    world.issues["x.22.1"]["status"] = "closed"
    world.issues["x.22.1"]["description"] = ""
    monkeypatch.setattr(gitops, "ready", lambda db: [])
    monkeypatch.setattr(
        gitops,
        "change_members",
        lambda db, v: [r for r in world.issues.values() if r["status"] == "open"],
    )
    monkeypatch.setattr(gitops, "reopen_after_merge_failure", _REAL_REOPEN)
    assert world.route() == "sent back"
    assert st["sendbacks"] == 1
