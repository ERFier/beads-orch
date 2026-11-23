"""sync_with_base, ensure_base, unmerged_paths and paths_text on temporary git repos."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import beads_orch
from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.git import ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops, pool
from beads_orch.app.agents import result_path
from beads_orch.platform.config import C
from beads_orch.ports.vcs import MoveOutcome
from beads_orch.store import tickets as tickets_store
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.tickets import tickets as ticket_repo

pytestmark = pytest.mark.component("git")


def g(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def patch_vcs(monkeypatch, **over):
    """Replace methods of the Vcs of `gitops`; each override is called as fn(real, *args, **kw)."""
    real_vcs = gitops.vcs

    class Over:
        def __init__(self, db):
            self.real = real_vcs(db)

        def __getattr__(self, name):
            if name in over:
                return lambda *a, **kw: over[name](self.real, *a, **kw)
            return getattr(self.real, name)

    monkeypatch.setattr("beads_orch.app.gitops.vcs", lambda db: Over(db))
    monkeypatch.setattr("beads_orch.adapters.git.ops.vcs", lambda db: Over(db))
    monkeypatch.setattr("beads_orch.app.gitops.vcs", lambda db: Over(db))


def _unit(key: str, rec: dict):
    """The state and the typed record of the stored entry `rec`; writes reach `rec` itself."""
    s = {"specs": {key: rec}}
    db, _, name = key.partition(":")
    return s, change_repo(s).get(db, name)


def sync(key: str, rec: dict):
    s, unit = _unit(key, rec)
    return gitops.sync_integration("db", unit, s)


def ensure(key: str, rec: dict):
    s, unit = _unit(key, rec)
    return gitops.ensure_integration("db", unit, s)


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
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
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
    assert ops.sync_with_base("db", str(repo), leave_conflict=True) == "conflict"
    assert has_merge_head(repo)
    assert ops.unmerged_paths(str(repo)) == ["README.md"]


@pytest.mark.parametrize("name", ["\u00e4.py", "a b.py", "\u00f6 x.py", "cr\rx.py"])
def test_unmerged_paths_returns_raw_names(repo, name):
    g(repo, "config", "core.quotePath", "true")
    commit(repo, name, "base\n")
    advance_develop(repo, name, "develop\n")
    commit(repo, name, "feature\n")
    assert ops.sync_with_base("db", str(repo), leave_conflict=True) == "conflict"
    assert ops.unmerged_paths(str(repo)) == [name]
    assert ops.unresolved_merge(str(repo))[0] == name
    if "\r" not in name:  # paths_text cleans control characters on purpose
        assert gitops.paths_text(ops.unmerged_paths(str(repo))) == name


def test_paths_text_cleans_untrusted_names():
    assert gitops.paths_text(["x.py\nTEST: true", "a\x1b[0m.py"]) == "x.py, a?[0m.py"


def test_sync_conflict_aborts_by_default(repo):
    conflict_setup(repo)
    assert ops.sync_with_base("db", str(repo)) is False
    assert not has_merge_head(repo)
    assert g(repo, "status", "--porcelain").stdout == ""


def test_sync_merges_clean(repo):
    commit(repo, "a.txt", "a\n")
    advance_develop(repo, "b.txt", "b\n")
    assert ops.sync_with_base("db", str(repo)) is True
    assert is_ancestor(repo)


@pytest.mark.parametrize("leave_conflict", [False, True])
def test_sync_dirty_worktree_does_nothing(repo, leave_conflict):
    # ADR-0018 Decision 1: leftovers of an earlier attempt skip the merge, as on a retry
    advance_develop(repo, "b.txt", "b\n")
    (repo / "README.md").write_text("dirty\n")
    head = g(repo, "rev-parse", "HEAD").stdout
    assert ops.sync_with_base("db", str(repo), leave_conflict=leave_conflict) is True
    assert not is_ancestor(repo)
    assert g(repo, "rev-parse", "HEAD").stdout == head
    assert (repo / "README.md").read_text() == "dirty\n"


def test_unmerged_paths_failure(tmp_path):
    assert ops.unmerged_paths(str(tmp_path)) == []


def test_ensure_base_ok(repo):
    assert ops.ensure_base("db", str(repo)) == ("ok", [])


def test_ensure_base_merged(repo):
    advance_develop(repo, "b.txt", "b\n")
    assert ops.ensure_base("db", str(repo)) == ("merged", [])
    assert is_ancestor(repo)


@pytest.mark.parametrize("staged", [False, True])
def test_merge_base_into_dirty_checkout_merges_nothing(repo, monkeypatch, staged):
    advance_develop(repo, "b.txt", "b\n")
    (repo / "README.md").write_text("dirty\n")
    if staged:
        g(repo, "add", "README.md")
    status = g(repo, "status", "--porcelain").stdout
    head = g(repo, "rev-parse", "HEAD").stdout
    calls: list[tuple] = []
    real = gitops.git

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    assert ops.merge_base_into(repo, "refs/heads/develop") == ("dirty", ["README.md"])
    assert ops.ensure_base("db", str(repo)) == ("conflict", ["README.md"])
    assert ops.sync_with_base("db", str(repo)) is True
    assert not any("merge" in a for a in calls)
    assert g(repo, "status", "--porcelain").stdout == status
    assert g(repo, "rev-parse", "HEAD").stdout == head
    assert (repo / "README.md").read_text() == "dirty\n"


def test_ensure_base_conflict(repo):
    conflict_setup(repo)
    assert ops.ensure_base("db", str(repo)) == ("conflict", ["README.md"])
    assert not has_merge_head(repo)
    assert g(repo, "status", "--porcelain").stdout == ""


def test_ensure_base_failed_merge_without_paths(repo, monkeypatch):
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "nope")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "nope")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "nope")
    calls: list[tuple] = []
    real = gitops.git

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    assert ops.ensure_base("db", str(repo)) == ("conflict", [])
    assert ("merge", "--abort") not in calls


def test_ensure_base_is_ancestor_error_leads_to_merge(repo, monkeypatch):
    real = gitops.git
    seen: list[tuple] = []

    def fake(*args, **kw):
        seen.append(args)
        if args[:2] == ("merge-base", "--is-ancestor"):
            return subprocess.CompletedProcess(args, 128, "", "boom")
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    result = ops.ensure_base("db", str(repo))
    assert result[0] != "ok"
    assert any("merge" in a for a in seen)


def test_ensure_base_uses_branch_not_tag(repo):
    g(repo, "checkout", "-q", "--orphan", "other")
    commit(repo, "o.txt", "o\n", "unrelated")
    g(repo, "tag", "develop")
    g(repo, "checkout", "-q", "feature/x")
    advance_develop(repo, "b.txt", "b\n")
    assert ops.ensure_base("db", str(repo)) == ("merged", [])
    assert is_ancestor(repo, "refs/heads/develop")
    assert not is_ancestor(repo, "refs/tags/develop")


def head(repo: Path) -> str:
    return g(repo, "rev-parse", "HEAD").stdout.strip()


def test_update_checkout_already_current(repo):
    commit(repo, "own.txt", "own\n", "own")
    before = head(repo)
    assert ops.update_checkout(repo, "develop") == ""
    assert head(repo) == before


def test_update_checkout_fast_forwards_without_own_commits(repo):
    advance_develop(repo, "b.txt", "b\n")
    assert ops.update_checkout(repo, "develop") == ""
    assert head(repo) == g(repo, "rev-parse", "develop").stdout.strip()
    assert len(parents(repo)) == 1


def test_update_checkout_merges_with_own_commit(repo):
    commit(repo, "own.txt", "own\n", "own")
    advance_develop(repo, "b.txt", "b\n")
    assert ops.update_checkout(repo, "develop") == ""
    assert is_ancestor(repo, "develop")
    assert len(parents(repo)) == 2


def test_update_checkout_dirty_tracked_file_changes_nothing(repo):
    advance_develop(repo, "b.txt", "b\n")
    (repo / "README.md").write_text("local edit\n")
    before = head(repo)
    reason = ops.update_checkout(repo, "develop")
    assert reason.startswith("dirty: ") and "README.md" in reason
    assert head(repo) == before
    assert (repo / "README.md").read_text() == "local edit\n"


def test_update_checkout_conflict_aborts_and_keeps_head(repo):
    conflict_setup(repo)
    before = head(repo)
    reason = ops.update_checkout(repo, "develop")
    assert reason.startswith("conflict: ") and "README.md" in reason
    assert not has_merge_head(repo)
    assert head(repo) == before


def test_update_checkout_keeps_untracked_file_the_ref_adds(repo):
    advance_develop(repo, "b.txt", "develop\n")
    (repo / "b.txt").write_text("mine\n")
    before = head(repo)
    assert ops.update_checkout(repo, "develop").startswith("merge refused")
    assert (repo / "b.txt").read_text() == "mine\n"
    assert head(repo) == before
    assert not has_merge_head(repo)


def test_update_checkout_missing_ref(repo):
    assert ops.update_checkout(repo, "no-such-ref") == "no-such-ref does not exist"


def start_conflict(repo: Path) -> None:
    conflict_setup(repo)
    assert ops.sync_with_base("db", str(repo), leave_conflict=True) == "conflict"


def parents(repo: Path) -> list[str]:
    return g(repo, "log", "-1", "--format=%P").stdout.split()


def test_unresolved_merge_conflict_in_progress(repo):
    start_conflict(repo)
    assert ops.unresolved_merge(str(repo)) == ["README.md"]


def test_unresolved_merge_staged_with_markers(repo):
    start_conflict(repo)
    g(repo, "add", "README.md")
    assert ops.unresolved_merge(str(repo)) == ["README.md"]


@pytest.mark.parametrize("name", ["plain.py", "a:b.py", "x:y:z.py", "n\nl.py"])
def test_unresolved_merge_marker_name_with_colon(repo, name):
    (repo / name).write_text("a\n<<<<<<< HEAD\nb\n")
    g(repo, "add", "--", name)
    assert ops.unresolved_merge(str(repo)) == [name]


def test_unresolved_merge_prefix_names(repo):
    for name in ("a", "a:1.py"):
        (repo / name).write_text("<<<<<<< HEAD\nb\n")
        g(repo, "add", "--", name)
    assert ops.unresolved_merge(str(repo)) == ["a", "a:1.py"]


def test_unresolved_merge_newline_name_beside_plain_name(repo):
    (repo / "b.py").write_text("ok\n")
    (repo / "zz\nb.py").write_text("<<<<<<< HEAD\nb\n")
    g(repo, "add", "--", "b.py", "zz\nb.py")
    assert ops.unresolved_merge(str(repo)) == ["zz\nb.py"]


def test_unresolved_merge_content_line_with_phrase_is_not_a_marker(repo):
    (repo / "w.py").write_text("evil: leftover conflict marker   \n")
    g(repo, "add", "w.py")
    assert ops.unresolved_merge(str(repo)) == []


def test_unresolved_merge_colon_name_in_conflicted_merge(repo):
    name = "a:b.py"
    commit(repo, name, "base\n", "base")
    g(repo, "checkout", "-q", "-b", "side")
    commit(repo, name, "side\n", "side")
    g(repo, "checkout", "-q", "-")
    commit(repo, name, "main\n", "main")
    assert g(repo, "merge", "--no-edit", "side").returncode != 0
    assert ops.unresolved_merge(str(repo)) == [name]
    g(repo, "add", "--", name)
    assert ops.unresolved_merge(str(repo)) == [name]


def test_commit_all_concludes_merge_resolved_to_ours(repo):
    start_conflict(repo)
    (repo / "README.md").write_text("feature\n")
    g(repo, "add", "README.md")
    assert ops.unresolved_merge(str(repo)) == []
    ops.commit_all(str(repo), "merge", "body")
    assert len(parents(repo)) == 2
    assert not has_merge_head(repo)


def test_commit_all_concludes_merge_with_changes(repo):
    start_conflict(repo)
    (repo / "README.md").write_text("both\n")
    g(repo, "add", "README.md")
    assert ops.unresolved_merge(str(repo)) == []
    ops.commit_all(str(repo), "merge", "body")
    assert len(parents(repo)) == 2


def test_unresolved_merge_whitespace_only(repo):
    (repo / "a.py").write_text("x = 1 \n")
    g(repo, "add", "a.py")
    assert ops.unresolved_merge(str(repo)) == []


def test_unresolved_merge_check_raises(repo, monkeypatch):
    start_conflict(repo)
    real = gitops.git

    def fake(*args, **kw):
        if args[:2] == ("diff", "--check"):
            raise OSError("boom")
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    assert ops.unresolved_merge(str(repo)) == ["README.md"]


def test_commit_all_nothing_staged_no_merge(repo):
    before = g(repo, "rev-parse", "HEAD").stdout
    ops.commit_all(str(repo), "s", "b")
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
    monkeypatch.setattr(gitops, "notify_event", lambda name, msg, **k: calls["notify"].append(msg))
    monkeypatch.setattr(gitops, "set_status", lambda db, t, v: calls["status"].append(v))
    monkeypatch.setattr(gitops, "set_role", lambda db, t, a, b: calls["role"].append((a, b)))
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    _patched = SimpleNamespace(general={})
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.wt_path", lambda db, tid: str(repo))
    monkeypatch.setattr("beads_orch.app.gitops.wt_path", lambda db, tid: str(repo))
    s = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    return s, calls


ISSUE = {"id": "t-1", "labels": ["role:impl-simple"]}


def test_send_back_counts_and_snapshots(repo, sb):
    s, calls = sb
    why = "x" * 400 + "\nsecond"
    assert [gitops.send_back("db", ISSUE, s, why) for _ in range(3)] == [True] * 3
    st = ticket_repo(s).ticket("db", "t-1")
    assert st.sendbacks == 3
    assert len(st.history) == 3
    assert all(h.startswith("Sent back: ") and len(h) - 11 <= 300 for h in st.history)
    tree = g(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
    base = g(repo, "rev-parse", "develop").stdout.strip()
    assert st.sent_back == {"tree": tree, "base": base}
    assert calls["label_add"] == []


def test_send_back_stops_at_limit(sb):
    s, calls = sb
    for _ in range(3):
        assert gitops.send_back("db", ISSUE, s, "a")
    assert gitops.send_back("db", ISSUE, s, "last\nmore") is False
    st = ticket_repo(s).ticket("db", "t-1")
    assert st.sendbacks == 3
    assert st.findings == "last\nmore"
    assert calls["label_rm"] == ["ready-to-merge"]
    assert calls["label_add"] == ["needs-human"]
    assert any("send-back limit reached: last" in m for m in calls["notify"])


def test_send_back_custom_limit(sb, monkeypatch):
    s, _ = sb
    from beads_orch.app import ticketflow

    # the flow engine reads the bound from the configuration, not from the patched gitops.C
    monkeypatch.setattr(ticketflow.C, "general", {"max_sendbacks": 1}, raising=False)
    assert gitops.send_back("db", ISSUE, s, "a") is True
    assert gitops.send_back("db", ISSUE, s, "b") is False


def test_send_back_negative_count_is_limit(sb):
    s, calls = sb
    ticket_repo(s).put(ticket_repo(s).ticket("db", "t-1").evolve(sendbacks=-5))
    assert gitops.send_back("db", ISSUE, s, "") is False
    assert calls["label_add"] == ["needs-human"]


@pytest.mark.parametrize(("bad", "kind"), [("x", "str"), (True, "bool")])
def test_req587_send_back_malformed_count_reads_as_zero(sb, capsys, bad, kind):
    # REQ-587 / design Decision 7: a malformed stored field reads as its default and is logged.
    s, calls = sb
    ticket_repo(s).put(ticket_repo(s).ticket("db", "t-1").evolve(sendbacks=0))  # entry exists
    tickets_store._LOGGED.clear()  # the log line is once per process
    s["tickets"]["db:t-1"]["sendbacks"] = bad  # raw write: the only way to store a bad value
    assert gitops.send_back("db", ISSUE, s, "") is True
    assert ticket_repo(s).get("db", "t-1").sendbacks == 1
    assert "label_add" not in calls or calls["label_add"] == []
    assert f"state: db:t-1 sendbacks malformed ({kind}); read as default" in capsys.readouterr().out


def test_send_back_without_head_drops_snapshot(sb, monkeypatch):
    s, _ = sb
    repo = ticket_repo(s)
    repo.put(repo.ticket("db", "t-1").evolve(sent_back={"tree": "a", "base": "b"}))
    monkeypatch.setattr("beads_orch.adapters.git.ops._head", lambda *a, **k: "")
    monkeypatch.setattr("beads_orch.app.gitops._head", lambda *a, **k: "")
    assert gitops.send_back("db", ISSUE, s, "a", path="/nowhere") is True
    assert repo.ticket("db", "t-1").sent_back is None  # stored as a cleared field


def test_reopen_below_limit(sb):
    s, calls = sb
    gitops.reopen_after_merge_failure("db", ISSUE, s, "conflict\nx")
    assert calls["status"] == ["open"]
    assert calls["role"] == [("impl-simple", "impl-complex")]
    assert any("sent back" in m for m in calls["notify"])


def test_reopen_at_limit(sb):
    s, calls = sb
    ticket_repo(s).put(ticket_repo(s).ticket("db", "t-1").evolve(sendbacks=3))
    gitops.reopen_after_merge_failure("db", ISSUE, s, "conflict")
    assert calls["status"] == [] and calls["role"] == []
    assert not any("sent back" in m for m in calls["notify"])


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
        assert ticket_repo(s).ticket("db", "t-1").sendbacks == 0
    elif outcome == "held":
        assert calls["label_add"] == ["ready-to-merge", "needs-human"]
    else:
        assert calls["status"] == ["open"]


def _counts(s):
    st = ticket_repo(s).ticket("db", "t-1")
    return st.sendbacks, st.conflict_sendbacks


def _at(s, node, **counters):
    repo = ticket_repo(s)
    repo.put(repo.ticket("db", "t-1").evolve(node=node, **counters))


def _merge_conflict(s):
    why = "Merging develop into feature/x conflicts in: README. Merge it and resolve."
    return gitops.route_merge_failure("db", ISSUE, s, why, "conflict")


def _red_gate(s):
    return gitops.route_merge_failure("db", ISSUE, s, "After merging develop: red", "gate")


def test_req681_post_run_conflict_counts_conflict(sb):
    s, _ = sb
    _at(s, "post-run-checks")
    assert gitops.send_back("db", ISSUE, s, "conflicts after your run in: README") is True
    assert _counts(s) == (0, 1)


def test_req681_pre_review_conflict_counts_conflict(sb):
    from beads_orch.app import ticketflow

    s, _ = sb
    _at(s, "review")
    assert ticketflow.fire("db", "t-1", "base-conflict", state=s).after == "implement"
    assert _counts(s) == (0, 1)


def test_req681_merge_base_sync_conflict_counts_conflict(sb):
    s, calls = sb
    _at(s, "merge")
    assert _merge_conflict(s) == "sent back"
    assert _counts(s) == (0, 1)
    assert calls["status"] == ["open"] and calls["role"] == [("impl-simple", "impl-complex")]
    assert any("sent back" in m for m in calls["notify"])


def test_req681_red_merge_gate_counts_sendbacks(sb):
    s, _ = sb
    _at(s, "merge")
    assert _red_gate(s) == "sent back"
    assert _counts(s) == (1, 0)


def test_req682_gate_failure_whose_text_names_conflicts_counts_sendbacks(sb):
    s, _ = sb
    _at(s, "merge")
    why = "conflicts in: a.py. Merge it and resolve the conflicts."
    assert gitops.route_merge_failure("db", ISSUE, s, why, "gate") == "sent back"
    assert _counts(s) == (1, 0)


def test_req682_conflict_kind_with_innocent_text_counts_conflicts(sb):
    s, _ = sb
    _at(s, "merge")
    assert gitops.route_merge_failure("db", ISSUE, s, "the merge did not go through", "conflict")
    assert _counts(s) == (0, 1)


def test_req681_conflicts_and_red_gates_in_turn(sb):
    s, calls = sb
    _at(s, "merge")
    assert [f(s) for f in (_merge_conflict, _red_gate, _merge_conflict, _red_gate)] == [
        "sent back"
    ] * 4
    assert _counts(s) == (2, 2)
    assert calls["label_add"] == []  # never needs-human


def test_req681_conflict_budget_used_up(sb):
    s, calls = sb
    _at(s, "merge", conflict_sendbacks=3)
    assert _merge_conflict(s) == "sent back"  # the route is reported; the unit is held
    assert _counts(s) == (0, 3)
    assert calls["status"] == []
    assert calls["label_rm"] == ["ready-to-merge"]
    assert calls["label_add"] == ["needs-human"]
    assert any("conflict send-back limit reached: Merging develop" in m for m in calls["notify"])
    assert ticket_repo(s).ticket("db", "t-1").node == "needs-human"


def test_req681_red_gate_budget_keeps_its_own_hold_text(sb):
    s, calls = sb
    _at(s, "merge", sendbacks=3, conflict_sendbacks=1)
    _red_gate(s)
    assert any(
        "send-back limit reached: After" in m and "conflict send-back" not in m
        for m in calls["notify"]
    )


def test_req683_conflict_budget_renewed(sb):
    from beads_orch.app import ticketflow

    s, _ = sb
    _at(s, "merge", sendbacks=1, conflict_sendbacks=3)
    _merge_conflict(s)  # held at the conflict limit
    # the human removes needs-human: the loop fires `selected` for a held ticket
    assert ticketflow.fire("db", "t-1", "selected", state=s) is not None
    assert _counts(s) == (1, 0)
    ticket_repo(s).put(ticket_repo(s).ticket("db", "t-1").evolve(node="merge"))
    assert _merge_conflict(s) == "sent back"
    assert _counts(s) == (1, 1)


def _s():
    return {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}


def test_do_merge_commit_during_gate_in_real_worktree_is_moved(repo, monkeypatch):
    advance_develop(repo, "d.txt", "d\n")
    g(repo, "checkout", "-q", "feature/x")
    g(repo, "merge", "-q", "--no-edit", "develop")
    g(repo, "checkout", "-q", "develop")
    wt = repo.parent / "wt"
    assert g(repo, "worktree", "add", "-q", str(wt), "feature/x").returncode == 0
    before = g(repo, "rev-parse", "develop").stdout
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: str(repo))
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: str(repo))
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: str(repo))
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: str(repo))
    monkeypatch.setattr(gitops, "movable", lambda db, t, s: True)
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: [])
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    # repo_path is stubbed as str; REQ-106 (j) is covered in tests/e2e/test_req106_foreign_merge.py
    monkeypatch.setattr(gitops, "foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "worktree", lambda db, i, st, base=None: (str(wt), "feature/x"))
    monkeypatch.setattr(ops, "ensure_base", lambda db, path, base=None: ("ok", []))

    def gate(*a, **k):
        commit(wt, "late.txt", "late\n", "late")
        return True, "", "code"

    monkeypatch.setattr(gates, "run_gate", gate)
    seen = []
    patch_vcs(monkeypatch, merge_into=lambda *a, **kw: seen.append(a))
    ok, why, kind = gitops.do_merge("db", "t-1", _s())
    assert (ok, kind) == (False, "moved") and seen == []
    assert g(repo, "rev-parse", "develop").stdout == before


@pytest.fixture
def integration(repo, tmp_path, monkeypatch):
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    _patched = SimpleNamespace(wt_root=tmp_path / "worktrees")
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    calls = {"human": [], "remove": [], "log": []}
    monkeypatch.setattr(gitops, "needs_human", lambda *a: calls["human"].append(a))
    monkeypatch.setattr(gitops, "label_rm", lambda *a: calls["remove"].append(a))
    monkeypatch.setattr("beads_orch.app.gitops.log", calls["log"].append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", calls["log"].append)
    monkeypatch.setattr("beads_orch.app.gitops.log", calls["log"].append)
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
    path = ops._change_worktree("db", "feature/x")
    assert not path.exists()
    assert not has_merge_head(repo)
    assert not list((repo / ".git").rglob("MERGE_HEAD"))
    assert str(path) not in g(repo, "worktree", "list", "--porcelain").stdout


@pytest.mark.parametrize("conflict", [False, True])
def test_sync_integration_already_contains_base(repo, integration, conflict):
    rec, calls = integration
    if conflict:
        rec["conflict"] = ["a.py"]
    assert sync("db:change", rec) == ("ok", [])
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
        if "merge" in args:
            path = ops._change_worktree("db", "feature/x")
            assert kw["cwd"] == path
            assert g(path, "symbolic-ref", "-q", "HEAD").returncode != 0
            merges.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    assert sync("db:change", rec) == ("merged", [])
    assert merges == [
        (
            *ops._MERGE_C,
            "merge",
            "--no-edit",
            "-m",
            "Merge branch 'develop' into feature/x",
            "refs/heads/develop",
        )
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
            assert kw["cwd"] == ops._change_worktree("db", "feature/x")
            merges.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    for _ in range(2):
        assert sync("db:change", rec) == ("conflict", ["a.py"])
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
    injected = []

    def move(real, name, new, old, **kw):
        # A human publishes another commit after the detached merge was built.
        tree = g(repo, "rev-parse", f"{old}^{{tree}}").stdout.strip()
        head = g(repo, "commit-tree", tree, "-p", old, "-m", "human commit").stdout.strip()
        assert g(repo, "update-ref", f"refs/heads/{name}", head, old).returncode == 0
        injected.append(head)
        return real.move_branch(name, new, old, **kw)

    patch_vcs(monkeypatch, move_branch=move)
    assert sync("db:change", rec) == ("retry", [])
    assert g(repo, "rev-parse", "feature/x").stdout.strip() == injected[0]
    assert calls["human"] == calls["remove"] == []
    assert_integration_cleanup(repo)


@pytest.mark.parametrize("kind", ["checkout", "env"])
def test_sync_integration_publish_failure_retries(repo, integration, monkeypatch, kind):
    rec, calls = integration
    integration_advance(repo)
    old = g(repo, "rev-parse", "feature/x").stdout
    patch_vcs(monkeypatch, move_branch=lambda *a, **kw: MoveOutcome(False, kind, "unavailable"))
    assert sync("db:change", rec) == ("retry", [])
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

    assert sync("db:change", rec) == ("retry", [])
    assert g(repo, "rev-parse", "HEAD").stdout == old
    assert g(repo, "status", "--porcelain").stdout == status
    assert (repo / "a.py").read_text() == "human work\n"
    assert calls["human"] == calls["remove"] == []
    assert_integration_cleanup(repo)


def test_sync_integration_removes_leftover(repo, integration, monkeypatch):
    rec, _ = integration
    integration_advance(repo)
    path = ops._change_worktree("db", "feature/x")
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

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    assert sync("db:change", rec) == ("merged", [])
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

    monkeypatch.setattr("beads_orch.app.gitops.git", fail_remove)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fail_remove)
    monkeypatch.setattr("beads_orch.app.gitops.git", fail_remove)
    assert sync("db:change", rec) == ("merged", [])
    assert "not removed" in calls["log"][0]
    # The next pass can remove this registered leftover and merge a newer base.
    monkeypatch.setattr("beads_orch.app.gitops.git", real)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", real)
    monkeypatch.setattr("beads_orch.app.gitops.git", real)
    g(repo, "checkout", "-q", "develop")
    commit(repo, "later.py", "later\n")
    g(repo, "checkout", "-q", "human")
    assert sync("db:change", rec) == ("merged", [])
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

        monkeypatch.setattr("beads_orch.app.gitops.git", mutate)
        monkeypatch.setattr("beads_orch.adapters.git.ops.git", mutate)
        monkeypatch.setattr("beads_orch.app.gitops.git", mutate)
    old = g(repo, "rev-parse", "feature/x").stdout
    patch_vcs(monkeypatch, move_branch=lambda *a, **kw: pytest.fail("published"))
    with pytest.raises(ValueError, match="not movable"):
        sync(key, rec)
    assert g(repo, "rev-parse", "feature/x").stdout == old
    assert calls["human"] == calls["remove"] == []
    assert_integration_cleanup(repo)


def test_change_worktree_confines_symlinks(tmp_path, integration):
    root = gitops.C.wt_root / "db"
    root.mkdir(parents=True)
    path = root / "_change-feature-x"
    assert ops._change_worktree("db", "feature/x") == path
    path.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        ops._change_worktree("db", "feature/x")


def test_sync_integration_rejects_escaped_worktree(repo, integration, tmp_path, monkeypatch):
    rec, _ = integration
    integration_advance(repo)
    path = ops._change_worktree("db", "feature/x")
    path.parent.mkdir(parents=True)
    path.symlink_to(tmp_path, target_is_directory=True)
    real = gitops.git

    def spy(*args, **kw):
        assert args[0] != "worktree"
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    with pytest.raises(ValueError, match="escapes"):
        sync("db:change", rec)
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

    monkeypatch.setattr("beads_orch.app.gitops.git", rec_git)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", rec_git)
    monkeypatch.setattr("beads_orch.app.gitops.git", rec_git)
    _patched = SimpleNamespace(general={})
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(gitops, "needs_human", lambda db, tid, why: humans.append((tid, why)))
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a, **k: None)
    return repo, calls, humans, state


def branch_calls(calls):
    return [c for c in calls if c[0] == "branch"]


def rev(repo, ref):
    return g(repo, "rev-parse", ref).stdout.strip()


def test_ensure_integration_creates_once(ei):
    repo, calls, humans, _ = ei
    rec = {"epic": "e-1"}
    assert ensure("db:openspec/changes/x", rec) is True
    assert rec["integration_branch"] == "feature/x"
    assert rev(repo, "feature/x") == rev(repo, "develop")
    assert branch_calls(calls) == [("branch", "feature/x", "refs/heads/develop")]
    assert ensure("db:openspec/changes/x", rec) is True
    assert len(branch_calls(calls)) == 1 and humans == []


@pytest.mark.parametrize("folder", ["-x", "a..b", "x@{1}", "x.lock", "a b", "x~1", "x:y", "x\\y"])
def test_ensure_integration_rejects_bad_names(ei, folder):
    repo, calls, humans, _ = ei
    rec = {"epic": "e-1"}
    assert ensure(f"db:openspec/changes/{folder}", rec) is False
    assert rec["blocked"].startswith(f"change folder name {folder!r} gives no valid branch name")
    assert rec["blocked"].endswith(". Remove needs-human from e-1 to continue.")
    assert humans == [("e-1", rec["blocked"])]
    assert branch_calls(calls) == [] and "integration_branch" not in rec


def test_ensure_integration_rejects_foreign_branch(ei):
    repo, calls, humans, _ = ei
    g(repo, "checkout", "-q", "-b", "feature/x", "develop")
    commit(repo, "a.txt", "a")
    g(repo, "checkout", "-q", "develop")
    head = rev(repo, "feature/x")
    rec = {"epic": "e-1"}
    assert ensure("db:openspec/changes/x", rec) is False
    assert rec["blocked"].startswith("branch feature/x exists and was not created by orch")
    assert humans[0][0] == "e-1" and branch_calls(calls) == []
    assert rev(repo, "feature/x") == head


def test_ensure_integration_adopts_own_branch_without_record(ei):
    # the record lost integration_branch; the branch sits at a base commit: adopt, no refusal
    repo, calls, humans, _ = ei
    g(repo, "branch", "feature/x", "develop")
    old_tip = rev(repo, "feature/x")
    commit(repo, "b.txt", "b")  # develop moves on; the branch is now an ancestor of it
    assert rev(repo, "develop") != old_tip
    rec = {"epic": "e-1"}
    assert ensure("db:openspec/changes/x", rec) is True
    assert rec["integration_branch"] == "feature/x" and "blocked" not in rec
    assert rev(repo, "feature/x") == old_tip
    assert branch_calls(calls) == [] and humans == []


def test_ensure_integration_adopts_named_branch(ei):
    repo, calls, humans, _ = ei
    g(repo, "branch", "feature/x", "develop")
    rec = {"epic": "e-1", "integration_branch": "feature/x"}
    assert ensure("db:openspec/changes/x", rec) is True
    assert branch_calls(calls) == [] and humans == []


def test_ensure_integration_adopts_named_branch_after_crash(ei):
    # the record names a branch that does not exist: recreate it without a foreign-branch error
    repo, calls, humans, _ = ei
    rec = {"epic": "e-1", "integration_branch": "feature/x"}
    assert ensure("db:openspec/changes/x", rec) is True
    assert len(branch_calls(calls)) == 1 and "blocked" not in rec


def test_ensure_integration_branch_failure(ei):
    repo, calls, humans, state = ei
    state["fail_branch"] = True
    rec = {"epic": "e-1"}
    assert ensure("db:openspec/changes/x", rec) is False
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
    assert ops.ensure_base("db", str(repo), base="feature/int") == ("merged", [])
    assert is_ancestor(repo, "feature/int")


def test_ensure_base_keyword_ignores_advanced_develop(repo):
    g(repo, "branch", "feature/int", "develop")
    advance_develop(repo, "b.txt", "b\n")
    assert ops.ensure_base("db", str(repo), base="feature/int") == ("ok", [])
    assert not is_ancestor(repo, "develop")


def test_sync_with_base_keyword_merges_integration_branch(repo):
    make_int(repo)
    advance_develop(repo, "b.txt", "b\n")
    assert ops.sync_with_base("db", str(repo), base="feature/int") is True
    assert is_ancestor(repo, "feature/int")
    assert not is_ancestor(repo, "develop")


def _retry_worktree(repo, tmp_path, monkeypatch):
    """A ticket worktree made by GitVcs.worktree, as dispatch makes it."""
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    vcs = adapters_git.GitVcs("db")
    path = tmp_path / "wt" / "t-1"
    assert vcs.worktree(path, "feature/t-1", "develop") == path
    return vcs, path


def test_retry_on_clean_branch_starts_on_new_base(repo, tmp_path, monkeypatch):
    vcs, path = _retry_worktree(repo, tmp_path, monkeypatch)
    commit(path, "w.txt", "w\n", "work")
    advance_develop(repo, "moved.txt", "m\n")
    new_base = g(repo, "rev-parse", "develop").stdout.strip()
    # the retry reuses the path; reuse alone does not bring in the new base
    assert vcs.worktree(path, "feature/t-1", "develop") == path
    assert g(path, "merge-base", "--is-ancestor", new_base, "HEAD").returncode != 0
    # dispatch then merges the current base, as on every work attempt
    assert ops.sync_with_base("db", str(path), base="develop", leave_conflict=True) is True
    assert g(path, "merge-base", "--is-ancestor", new_base, "HEAD").returncode == 0
    assert (path / "moved.txt").exists() and (path / "w.txt").exists()


def test_worktree_keyword_starts_at_integration_branch(repo, tmp_path, monkeypatch):
    tip = make_int(repo)
    _patched = SimpleNamespace(general={}, wt_root=tmp_path / "wt")
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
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
    _patched = SimpleNamespace(general={}, wt_root=tmp_path / "wt")
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    path, _ = gitops.worktree("db", {"id": "t-2", "title": "T"}, {})
    assert g(path, "rev-parse", "HEAD").stdout == g(repo, "rev-parse", "develop").stdout


@pytest.mark.parametrize(
    ("state", "reason", "base", "expected"),
    [
        ({"findings": "- a.py:3: missing assert → add it"}, None, None, "Continue work on t-1"),
        ({}, "Complete tests after defect fix", None, "Complete tests after defect fix"),
        ({"findings": "x"}, None, "feature/int", "The title"),
    ],
)
def test_req211_commit_subject_carries_no_verdict(repo, monkeypatch, state, reason, base, expected):
    make_int(repo)
    g(repo, "checkout", "-q", "-B", "feature/y", "feature/int")
    i = {"id": "t-1", "title": "The title"}
    kwargs = {"base": base} if base is not None else {}
    assert ops.commit_subject("db", str(repo), i, state, reason, **kwargs) == expected


def test_req211_b_no_review_verdict_in_the_sources():
    package = Path(beads_orch.__file__).parent
    assert all(
        "Address review findings" not in path.read_text(encoding="utf-8")
        for pattern in ("**/*.py", "**/*.md")
        for path in package.glob(pattern)
    )


def test_send_back_stores_ticket_base(repo, sb):
    s, _ = sb
    tip = make_int(repo)
    s["specs"] = {
        "db:openspec/changes/int": {
            "integration": True,
            "integration_branch": "feature/int",
            "tickets": {"t-1": []},
        }
    }
    assert gitops.send_back("db", ISSUE, s, "why") is True
    assert ticket_repo(s).ticket("db", "t-1").sent_back["base"] == tip


def test_send_back_without_record_stores_base_of(repo, sb):
    s, _ = sb
    make_int(repo)
    assert gitops.send_back("db", ISSUE, s, "why") is True
    develop = g(repo, "rev-parse", "develop").stdout.strip()
    assert ticket_repo(s).ticket("db", "t-1").sent_back["base"] == develop


# ------------------------------------------------------------------ ticket_worktree

TW_KEY = "db:openspec/changes/x"


# ------------------------------------------------------------------ check_changes / do_merge hold


@pytest.fixture
def cc(repo, monkeypatch):
    """A real repo with feature/x as integration branch; labels and logs recorded."""
    out = {"removed": [], "labels": [], "logs": [], "ensure": True}
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.adapters.git.ops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(gitops, "label_rm", lambda db, tid, lab: out["removed"].append((tid, lab)))
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid, "labels": out["labels"]})
    monkeypatch.setattr("beads_orch.app.gitops.log", out["logs"].append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", out["logs"].append)
    monkeypatch.setattr("beads_orch.app.gitops.log", out["logs"].append)

    def ensure_mock(db, rec, s):
        if not out["ensure"]:
            change_repo(s).put(rec.blocked_by("bad name"))
        return out["ensure"]

    monkeypatch.setattr(gitops, "ensure_integration", ensure_mock)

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
    monkeypatch.setattr(gitops, "ensure_integration", lambda db, rec, s: False)
    s = cc["state"](blocked="why")
    gitops.check_changes(s)
    assert s["specs"][TW_KEY]["integration"] is True and "blocked" not in s["specs"][TW_KEY]


@pytest.fixture
def dmh(cc, monkeypatch):
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid, "labels": []})
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "needs_human", lambda db, tid, why: None)  # a hold, no real bd
    monkeypatch.setattr(
        gitops, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(gitops, "movable", lambda db, target, s: True)

    def boom(*a, **k):
        raise AssertionError("must not get here")

    monkeypatch.setattr(gitops, "worktree", boom)
    patch_vcs(monkeypatch, merge_into=boom)
    return cc


@pytest.mark.parametrize("rec", [{"conflict": ["a"]}, {"blocked": "why"}])
def test_do_merge_of_a_held_member_waits_with_kind_change(dmh, rec):
    s = dmh["state"](tickets={"db-1.1": ["1.1"]}, **rec)
    ok, why, kind = gitops.do_merge("db", "db-1.1", s, "feature/x")
    assert (ok, kind) == (False, "change")
    assert (TW_KEY in why) if "conflict" in rec else why.startswith("db-1.1 is held: ")  # cx32s.5


@pytest.mark.parametrize(("sync", "kind"), [("conflict", "change"), ("retry", "moved")])
def test_do_merge_of_a_member_stops_when_sync_does_not_finish(dmh, monkeypatch, sync, kind):
    monkeypatch.setattr(gitops, "sync_integration", lambda db, k, rec: (sync, []))
    s = dmh["state"](tickets={"db-1.1": ["1.1"]})
    ok, _, got = gitops.do_merge("db", "db-1.1", s, "feature/x")
    assert (ok, got) == (False, kind)


def test_record_flaky_counts_every_call_in_the_state():
    st: dict = {}
    for _ in range(2):
        gates.record_flaky("db", {"id": "x-1"}, "cmd", "tail", ["t::a"], st)
    assert st["flaky_gates"] == 2
    assert len(st["history"]) == 2


def test_record_flaky_restarts_from_zero_for_a_bool_counter():
    st = {"flaky_gates": True}
    gates.record_flaky("db", {"id": "x-1"}, "cmd", "tail", [], st)
    assert st["flaky_gates"] == 1


def test_summary_worktree_leaves_concurrent_ref_changes_alone(repo, tmp_path, monkeypatch):
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    _patched = SimpleNamespace(general={}, wt_root=tmp_path / "wt")
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    tip = g(repo, "rev-parse", "HEAD").stdout.strip()
    g(repo, "branch", "feature/x", tip)
    develop = g(repo, "rev-parse", "develop").stdout.strip()
    unit = SimpleNamespace(id="t-1")
    with gitops.summary_worktree("db", unit, tip) as cwd:
        assert (cwd / "README.md").read_text() == "one\n"
        # the clone has copies of the repository's branches for read-only git
        assert g(cwd, "rev-parse", "--verify", "develop").stdout.strip() == develop
        assert g(cwd, "rev-parse", "--verify", "feature/x").stdout.strip() == tip
        assert g(cwd, "diff", "develop...feature/x").returncode == 0
        # a commit in the clone never reaches the repository
        g(cwd, "branch", "-f", "develop", "HEAD")
        g(cwd, "branch", "evil")
        # someone else moves develop and creates a branch meanwhile
        g(repo, "checkout", "-q", "develop")
        commit(repo, "other.txt", "x\n", "other")
        new = g(repo, "rev-parse", "HEAD").stdout.strip()
        g(repo, "branch", "user-work", new)
    assert not cwd.exists()
    assert g(repo, "rev-parse", "develop").stdout.strip() == new
    assert g(repo, "rev-parse", "user-work").stdout.strip() == new
    assert g(repo, "rev-parse", "--verify", "evil").returncode != 0


@pytest.fixture
def snap_repo(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(C, "snap", tmp_path / "snap", raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    return repo


def test_req269_two_readers_at_once(snap_repo, monkeypatch):
    monkeypatch.setattr(gitops, "_max_slots", lambda: 2)
    with gitops.snapshot_lease(["repo"]) as first, gitops.snapshot_lease(["repo"]) as second:
        assert first == C.snap
        assert second == C.snap / ".slot-1"
        assert (first / "repo").is_dir() and (second / "repo").is_dir()
        (first / "repo" / "stray.txt").write_text("x")
        ops.refresh_snapshot(["repo"], second)
        assert (first / "repo" / "stray.txt").exists()
        assert not (second / "repo" / "stray.txt").exists()
        assert result_path(first) != result_path(second)


def test_req269_serial_paths_unchanged(snap_repo, monkeypatch):
    monkeypatch.setattr(gitops, "_max_slots", lambda: 1)
    with gitops.snapshot_lease(["repo"]) as root:
        assert root == C.snap
        assert result_path(root) == result_path(C.snap)
        assert (root / "repo" / "README.md").is_file()
    with gitops.snapshot_lease(["repo"]) as again:
        assert again == C.snap


def test_req269_third_lease_waits_for_a_free_slot():
    events: list[str] = []
    entered = threading.Event()
    release = threading.Event()

    def hold(name: str) -> None:
        with pool.lease_snapshot_slot(2) as k:
            events.append(f"{name}:{k}")
            entered.set()
            release.wait(10)
            events.append(f"{name}:end")

    with pool.lease_snapshot_slot(2) as a, pool.lease_snapshot_slot(2) as b:
        assert (a, b) == (0, 1)
        t = threading.Thread(target=hold, args=("third",))
        t.start()
        assert not entered.wait(0.2)
        assert events == []
        assert pool.slot0_leased()
    assert entered.wait(10)
    release.set()
    t.join(10)
    assert events == ["third:0", "third:end"]
    assert not pool.slot0_leased()


def test_req269_plan_reads_its_own_slot(snap_repo, monkeypatch):
    from beads_orch.adapters import specs as adapters_specs
    from beads_orch.app import specs

    monkeypatch.setattr(gitops, "_max_slots", lambda: 2)
    ref = adapters_specs.Ref("repo", "openspec/changes/x")

    def put(root: Path, task: str) -> None:
        folder = adapters_specs.snapshot_dir(ref, root)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "proposal.md").write_text("p")
        (folder / "tasks.md").write_text(f"- [ ] {task} work\n")

    with gitops.snapshot_lease(["repo"]) as first, gitops.snapshot_lease(["repo"]) as second:
        put(first, "1.1")  # slot 0, held by another run, has other tasks
        put(second, "2.1")
        view = adapters_specs.folder_view(ref, second)
    assert set(view[1]) == {"2.1"}
    acc = {"x.1": {"description": "Spec tasks: 2.1", "labels": ["role:impl-simple"]}}
    gap = specs.coverage(ref, "repo", {}, {}, acc, view)
    assert gap.bad == [] and gap.missing == []
    s: dict = {}
    monkeypatch.setattr("beads_orch.app.specs.integration_branches", lambda db: False)
    monkeypatch.setattr("beads_orch.app.specs.base_commit", lambda repo: "c0ffee")
    monkeypatch.setattr("beads_orch.adapters.specs.base_commit", lambda repo: "c0ffee")
    specs.record_plan(s, ref, "repo", "p", {}, view)
    assert set(s["specs"][ref.key]["tasks"]) == {"2.1"}
