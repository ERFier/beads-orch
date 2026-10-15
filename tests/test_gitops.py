"""sync_with_base, ensure_base, unmerged_paths and paths_text on temporary git repos."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import gitops


def g(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def commit(repo: Path, name: str, text: str, msg: str = "c") -> None:
    (repo / name).write_text(text)
    g(repo, "add", name)
    r = g(repo, "commit", "-q", "-m", msg)
    assert r.returncode == 0, r.stderr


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


def advance_develop(repo: Path, name: str, text: str) -> None:
    g(repo, "checkout", "-q", "develop")
    commit(repo, name, text, "develop change")
    g(repo, "checkout", "-q", "feature/x")


def conflict_setup(repo: Path) -> None:
    commit(repo, "README.md", "feature\n", "feature change")
    advance_develop(repo, "README.md", "develop\n")


def has_merge_head(repo: Path) -> bool:
    return g(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0


def is_ancestor(repo: Path, rev: str = "develop") -> bool:
    return g(repo, "merge-base", "--is-ancestor", rev, "HEAD").returncode == 0


def test_sync_leave_conflict(repo):
    conflict_setup(repo)
    assert gitops.sync_with_base("db", str(repo), leave_conflict=True) == "conflict"
    assert has_merge_head(repo)
    assert gitops.unmerged_paths(str(repo)) == ["README.md"]


def test_sync_conflict_aborts_by_default(repo):
    conflict_setup(repo)
    assert gitops.sync_with_base("db", str(repo)) is False
    assert not has_merge_head(repo)
    assert g(repo, "status", "--porcelain").stdout == ""


def test_sync_merges_clean(repo):
    commit(repo, "a.txt", "a\n")
    advance_develop(repo, "b.txt", "b\n")
    assert gitops.sync_with_base("db", str(repo)) is True
    assert is_ancestor(repo)


def test_sync_dirty_worktree_does_nothing(repo):
    advance_develop(repo, "b.txt", "b\n")
    (repo / "README.md").write_text("dirty\n")
    assert gitops.sync_with_base("db", str(repo)) is True
    assert not is_ancestor(repo)


def test_unmerged_paths_failure(tmp_path):
    assert gitops.unmerged_paths(str(tmp_path)) == []


def test_ensure_base_ok(repo):
    assert gitops.ensure_base("db", str(repo)) == ("ok", [])


def test_ensure_base_merged(repo):
    advance_develop(repo, "b.txt", "b\n")
    assert gitops.ensure_base("db", str(repo)) == ("merged", [])
    assert is_ancestor(repo)


def test_ensure_base_conflict(repo):
    conflict_setup(repo)
    assert gitops.ensure_base("db", str(repo)) == ("conflict", ["README.md"])
    assert not has_merge_head(repo)
    assert g(repo, "status", "--porcelain").stdout == ""


def test_ensure_base_failed_merge_without_paths(repo, monkeypatch):
    monkeypatch.setattr(gitops, "base_of", lambda db: "nope")
    calls: list[tuple] = []
    real = gitops.git

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", spy)
    assert gitops.ensure_base("db", str(repo)) == ("conflict", [])
    assert ("merge", "--abort") not in calls


def test_ensure_base_is_ancestor_error_leads_to_merge(repo, monkeypatch):
    real = gitops.git
    seen: list[tuple] = []

    def fake(*args, **kw):
        seen.append(args)
        if args[:2] == ("merge-base", "--is-ancestor"):
            return subprocess.CompletedProcess(args, 128, "", "boom")
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", fake)
    result = gitops.ensure_base("db", str(repo))
    assert result[0] != "ok"
    assert any(a[:1] == ("merge",) for a in seen)


def test_ensure_base_uses_branch_not_tag(repo):
    g(repo, "checkout", "-q", "--orphan", "other")
    commit(repo, "o.txt", "o\n", "unrelated")
    g(repo, "tag", "develop")
    g(repo, "checkout", "-q", "feature/x")
    advance_develop(repo, "b.txt", "b\n")
    assert gitops.ensure_base("db", str(repo)) == ("merged", [])
    assert is_ancestor(repo, "refs/heads/develop")
    assert not is_ancestor(repo, "refs/tags/develop")


def test_paths_text():
    assert gitops.paths_text([]) == "(no paths reported)"
    assert gitops.paths_text(["a", "b", "c"]) == "a, b, c"
    names = [f"f{i}" for i in range(30)]
    assert gitops.paths_text(names) == ", ".join(names[:20]) + " (+10 more)"


def start_conflict(repo: Path) -> None:
    conflict_setup(repo)
    assert gitops.sync_with_base("db", str(repo), leave_conflict=True) == "conflict"


def parents(repo: Path) -> list[str]:
    return g(repo, "log", "-1", "--format=%P").stdout.split()


def test_unresolved_merge_conflict_in_progress(repo):
    start_conflict(repo)
    assert gitops.unresolved_merge(str(repo)) == ["README.md"]


def test_unresolved_merge_staged_with_markers(repo):
    start_conflict(repo)
    g(repo, "add", "README.md")
    assert gitops.unresolved_merge(str(repo)) == ["README.md"]


def test_commit_all_concludes_merge_resolved_to_ours(repo):
    start_conflict(repo)
    (repo / "README.md").write_text("feature\n")
    g(repo, "add", "README.md")
    assert gitops.unresolved_merge(str(repo)) == []
    gitops.commit_all(str(repo), "merge", "body")
    assert len(parents(repo)) == 2
    assert not has_merge_head(repo)


def test_commit_all_concludes_merge_with_changes(repo):
    start_conflict(repo)
    (repo / "README.md").write_text("both\n")
    g(repo, "add", "README.md")
    assert gitops.unresolved_merge(str(repo)) == []
    gitops.commit_all(str(repo), "merge", "body")
    assert len(parents(repo)) == 2


def test_unresolved_merge_whitespace_only(repo):
    (repo / "a.py").write_text("x = 1 \n")
    g(repo, "add", "a.py")
    assert gitops.unresolved_merge(str(repo)) == []


def test_unresolved_merge_check_raises(repo, monkeypatch):
    start_conflict(repo)
    real = gitops.git

    def fake(*args, **kw):
        if args[:2] == ("diff", "--check"):
            raise OSError("boom")
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", fake)
    assert gitops.unresolved_merge(str(repo)) == ["README.md"]


def test_commit_all_nothing_staged_no_merge(repo):
    before = g(repo, "rev-parse", "HEAD").stdout
    gitops.commit_all(str(repo), "s", "b")
    assert g(repo, "rev-parse", "HEAD").stdout == before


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


ISSUE = {"id": "t-1", "labels": ["role:impl-simple"]}


def test_send_back_counts_and_snapshots(repo, sb):
    s, calls = sb
    why = "x" * 400 + "\nsecond"
    assert [gitops.send_back("db", ISSUE, s, why) for _ in range(3)] == [True] * 3
    st = gitops.tstate(s, "db", "t-1")
    assert st["sendbacks"] == 3
    assert len(st["history"]) == 3
    assert all(h.startswith("Sent back: ") and len(h) - 11 <= 300 for h in st["history"])
    tree = g(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
    base = g(repo, "rev-parse", "develop").stdout.strip()
    assert st["sent_back"] == {"tree": tree, "base": base}
    assert calls["label_add"] == []


def test_send_back_stops_at_limit(sb):
    s, calls = sb
    for _ in range(3):
        assert gitops.send_back("db", ISSUE, s, "a")
    assert gitops.send_back("db", ISSUE, s, "last\nmore") is False
    st = gitops.tstate(s, "db", "t-1")
    assert st["sendbacks"] == 3
    assert st["findings"] == "last\nmore"
    assert calls["label_rm"] == ["ready-to-merge"]
    assert calls["label_add"] == ["needs-human"]
    assert any("send-back limit reached: last" in m for m in calls["notify"])


def test_send_back_custom_limit(sb, monkeypatch):
    s, _ = sb
    gitops.C.general = {"max_sendbacks": 1}
    assert gitops.send_back("db", ISSUE, s, "a") is True
    assert gitops.send_back("db", ISSUE, s, "b") is False


@pytest.mark.parametrize("bad", ["x", True, -5])
def test_send_back_bad_count_is_limit(sb, bad):
    s, calls = sb
    gitops.tstate(s, "db", "t-1")["sendbacks"] = bad
    assert gitops.send_back("db", ISSUE, s, "") is False
    assert calls["label_add"] == ["needs-human"]


def test_send_back_without_head_drops_snapshot(sb, monkeypatch):
    s, _ = sb
    st = gitops.tstate(s, "db", "t-1")
    st["sent_back"] = {"tree": "a", "base": "b"}
    monkeypatch.setattr(gitops, "_head", lambda *a, **k: "")
    assert gitops.send_back("db", ISSUE, s, "a", path="/nowhere") is True
    assert "sent_back" not in st


def test_reopen_below_limit(sb):
    s, calls = sb
    gitops.reopen_after_merge_failure("db", ISSUE, s, "conflict\nx")
    assert calls["status"] == ["open"]
    assert calls["role"] == [("impl-simple", "impl-complex")]
    assert any("sent back" in m for m in calls["notify"])


def test_reopen_at_limit(sb):
    s, calls = sb
    gitops.tstate(s, "db", "t-1")["sendbacks"] = 3
    gitops.reopen_after_merge_failure("db", ISSUE, s, "conflict")
    assert calls["status"] == [] and calls["role"] == []
    assert not any("sent back" in m for m in calls["notify"])


def test_kinds_still_exports_needs_human():
    from beads_orch.kinds import needs_human

    assert needs_human is gitops.needs_human


@pytest.mark.parametrize(
    ("kind", "outcome"),
    [("moved", "waiting"), ("change", "waiting"), ("checkout", "held"), ("gate", "sent back")],
)
def test_route_merge_failure(sb, kind, outcome):
    s, calls = sb
    assert gitops.route_merge_failure("db", ISSUE, s, "why", kind) == outcome
    if outcome == "waiting":
        assert calls["label_add"] == ["ready-to-merge"]
        assert calls["notify"] == [] and calls["status"] == []
        assert gitops.tstate(s, "db", "t-1").get("sendbacks", 0) == 0
    elif outcome == "held":
        assert calls["label_add"] == ["ready-to-merge", "needs-human"]
    else:
        assert calls["status"] == ["open"]


def _s():
    return {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}


@pytest.fixture
def dm(monkeypatch):
    """do_merge with the git and Beads steps replaced by recorders."""
    calls = {"ensure": 0, "gate": 0, "merge_into": [], "close": [], "update-ref": 0}
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: [])
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "worktree", lambda db, i, st: ("/wt", "feature/x"))
    monkeypatch.setattr(gitops, "repo_path", lambda db: "/repo")
    monkeypatch.setattr(gitops, "_head", lambda path, rev="HEAD": "abc")
    monkeypatch.setattr(gitops, "label_rm", lambda *a: None)
    monkeypatch.setattr(gitops, "remove_worktree", lambda *a: None)
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "bd_close", lambda db, tid, why: calls["close"].append(why))

    def ensure(db, path):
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


def test_do_merge_commit_during_gate_in_real_worktree_is_moved(repo, monkeypatch):
    advance_develop(repo, "d.txt", "d\n")
    g(repo, "checkout", "-q", "feature/x")
    g(repo, "merge", "-q", "--no-edit", "develop")
    g(repo, "checkout", "-q", "develop")
    wt = repo.parent / "wt"
    assert g(repo, "worktree", "add", "-q", str(wt), "feature/x").returncode == 0
    before = g(repo, "rev-parse", "develop").stdout
    monkeypatch.setattr(gitops, "repo_path", lambda db: str(repo))
    monkeypatch.setattr(gitops, "movable", lambda db, t, s: True)
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: [])
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "worktree", lambda db, i, st: (str(wt), "feature/x"))
    monkeypatch.setattr(gitops, "ensure_base", lambda db, path: ("ok", []))

    def gate(*a, **k):
        commit(wt, "late.txt", "late\n", "late")
        return True, "", "code"

    monkeypatch.setattr(gitops, "run_gate", gate)
    seen = []
    monkeypatch.setattr(gitops, "merge_into", lambda *a: seen.append(a))
    ok, why, kind = gitops.do_merge("db", "t-1", _s())
    assert (ok, kind) == (False, "moved") and seen == []
    assert g(repo, "rev-parse", "develop").stdout == before


def test_do_merge_second_base_check_conflict(dm, monkeypatch):
    calls, results = dm
    results.append((False, "conflict", "target moved"))
    seen = iter([("ok", []), ("conflict", ["a.txt"])])
    monkeypatch.setattr(gitops, "ensure_base", lambda db, path: next(seen))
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


def branch_calls(calls):
    return [c for c in calls if c[0] == "branch"]


def rev(repo, ref):
    return g(repo, "rev-parse", ref).stdout.strip()


def test_ensure_integration_creates_once(ei):
    repo, calls, humans, _ = ei
    rec = {"epic": "e-1"}
    assert gitops.ensure_integration("db", "db:openspec/changes/x", rec) is True
    assert rec["integration_branch"] == "feature/x"
    assert rev(repo, "feature/x") == rev(repo, "develop")
    assert branch_calls(calls) == [("branch", "feature/x", "refs/heads/develop")]
    assert gitops.ensure_integration("db", "db:openspec/changes/x", rec) is True
    assert len(branch_calls(calls)) == 1 and humans == []


@pytest.mark.parametrize("folder", ["-x", "a..b", "x@{1}", "x.lock", "a b", "x~1", "x:y", "x\\y"])
def test_ensure_integration_rejects_bad_names(ei, folder):
    repo, calls, humans, _ = ei
    rec = {"epic": "e-1"}
    assert gitops.ensure_integration("db", f"db:openspec/changes/{folder}", rec) is False
    assert rec["blocked"].startswith(f"change folder name {folder!r} gives no valid branch name")
    assert rec["blocked"].endswith(". Remove needs-human from e-1 to continue.")
    assert humans == [("e-1", rec["blocked"])]
    assert branch_calls(calls) == [] and "integration_branch" not in rec


def test_ensure_integration_rejects_foreign_branch(ei):
    repo, calls, humans, _ = ei
    g(repo, "branch", "feature/x", "develop")
    commit(repo, "a.txt", "a")
    g(repo, "branch", "-f", "feature/x", "HEAD")
    head = rev(repo, "feature/x")
    rec = {"epic": "e-1"}
    assert gitops.ensure_integration("db", "db:openspec/changes/x", rec) is False
    assert rec["blocked"].startswith("branch feature/x exists and was not created by orch")
    assert humans[0][0] == "e-1" and branch_calls(calls) == []
    assert rev(repo, "feature/x") == head


def test_ensure_integration_adopts_named_branch(ei):
    repo, calls, humans, _ = ei
    g(repo, "branch", "feature/x", "develop")
    rec = {"epic": "e-1", "integration_branch": "feature/x"}
    assert gitops.ensure_integration("db", "db:openspec/changes/x", rec) is True
    assert branch_calls(calls) == [] and humans == []


def test_ensure_integration_adopts_named_branch_after_crash(ei):
    # the record names a branch that does not exist: recreate it without a foreign-branch error
    repo, calls, humans, _ = ei
    rec = {"epic": "e-1", "integration_branch": "feature/x"}
    assert gitops.ensure_integration("db", "db:openspec/changes/x", rec) is True
    assert len(branch_calls(calls)) == 1 and "blocked" not in rec


def test_ensure_integration_branch_failure(ei):
    repo, calls, humans, state = ei
    state["fail_branch"] = True
    rec = {"epic": "e-1"}
    assert gitops.ensure_integration("db", "db:openspec/changes/x", rec) is False
    assert "integration_branch" not in rec and "blocked" not in rec and humans == []


# ------------------------------------------------------------------ base keyword


def make_int(repo: Path, name: str = "int.txt") -> str:
    """Create `feature/int` one commit ahead of develop; return its commit."""
    g(repo, "checkout", "-q", "-b", "feature/int", "develop")
    commit(repo, name, "int\n", "int change")
    g(repo, "checkout", "-q", "feature/x")
    return g(repo, "rev-parse", "feature/int").stdout.strip()


def test_ensure_base_keyword_merges_integration_branch(repo):
    make_int(repo)
    assert gitops.ensure_base("db", str(repo), base="feature/int") == ("merged", [])
    assert is_ancestor(repo, "feature/int")


def test_ensure_base_keyword_ignores_advanced_develop(repo):
    g(repo, "branch", "feature/int", "develop")
    advance_develop(repo, "b.txt", "b\n")
    assert gitops.ensure_base("db", str(repo), base="feature/int") == ("ok", [])
    assert not is_ancestor(repo, "develop")


def test_sync_with_base_keyword_merges_integration_branch(repo):
    make_int(repo)
    advance_develop(repo, "b.txt", "b\n")
    assert gitops.sync_with_base("db", str(repo), base="feature/int") is True
    assert is_ancestor(repo, "feature/int")
    assert not is_ancestor(repo, "develop")


def test_worktree_keyword_starts_at_integration_branch(repo, tmp_path, monkeypatch):
    tip = make_int(repo)
    monkeypatch.setattr(gitops, "C", SimpleNamespace(general={}, wt_root=tmp_path / "wt"))
    monkeypatch.setattr(gitops, "repo_path", lambda db: repo)
    i = {"id": "t-1", "title": "T", "labels": []}
    st: dict = {}
    path, branch = gitops.worktree("db", i, st, base="feature/int")
    assert g(path, "rev-parse", "HEAD").stdout.strip() == tip
    # an existing branch is reused unchanged, whatever the base
    commit(path, "w.txt", "w\n", "w")
    head = g(path, "rev-parse", "HEAD").stdout.strip()
    g(repo, "worktree", "remove", "--force", str(path))
    path2, branch2 = gitops.worktree("db", i, st, base="develop")
    assert branch2 == branch
    assert g(path2, "rev-parse", "HEAD").stdout.strip() == head


def test_worktree_default_base_is_base_of(repo, tmp_path, monkeypatch):
    make_int(repo)
    monkeypatch.setattr(gitops, "C", SimpleNamespace(general={}, wt_root=tmp_path / "wt"))
    monkeypatch.setattr(gitops, "repo_path", lambda db: repo)
    path, _ = gitops.worktree("db", {"id": "t-2", "title": "T"}, {})
    assert g(path, "rev-parse", "HEAD").stdout == g(repo, "rev-parse", "develop").stdout


def test_commit_subject_keyword(repo, monkeypatch):
    make_int(repo)
    g(repo, "checkout", "-q", "-B", "feature/y", "feature/int")
    i = {"id": "t-1", "title": "The title"}
    assert gitops.commit_subject("db", str(repo), i, {}, base="feature/int") == "The title"
    assert gitops.commit_subject("db", str(repo), i, {}) == "Continue work on t-1"


def test_send_back_stores_ticket_base(repo, sb):
    s, _ = sb
    tip = make_int(repo)
    s["specs"] = {
        "db:openspec/changes/int": {
            "integration": True,
            "integration_branch": "feature/int",
            "tickets": {"t-1": {}},
        }
    }
    assert gitops.send_back("db", ISSUE, s, "why") is True
    assert gitops.tstate(s, "db", "t-1")["sent_back"]["base"] == tip


def test_send_back_without_record_stores_base_of(repo, sb):
    s, _ = sb
    make_int(repo)
    assert gitops.send_back("db", ISSUE, s, "why") is True
    develop = g(repo, "rev-parse", "develop").stdout.strip()
    assert gitops.tstate(s, "db", "t-1")["sent_back"]["base"] == develop
