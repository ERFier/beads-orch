"""sync_with_base, ensure_base, unmerged_paths and paths_text on temporary git repos."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from beads_orch import gitops
from tests.test_gitops import TW_KEY, _s, commit, g


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    g(r, "init", "-q", "-b", "develop")
    g(r, "config", "user.email", "t@example.com")
    g(r, "config", "user.name", "T")
    g(r, "config", "commit.gpgsign", "false")
    commit(r, "README.md", "one\n", "init")
    g(r, "checkout", "-q", "-b", "feature/x")
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    return r


def test_paths_text():
    assert gitops.paths_text([]) == "(no paths reported)"
    assert gitops.paths_text(["a", "b", "c"]) == "a, b, c"
    names = [f"f{i}" for i in range(30)]
    assert gitops.paths_text(names) == ", ".join(names[:20]) + " (+10 more)"


# ---------------------------------------------------------------- send_back


@pytest.fixture
def sb(repo, monkeypatch):
    calls: dict[str, list] = {
        "label_rm": [],
        "label_add": [],
        "notify": [],
        "status": [],
        "role": [],
    }
    monkeypatch.setattr(gitops, "label_rm", lambda db, t, lb: calls["label_rm"].append(lb))
    monkeypatch.setattr(gitops, "label_add", lambda db, t, lb: calls["label_add"].append(lb))
    monkeypatch.setattr(gitops, "notify", lambda msg, title="": calls["notify"].append(msg))
    monkeypatch.setattr(gitops, "set_status", lambda db, t, v: calls["status"].append(v))
    monkeypatch.setattr(gitops, "set_role", lambda db, t, a, b: calls["role"].append((a, b)))
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "C", SimpleNamespace(general={}))
    monkeypatch.setattr(gitops, "wt_path", lambda db, tid: str(repo))
    s = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    return s, calls


def test_kinds_still_exports_needs_human():
    from beads_orch.kinds import needs_human

    assert needs_human is gitops.needs_human


@pytest.fixture
def dm(monkeypatch):
    """do_merge with the git and Beads steps replaced by recorders."""
    calls = {"ensure": 0, "gate": 0, "merge_into": [], "close": [], "update-ref": 0}
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: [])
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "worktree", lambda db, i, st, base=None: ("/wt", "feature/x"))
    monkeypatch.setattr(gitops, "repo_path", lambda db: "/repo")
    monkeypatch.setattr(gitops, "_head", lambda path, rev="HEAD": "abc")
    monkeypatch.setattr(gitops, "label_rm", lambda *a: None)
    monkeypatch.setattr(gitops, "remove_worktree", lambda *a: None)
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "bd_close", lambda db, tid, why: calls["close"].append(why))

    def ensure(db, path, base=None):
        calls["ensure"] += 1
        return "ok", []

    def gate(*a, **k):
        calls["gate"] += 1
        return True, "", "code"

    monkeypatch.setattr(gitops, "ensure_base", ensure)
    monkeypatch.setattr(gitops, "run_gate", gate)
    results = []

    def merge_into(db, branch, target):
        calls["merge_into"].append((branch, target))
        return results.pop(0)

    monkeypatch.setattr(gitops, "merge_into", merge_into)
    return calls, results


def test_do_merge_target_moved_once_merges_after_second_base_check(dm):
    calls, results = dm
    results += [(False, "conflict", "target moved"), (True, "", "")]
    assert gitops.do_merge("db", "t-1", _s()) == (True, "", "")
    assert calls["ensure"] == 2 and calls["gate"] == 2
    assert calls["close"] == ["Merged into develop"]


def test_do_merge_target_moved_twice_returns_moved(dm):
    calls, results = dm
    s = _s()
    results += [(False, "conflict", "target moved"), (False, "conflict", "target moved again")]
    assert gitops.do_merge("db", "t-1", s) == (False, "target moved again", "moved")
    assert calls["ensure"] == 2 and calls["close"] == []
    assert gitops.tstate(s, "db", "t-1").get("sendbacks", 0) == 0


@pytest.mark.parametrize("kind", ["checkout", "env"])
def test_do_merge_returns_other_merge_kinds_as_is(dm, kind):
    calls, results = dm
    results.append((False, kind, "why"))
    assert gitops.do_merge("db", "t-1", _s()) == (False, "why", kind)
    assert calls["ensure"] == 1


def test_do_merge_branch_moved_during_gate(dm, monkeypatch):
    calls, _ = dm
    monkeypatch.setattr(gitops, "_head", lambda path, rev="HEAD": "abc" if path == "/wt" else "def")
    ok, why, kind = gitops.do_merge("db", "t-1", _s())
    assert (ok, kind) == (False, "moved") and calls["merge_into"] == []


def test_do_merge_second_base_check_conflict(dm, monkeypatch):
    calls, results = dm
    results.append((False, "conflict", "target moved"))
    seen = iter([("ok", []), ("conflict", ["a.txt"])])
    monkeypatch.setattr(gitops, "ensure_base", lambda db, path, base=None: next(seen))
    ok, why, kind = gitops.do_merge("db", "t-1", _s())
    assert (ok, kind) == (False, "conflict") and "a.txt" in why


def test_do_merge_gate_failure_kinds(dm, monkeypatch):
    monkeypatch.setattr(gitops, "run_gate", lambda *a, **k: (False, "red", "env"))
    assert gitops.do_merge("db", "t-1", _s())[2] == "env"
    monkeypatch.setattr(gitops, "run_gate", lambda *a, **k: (False, "red", "code"))
    assert gitops.do_merge("db", "t-1", _s())[2] == "gate"


def test_do_merge_open_children(dm, monkeypatch):
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: ["t-1.1"])
    assert gitops.do_merge("db", "t-1", _s())[2] == "children"


def test_do_merge_non_movable_target_raises_before_update_ref(dm, monkeypatch):
    calls, _ = dm
    monkeypatch.setattr(gitops, "movable", lambda db, target, s: False)
    with pytest.raises(ValueError):
        gitops.do_merge("db", "t-1", _s())
    assert calls["merge_into"] == [] and calls["ensure"] == 0


@pytest.fixture
def integration(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(gitops, "repo_path", lambda db: repo)
    monkeypatch.setattr(gitops, "C", SimpleNamespace(wt_root=tmp_path / "worktrees"))
    calls = {"human": [], "remove": [], "log": []}
    monkeypatch.setattr(gitops, "needs_human", lambda *a: calls["human"].append(a))
    monkeypatch.setattr(gitops, "label_rm", lambda *a: calls["remove"].append(a))
    monkeypatch.setattr(gitops, "log", calls["log"].append)
    # Keep the main checkout on an unrelated branch, including tracked dirt.
    g(repo, "checkout", "-q", "-b", "human")
    rec = {"integration_branch": "feature/x", "epic": "epic", "integration": True}
    return rec, calls


@pytest.fixture
def ei(repo, monkeypatch):
    g(repo, "checkout", "-q", "develop")
    g(repo, "branch", "-D", "feature/x")
    calls: list[tuple] = []
    humans: list[tuple] = []
    real = gitops.git
    state = {"fail_branch": False}

    def rec_git(*args, cwd, check=True, timeout=None):
        calls.append(args)
        if args[0] == "branch" and state["fail_branch"]:
            return subprocess.CompletedProcess(args, 1, "", "boom")
        return real(*args, cwd=cwd, check=check, timeout=timeout)

    monkeypatch.setattr(gitops, "git", rec_git)
    monkeypatch.setattr(gitops, "C", SimpleNamespace(general={}))
    monkeypatch.setattr(gitops, "repo_path", lambda db: repo)
    monkeypatch.setattr(gitops, "needs_human", lambda db, tid, why: humans.append((tid, why)))
    monkeypatch.setattr(gitops, "log", lambda *a, **k: None)
    return repo, calls, humans, state


# ------------------------------------------------------------------ base keyword


# ------------------------------------------------------------------ ticket_worktree


@pytest.fixture
def tw(tmp_path, monkeypatch):
    """ticket_worktree with a recording `worktree` and a scripted `ensure_integration`."""
    out = {"worktrees": [], "ensured": [], "ensure_result": True, "sync_result": "ok", "synced": []}
    monkeypatch.setattr(gitops, "wt_path", lambda db, tid: tmp_path / db / tid)
    monkeypatch.setattr(
        gitops,
        "worktree",
        lambda db, i, st, base=None: out["worktrees"].append(base) or (tmp_path, "b"),
    )

    def ensure(db, k, rec):
        out["ensured"].append(k)
        return out["ensure_result"]

    def sync(db, k, rec):
        out["synced"].append(k)
        return out["sync_result"], []

    monkeypatch.setattr(gitops, "ensure_integration", ensure)
    monkeypatch.setattr(gitops, "sync_integration", sync)
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    out["state"] = lambda **rec: {
        "tickets": {},
        "index": {},
        "specs": {
            TW_KEY: {
                "integration": True,
                "epic": "db-1",
                "integration_branch": "feature/x",
                "tickets": {"db-1.1": ["1.1"]},
                **rec,
            }
        },
    }
    return out


def test_ticket_worktree_member_ensures_branch_then_uses_it(tw):
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"]()) is not None
    assert tw["ensured"] == [TW_KEY] and tw["synced"] == [TW_KEY]
    assert tw["worktrees"] == ["feature/x"]


@pytest.mark.parametrize("result", ["conflict", "retry"])
def test_ticket_worktree_none_when_sync_integration_does_not_finish(tw, result):
    tw["sync_result"] = result
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"]()) is None
    assert tw["synced"] == [TW_KEY] and tw["worktrees"] == []


def test_ticket_worktree_existing_worktree_skips_ensure(tw, tmp_path):
    (tmp_path / "db" / "db-1.1").mkdir(parents=True)
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"]()) is not None
    assert tw["ensured"] == [] and tw["worktrees"] == ["feature/x"]


def test_ticket_worktree_without_change_uses_base(tw):
    assert gitops.ticket_worktree("db", {"id": "db-9"}, tw["state"]()) is not None
    assert tw["ensured"] == [] and tw["worktrees"] == ["develop"]


def test_ticket_worktree_none_for_blocked_record(tw):
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"](blocked="why")) is None
    assert tw["ensured"] == [] and tw["worktrees"] == []


def test_ticket_worktree_none_for_conflicting_change(tw):
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"](conflict="x")) is None
    assert tw["worktrees"] == []


def test_ticket_worktree_none_when_ensure_integration_fails(tw):
    tw["ensure_result"] = False
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"]()) is None
    assert tw["ensured"] == [TW_KEY] and tw["worktrees"] == []


def test_ticket_worktree_done_record_falls_back_to_base(tw):
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"](done=True)) is not None
    assert tw["worktrees"] == ["develop"]


# ------------------------------------------------------------------ check_changes / do_merge hold


@pytest.fixture
def cc(repo, monkeypatch):
    """A real repo with feature/x as integration branch; labels and logs recorded."""
    out = {"removed": [], "labels": [], "logs": [], "ensure": True}
    monkeypatch.setattr(gitops, "all_dbs", lambda: ["db"])
    monkeypatch.setattr(gitops, "repo_path", lambda db: repo)
    monkeypatch.setattr(gitops, "label_rm", lambda db, tid, lab: out["removed"].append((tid, lab)))
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid, "labels": out["labels"]})
    monkeypatch.setattr(gitops, "log", out["logs"].append)

    def ensure(db, k, rec):
        if not out["ensure"]:
            rec["blocked"] = "bad name"
        return out["ensure"]

    monkeypatch.setattr(gitops, "ensure_integration", ensure)

    def state(**rec):
        base = {"integration": True, "epic": "db-1", "integration_branch": "feature/x"}
        return {"specs": {TW_KEY: {**base, **rec}}}

    out["state"] = state
    return out


@pytest.fixture
def dmh(cc, monkeypatch):
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid, "labels": []})
    monkeypatch.setattr(gitops, "tstate", lambda s, db, tid: {})
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "movable", lambda db, target, s: True)

    def boom(*a, **k):
        raise AssertionError("must not get here")

    monkeypatch.setattr(gitops, "worktree", boom)
    monkeypatch.setattr(gitops, "merge_into", boom)
    return cc
