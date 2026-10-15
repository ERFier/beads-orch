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
    monkeypatch.setattr(gitops, "worktree", lambda db, i, st, base=None: (str(wt), "feature/x"))
    monkeypatch.setattr(gitops, "ensure_base", lambda db, path, base=None: ("ok", []))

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


def integration_advance(repo):
    g(repo, "checkout", "-q", "feature/x")
    commit(repo, "a.py", "feature\n")
    advance_develop(repo, "b.py", "base\n")
    g(repo, "checkout", "-q", "human")


def assert_integration_cleanup(repo):
    path = gitops._change_worktree("db", "feature/x")
    assert not path.exists()
    assert not has_merge_head(repo)
    assert not list((repo / ".git").rglob("MERGE_HEAD"))
    assert str(path) not in g(repo, "worktree", "list", "--porcelain").stdout


@pytest.mark.parametrize("conflict", [False, True])
def test_sync_integration_already_contains_base(repo, integration, conflict):
    rec, calls = integration
    if conflict:
        rec["conflict"] = ["a.py"]
    assert gitops.sync_integration("db", "db:change", rec) == ("ok", [])
    assert "conflict" not in rec
    assert calls["remove"] == ([("db", "epic", "needs-human")] if conflict else [])
    assert calls["log"] == (["db:change: base conflict resolved"] if conflict else [])
    assert calls["human"] == []
    assert not gitops.C.wt_root.exists()


def test_sync_integration_merges_in_detached_worktree(repo, integration, monkeypatch):
    rec, calls = integration
    integration_advance(repo)
    old = g(repo, "rev-parse", "feature/x").stdout.strip()
    base = g(repo, "rev-parse", "develop").stdout.strip()
    head = g(repo, "rev-parse", "HEAD").stdout
    (repo / "README.md").write_text("human work\n")
    status = g(repo, "status", "--porcelain").stdout
    real = gitops.git
    merges = []

    def spy(*args, **kw):
        if args[0] == "merge":
            path = gitops._change_worktree("db", "feature/x")
            assert kw["cwd"] == path
            assert g(path, "symbolic-ref", "-q", "HEAD").returncode != 0
            merges.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", spy)
    assert gitops.sync_integration("db", "db:change", rec) == ("merged", [])
    assert merges == [
        ("merge", "--no-edit", "-m", "Merge branch 'develop' into feature/x", "refs/heads/develop")
    ]
    assert g(repo, "log", "-1", "--format=%P", "feature/x").stdout.split() == [old, base]
    assert g(repo, "reflog", "-1", "--format=%gs", "feature/x").stdout.strip() == (
        "orch: merge develop into feature/x"
    )
    assert g(repo, "rev-parse", "HEAD").stdout == head
    assert g(repo, "status", "--porcelain").stdout == status
    assert (repo / "README.md").read_text() == "human work\n"
    assert calls["human"] == calls["remove"] == []
    assert_integration_cleanup(repo)


def test_sync_integration_conflict_deduplicates(repo, integration, monkeypatch):
    rec, calls = integration
    g(repo, "checkout", "-q", "feature/x")
    commit(repo, "a.py", "initial\n")
    g(repo, "branch", "-f", "develop", "HEAD")
    commit(repo, "a.py", "feature\n")
    advance_develop(repo, "a.py", "base\n")
    g(repo, "checkout", "-q", "human")
    old = g(repo, "rev-parse", "feature/x").stdout
    real = gitops.git
    merges = []

    def spy(*args, **kw):
        if args[0] == "merge":
            assert kw["cwd"] == gitops._change_worktree("db", "feature/x")
            merges.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", spy)
    for _ in range(2):
        assert gitops.sync_integration("db", "db:change", rec) == ("conflict", ["a.py"])
        assert rec["conflict"] == ["a.py"]
        assert g(repo, "rev-parse", "feature/x").stdout == old
        assert_integration_cleanup(repo)
    assert merges.count(("merge", "--abort")) == 2
    assert calls["human"] == [
        (
            "db",
            "epic",
            "Merging develop into feature/x conflicts in: a.py. "
            "Merge it into feature/x by hand; orch continues when feature/x contains develop.",
        )
    ]
    assert calls["remove"] == []


def test_sync_integration_concurrent_commit_retries(repo, integration, monkeypatch):
    rec, calls = integration
    integration_advance(repo)
    real_move = gitops._move_branch
    injected = []

    def move(db, name, new, old, **kw):
        # A human publishes another commit after the detached merge was built.
        tree = g(repo, "rev-parse", f"{old}^{{tree}}").stdout.strip()
        head = g(repo, "commit-tree", tree, "-p", old, "-m", "human commit").stdout.strip()
        assert g(repo, "update-ref", f"refs/heads/{name}", head, old).returncode == 0
        injected.append(head)
        return real_move(db, name, new, old, **kw)

    monkeypatch.setattr(gitops, "_move_branch", move)
    assert gitops.sync_integration("db", "db:change", rec) == ("retry", [])
    assert g(repo, "rev-parse", "feature/x").stdout.strip() == injected[0]
    assert calls["human"] == calls["remove"] == []
    assert_integration_cleanup(repo)


@pytest.mark.parametrize("kind", ["checkout", "env"])
def test_sync_integration_publish_failure_retries(repo, integration, monkeypatch, kind):
    rec, calls = integration
    integration_advance(repo)
    old = g(repo, "rev-parse", "feature/x").stdout
    monkeypatch.setattr(gitops, "_move_branch", lambda *a, **kw: (False, kind, "unavailable"))
    assert gitops.sync_integration("db", "db:change", rec) == ("retry", [])
    assert g(repo, "rev-parse", "feature/x").stdout == old
    assert calls["human"] == calls["remove"] == []
    assert bool(calls["log"]) == (kind == "env")
    if kind == "env":
        assert "unavailable" in calls["log"][0]
    assert_integration_cleanup(repo)


def test_sync_integration_dirty_target_checkout_retries(repo, integration):
    rec, calls = integration
    integration_advance(repo)
    g(repo, "checkout", "-q", "feature/x")
    old = g(repo, "rev-parse", "HEAD").stdout
    (repo / "a.py").write_text("human work\n")
    status = g(repo, "status", "--porcelain").stdout

    assert gitops.sync_integration("db", "db:change", rec) == ("retry", [])
    assert g(repo, "rev-parse", "HEAD").stdout == old
    assert g(repo, "status", "--porcelain").stdout == status
    assert (repo / "a.py").read_text() == "human work\n"
    assert calls["human"] == calls["remove"] == []
    assert_integration_cleanup(repo)


def test_sync_integration_removes_leftover(repo, integration, monkeypatch):
    rec, _ = integration
    integration_advance(repo)
    path = gitops._change_worktree("db", "feature/x")
    path.parent.mkdir(parents=True)
    assert g(repo, "worktree", "add", "--detach", str(path), "feature/x").returncode == 0
    (path / "crash.txt").write_text("left over")
    real = gitops.git
    commands = []

    def spy(*args, **kw):
        commands.append(args)
        if args[:2] == ("worktree", "add"):
            assert not path.exists()
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", spy)
    assert gitops.sync_integration("db", "db:change", rec) == ("merged", [])
    assert (
        commands.index(("worktree", "remove", "--force", str(path)))
        < commands.index(("worktree", "prune"))
        < commands.index(("worktree", "add", "--detach", str(path), "refs/heads/feature/x"))
    )
    assert_integration_cleanup(repo)


@pytest.mark.parametrize("error", [OSError("denied"), subprocess.CalledProcessError(1, "git")])
def test_sync_integration_cleanup_failure_logged(repo, integration, monkeypatch, error):
    rec, calls = integration
    integration_advance(repo)
    real = gitops.git

    def fail_remove(*args, **kw):
        if args[:2] == ("worktree", "remove"):
            raise error
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", fail_remove)
    assert gitops.sync_integration("db", "db:change", rec) == ("merged", [])
    assert "not removed" in calls["log"][0]
    # The next pass can remove this registered leftover and merge a newer base.
    monkeypatch.setattr(gitops, "git", real)
    g(repo, "checkout", "-q", "develop")
    commit(repo, "later.py", "later\n")
    g(repo, "checkout", "-q", "human")
    assert gitops.sync_integration("db", "db:change", rec) == ("merged", [])
    assert_integration_cleanup(repo)


@pytest.mark.parametrize("invalid", ["done", "repo", "changed"])
def test_sync_integration_rejects_unowned_record(repo, integration, monkeypatch, invalid):
    rec, calls = integration
    integration_advance(repo)
    if invalid == "done":
        rec["done"] = True
    key = "other:change" if invalid == "repo" else "db:change"
    if invalid == "changed":
        real = gitops.git

        def mutate(*args, **kw):
            result = real(*args, **kw)
            if args == ("rev-parse", "HEAD"):
                rec["integration_branch"] = "foreign"
            return result

        monkeypatch.setattr(gitops, "git", mutate)
    old = g(repo, "rev-parse", "feature/x").stdout
    monkeypatch.setattr(gitops, "_move_branch", lambda *a, **kw: pytest.fail("published"))
    with pytest.raises(ValueError, match="not movable"):
        gitops.sync_integration("db", key, rec)
    assert g(repo, "rev-parse", "feature/x").stdout == old
    assert calls["human"] == calls["remove"] == []
    assert_integration_cleanup(repo)


def test_change_worktree_confines_symlinks(tmp_path, integration):
    root = gitops.C.wt_root / "db"
    root.mkdir(parents=True)
    path = root / "_change-feature-x"
    assert gitops._change_worktree("db", "feature/x") == path
    path.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        gitops._change_worktree("db", "feature/x")


def test_sync_integration_rejects_escaped_worktree(repo, integration, tmp_path, monkeypatch):
    rec, _ = integration
    integration_advance(repo)
    path = gitops._change_worktree("db", "feature/x")
    path.parent.mkdir(parents=True)
    path.symlink_to(tmp_path, target_is_directory=True)
    real = gitops.git

    def spy(*args, **kw):
        assert args[0] != "worktree"
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", spy)
    with pytest.raises(ValueError, match="escapes"):
        gitops.sync_integration("db", "db:change", rec)
    assert path.is_symlink()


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


# ------------------------------------------------------------------ ticket_worktree

TW_KEY = "db:openspec/changes/x"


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


def test_check_changes_clears_conflict_only_when_base_is_an_ancestor(repo, cc):
    advance_develop(repo, "other.txt", "x\n")
    s = cc["state"](conflict=["README.md"])
    gitops.check_changes(s)
    assert s["specs"][TW_KEY]["conflict"] == ["README.md"] and cc["removed"] == []
    g(repo, "merge", "-q", "--no-edit", "develop")
    gitops.check_changes(s)
    assert "conflict" not in s["specs"][TW_KEY]
    assert cc["removed"] == [("db-1", "needs-human")]


def test_check_changes_ignores_conflict_without_branch_and_other_records(cc):
    s = cc["state"](conflict=["a"], integration_branch=None)
    s["specs"]["db:p/y"] = {"integration": True, "done": True, "epic": "db-2", "blocked": "x"}
    s["specs"]["db:p/z"] = {"integration": False, "epic": "db-3", "blocked": "x"}
    s["specs"]["db:p/w"] = {"integration": True}
    s["specs"]["gone:p/v"] = {"integration": True, "epic": "g-1", "conflict": ["a"]}
    gitops.check_changes(s)
    assert s["specs"][TW_KEY]["conflict"] == ["a"] and cc["removed"] == []


def test_check_changes_blocked_waits_while_epic_needs_human(cc):
    cc["labels"] = ["needs-human"]
    s = cc["state"](blocked="why")
    gitops.check_changes(s)
    assert s["specs"][TW_KEY]["blocked"] == "why"


def test_check_changes_blocked_released_with_a_usable_name(cc):
    s = cc["state"](blocked="why")
    gitops.check_changes(s)
    assert "blocked" not in s["specs"][TW_KEY] and s["specs"][TW_KEY]["integration"] is True


def test_check_changes_blocked_with_invalid_name_drops_the_integration_branch(cc):
    cc["ensure"] = False
    s = cc["state"](blocked="why")
    gitops.check_changes(s)
    rec = s["specs"][TW_KEY]
    assert "blocked" not in rec and "integration" not in rec
    assert cc["removed"] == [("db-1", "needs-human")]
    assert cc["logs"] == [f"{TW_KEY}: no integration branch; the change uses develop"]


def test_check_changes_blocked_keeps_record_when_branch_creation_fails(cc, monkeypatch):
    monkeypatch.setattr(gitops, "ensure_integration", lambda db, k, rec: False)
    s = cc["state"](blocked="why")
    gitops.check_changes(s)
    assert s["specs"][TW_KEY]["integration"] is True and "blocked" not in s["specs"][TW_KEY]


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


@pytest.mark.parametrize("rec", [{"conflict": ["a"]}, {"blocked": "why"}])
def test_do_merge_of_a_held_member_waits_with_kind_change(dmh, rec):
    s = dmh["state"](tickets={"db-1.1": ["1.1"]}, **rec)
    ok, why, kind = gitops.do_merge("db", "db-1.1", s, "feature/x")
    assert (ok, kind) == (False, "change") and TW_KEY in why


@pytest.mark.parametrize(("sync", "kind"), [("conflict", "change"), ("retry", "moved")])
def test_do_merge_of_a_member_stops_when_sync_does_not_finish(dmh, monkeypatch, sync, kind):
    monkeypatch.setattr(gitops, "sync_integration", lambda db, k, rec: (sync, []))
    s = dmh["state"](tickets={"db-1.1": ["1.1"]})
    ok, _, got = gitops.do_merge("db", "db-1.1", s, "feature/x")
    assert (ok, got) == (False, kind)
