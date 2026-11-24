"""REQ-10 (amended), REQ-101..REQ-103: merges without a working copy, offline.

Two layers: `do_merge` in-process on real temporary repositories with every Git call recorded
(a hook point sits between the `rev-parse` and the `update-ref`), and the `orch approve` flow
with the fake `bd` for the REQ-10 end-to-end cases.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.app import approval, gitops
from beads_orch.app import gate as gates
from beads_orch.app.loop import merges
from beads_orch.store.tickets import tickets as ticket_repo
from tests.e2e.test_flow import _state_ticket
from tests.fakes.vcs import merge_into as _vcs_merge_into

pytestmark = pytest.mark.component("dispatch")

HEX40 = re.compile(r"[0-9a-f]{40}")
ISSUE = {"id": "t-1", "title": "x", "labels": ["role:impl-simple"]}


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, name, text):
    (repo / name).write_text(text)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)
    return g(repo, "rev-parse", "HEAD")


def snapshot(repo):
    """HEAD symref, staged entries, index bytes and the bytes of every file in the checkout."""
    index = Path(g(repo, "rev-parse", "--git-path", "index"))
    if not index.is_absolute():
        index = repo / index
    return (
        g(repo, "symbolic-ref", "HEAD"),
        g(repo, "ls-files", "-s"),
        index.read_bytes(),
        {p.name: p.read_bytes() for p in repo.iterdir() if p.is_file()},
    )


def refs(repo):
    return g(repo, "for-each-ref", "--format=%(refname) %(objectname)")


class Recorder:
    def __init__(self, real):
        self.real = real
        self.calls = []
        self.hook = lambda args, kw: None

    def __call__(self, *args, **kw):
        self.calls.append((args, Path(kw["cwd"])))
        result = self.hook(args, kw)
        return result if result is not None else self.real(*args, **kw)

    def commands(self, name):
        return [args for args, _ in self.calls if args[0] == name]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A repo on `docs/x` (the human's main checkout), `develop`, and a ticket branch."""
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "Test")
    g(repo, "config", "user.email", "test@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    commit(repo, "tracked", "base\n")
    commit(repo, "staged", "base\n")
    old = g(repo, "rev-parse", "HEAD")
    g(repo, "checkout", "-qb", "feature/x")
    head = commit(repo, "added", "feature\n")
    g(repo, "checkout", "-qb", "docs/x", "develop")

    wt_root = tmp_path / "wt"
    rec = Recorder(gitops.git)
    log = SimpleNamespace(closes=[], labels_added=[], labels_removed=[], notes=[], status=[])
    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", rec)
    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    monkeypatch.setattr(adapters_git, "git", rec)
    monkeypatch.setattr(gitops.C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(gitops.C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setattr(gitops.C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.wt_path", lambda db, tid: wt_root / db / tid)
    monkeypatch.setattr("beads_orch.app.gitops.wt_path", lambda db, tid: wt_root / db / tid)
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: [])
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {**ISSUE, "id": tid})
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "bd_close", lambda db, tid, why: log.closes.append(why))
    monkeypatch.setattr(gitops, "label_add", lambda db, tid, lab: log.labels_added.append(lab))
    monkeypatch.setattr(gitops, "label_rm", lambda db, tid, lab: log.labels_removed.append(lab))
    monkeypatch.setattr(gitops, "notify_event", lambda *a, **k: log.notes.append(a))
    monkeypatch.setattr(gitops, "set_status", lambda db, tid, st: log.status.append(st))
    monkeypatch.setattr(gitops, "set_role", lambda *a: log.status.append(("role", *a)))
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (True, "", "code"))
    state = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    ticket_repo(state).put(ticket_repo(state).ticket("db", "t-1").evolve(branch="feature/x"))
    return SimpleNamespace(
        repo=repo, old=old, head=head, rec=rec, log=log, s=state, wt_root=wt_root, tmp=tmp_path
    )


def dirty_main(repo):
    """A tracked change, a staged change and an untracked file in the main checkout."""
    (repo / "tracked").write_text("dirty\n")
    (repo / "staged").write_text("staged\n")
    g(repo, "add", "staged")
    (repo / "untracked").write_text("untracked\n")
    g(repo, "status", "--porcelain")  # settle opportunistic index refreshes before snapshots


def human_commit(repo, name):
    """Commit to develop without a working copy, as a human elsewhere would."""
    old = g(repo, "rev-parse", "refs/heads/develop")
    tree = g(repo, "rev-parse", old + "^{tree}")
    new_blob = subprocess.run(
        ["git", "hash-object", "-w", "--stdin"],
        cwd=repo,
        input=f"{name}\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    entry = f"100644 blob {new_blob}\t{name}\n"
    listing = g(repo, "ls-tree", tree) + "\n" + entry
    new_tree = subprocess.run(
        ["git", "mktree"],
        cwd=repo,
        input=listing,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    new = g(repo, "commit-tree", new_tree, "-p", old, "-m", f"human {name}")
    g(repo, "update-ref", "refs/heads/develop", new, old)
    return new


def run_merge(env):
    return gitops.do_merge("db", "t-1", env.s)


def run_loop_merge(env, monkeypatch):
    """The loop's own pass with `require_approval = false`: it merges the ready unit itself."""
    ready = {**ISSUE, "labels": ["role:impl-simple", "ready-to-merge"]}
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: [ready])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: [ready])
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: [ready])
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: [ready])
    monkeypatch.setattr("beads_orch.app.loop.merges.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.loop.merges.ticket_base", lambda db, x, s: "develop")
    monkeypatch.setattr("beads_orch.app.loop.order.issue", lambda db, tid: ready)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", lambda db, tid: ready)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", lambda db, tid: ready)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", lambda db, tid: ready)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", lambda db, tid: ready)
    monkeypatch.setattr("beads_orch.app.loop.order.held_change", lambda db, tid, s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.held_change", lambda db, tid, s: None)
    monkeypatch.setattr(approval, "mode", lambda db: False)
    monkeypatch.setattr(approval, "forced", lambda s, db, tid: None)
    merges._merge_pending_ready(env.s)
    return True, "", ""


@pytest.mark.parametrize("entry", ["do_merge", "automatic_loop"])
def test_req10a_other_branch_main_dirty_untouched_and_merged(env, monkeypatch, entry):
    """REQ-10 (a) / REQ-101 (a), (c) / REQ-103 (a): a dirty main on another branch is not touched,
    whether an approval or the loop's automatic mode (`require_approval = false`) merges."""
    dirty_main(env.repo)
    before, refs_before = snapshot(env.repo), refs(env.repo)
    merge = run_merge if entry == "do_merge" else lambda e: run_loop_merge(e, monkeypatch)
    assert merge(env) == (True, "", "")
    assert env.log.closes == ["Merged into develop"]
    assert "needs-human" not in env.log.labels_added
    assert env.log.status == [] and env.log.notes == []
    assert snapshot(env.repo) == before
    assert g(env.repo, "symbolic-ref", "HEAD") == "refs/heads/docs/x"
    new = g(env.repo, "rev-parse", "develop")
    assert g(env.repo, "show", "-s", "--format=%P", new).split() == [env.old, env.head]
    assert g(env.repo, "rev-parse", new + "^{tree}") == g(
        env.repo, "rev-parse", env.head + "^{tree}"
    )
    assert g(env.repo, "show", "-s", "--format=%B", new) == "Merge branch 'feature/x' into develop"
    # Only develop and the merged ticket branch ref changed.
    changed = set(refs(env.repo).splitlines()) ^ set(refs_before.splitlines())
    assert {line.split()[0] for line in changed} == {"refs/heads/develop", "refs/heads/feature/x"}


def test_req101a_update_ref_shape_and_forbidden_commands(env):
    """REQ-101 (a): every update-ref has exactly the develop ref plus two ids, no forbidden call."""
    dirty_main(env.repo)
    assert run_merge(env) == (True, "", "")
    updates = env.rec.commands("update-ref")
    assert len(updates) == 1
    assert len(updates[0]) == 6 and updates[0][3] == "refs/heads/develop"
    assert all(HEX40.fullmatch(oid) for oid in updates[0][4:])
    own = env.wt_root / "db"
    for args, cwd in env.rec.calls:
        assert not {"reset", "push"}.intersection(args)
        assert args[0] not in {"checkout", "switch", "stash", "add", "commit", "clean", "restore"}
        if args[0] == "branch":
            assert "-f" not in args and "--force" not in args
        if {"-f", "--force"}.intersection(args):
            assert args[:3] == ("worktree", "remove", "--force")
            assert Path(args[3]).is_relative_to(own)
        if args[0] == "merge":
            assert cwd.is_relative_to(own)  # only the base merge inside the ticket worktree
    assert env.rec.commands("branch") == [("branch", "-D", "feature/x")]


def test_req101b_non_movable_target_raises_and_changes_no_ref(env, monkeypatch):
    """REQ-101 (b): a target orch may not move raises before any git write."""
    before = refs(env.repo)
    monkeypatch.setattr(gitops, "movable", lambda db, target, s: False)
    with pytest.raises(ValueError):
        run_merge(env)
    assert refs(env.repo) == before
    assert env.rec.calls == [] and env.log.closes == []


def test_req101b_empty_base_is_not_movable(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "")
    before = refs(env.repo)
    with pytest.raises(ValueError):
        run_merge(env)
    assert refs(env.repo) == before and env.rec.calls == []


def test_req101b_movable_accepts_only_base_and_open_integration_branches(env):
    specs = {
        "db:a": {"integration_branch": "feature/a"},
        "db:done": {"integration_branch": "feature/done", "done": True},
        "other:b": {"integration_branch": "feature/b"},
    }
    s = {"specs": specs}
    assert gitops.movable("db", "develop", s)
    assert gitops.movable("db", "feature/a", s)
    for target in ("docs/x", "feature/done", "feature/b", "refs/heads/develop", "", "feature/x"):
        assert not gitops.movable("db", target, s)
    assert not gitops.movable("db", "feature/a", {})


def test_req101d_target_moves_after_base_check_no_commit_tree_then_retried(env, monkeypatch):
    """REQ-101 (d) / REQ-102 (a): a not-ancestor target gives conflict without commit-tree."""
    calls = []

    def gate(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            human_commit(env.repo, "human-1")
        return True, "", "code"

    monkeypatch.setattr(gates, "run_gate", gate)
    assert run_merge(env) == (True, "", "")
    assert len(calls) == 2
    assert len(env.rec.commands("commit-tree")) == 1  # none for the refused first attempt
    assert len(env.rec.commands("update-ref")) == 1


def test_req101e_branch_missing_is_env(env):
    """REQ-101 (e): a missing branch is env through do_merge's merge step."""
    ok, kind, why = _vcs_merge_into("db", "feature/gone", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "env") and "feature/gone" in why
    assert not env.rec.commands("commit-tree") and not env.rec.commands("update-ref")


def test_req102a_concurrent_commit_kept_and_retry_merges(env):
    """REQ-102 (a): a commit between rev-parse and update-ref is kept; the retry merges it."""
    seen = {}
    human = {}

    def inject(args, kw):
        if args[0] == "update-ref" and "human" not in human:
            human["human"] = human_commit(env.repo, "human-1")
            seen["closes"] = list(env.log.closes)
            seen["status"] = list(env.log.status)

    env.rec.hook = inject
    assert run_merge(env) == (True, "", "")
    assert seen == {"closes": [], "status": []}
    new = g(env.repo, "rev-parse", "develop")
    assert g(env.repo, "merge-base", "--is-ancestor", human["human"], new) == ""
    assert g(env.repo, "show", "-s", "--format=%P", new).split()[0] == human["human"]
    assert not (env.repo / "added").exists()  # the main checkout (docs/x) is untouched
    assert g(env.repo, "show", "develop:human-1") == "human-1"
    assert g(env.repo, "show", "develop:added") == "feature"
    assert ticket_repo(env.s).ticket("db", "t-1").sendbacks == 0
    assert env.log.closes == ["Merged into develop"]
    assert len(env.rec.commands("update-ref")) == 2


def test_req102b_hook_every_time_waits_with_moved(env):
    """REQ-102 (b): a target that moves every time is the wait kind `moved`, no hold, no send-back."""
    n = []

    def inject(args, kw):
        if args[0] == "update-ref":
            n.append(human_commit(env.repo, f"human-{len(n)}"))

    env.rec.hook = inject
    ok, why, kind = run_merge(env)
    assert (ok, kind) == (False, "moved") and why.startswith("target moved:")
    assert len(n) == 2
    assert g(env.repo, "rev-parse", "develop") == n[-1]  # the human's last commit stands
    assert env.log.closes == []
    assert gitops.route_merge_failure("db", ISSUE, env.s, why, kind) == "waiting"
    assert env.log.labels_added == ["ready-to-merge"]
    assert "needs-human" not in env.log.labels_added
    assert env.log.notes == [] and env.log.status == []
    assert ticket_repo(env.s).ticket("db", "t-1").sendbacks == 0
    assert ticket_repo(env.s).ticket("db", "t-1").findings is None


def test_req103a_other_branch_checkout_never_a_cwd(env):
    """REQ-103 (a): no git call uses a checkout of another branch except `worktree list`."""
    dirty_main(env.repo)
    before = snapshot(env.repo)
    assert _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True) == (
        True,
        "",
        "",
    )
    assert snapshot(env.repo) == before
    assert all(cwd != env.repo or args[:2] == ("worktree", "list") for args, cwd in env.rec.calls)


def test_req103_target_in_two_worktrees_is_checkout_and_nothing_written(env):
    """REQ-103 edge: develop in two worktrees (`worktree add --force`) is a checkout hold."""
    g(env.repo, "checkout", "-q", "develop")
    second = env.tmp / "second"
    g(env.repo, "worktree", "add", "--force", str(second), "develop")
    before_main, before_second, before_refs = snapshot(env.repo), snapshot(second), refs(env.repo)
    ok, kind, why = _vcs_merge_into("db", "feature/x", "develop", allowed=lambda _b: True)
    assert (ok, kind) == (False, "checkout")
    assert "more than one working copy" in why and str(second) in why
    assert (snapshot(env.repo), snapshot(second), refs(env.repo)) == (
        before_main,
        before_second,
        before_refs,
    )
    assert not env.rec.commands("update-ref") and not env.rec.commands("merge")
    assert not env.rec.commands("status")


def test_req103d_dirty_second_worktree_with_target_is_checkout(env):
    """REQ-103 (d): develop in a second worktree with a tracked change, main elsewhere → checkout."""
    dirty_main(env.repo)
    second = env.tmp / "second"
    g(env.repo, "worktree", "add", str(second), "develop")
    (second / "tracked").write_text("dirty\n")
    g(second, "status", "--porcelain")
    before_main, before_second, before_refs = snapshot(env.repo), snapshot(second), refs(env.repo)
    ok, why, kind = run_merge(env)
    assert (ok, kind) == (False, "checkout")
    assert "uncommitted changes" in why and str(second) in why
    assert (snapshot(env.repo), snapshot(second), refs(env.repo)) == (
        before_main,
        before_second,
        before_refs,
    )
    assert not env.rec.commands("update-ref")
    assert not [a for a in env.rec.commands("merge") if a[:2] == ("merge", "--ff-only")]
    assert env.log.closes == []
    assert gitops.route_merge_failure("db", ISSUE, env.s, why, kind) == "held"


def test_req103_clean_second_worktree_with_target_is_fast_forwarded(env):
    """REQ-103 edge: the one clean checkout of develop (not main) gets the fast-forward."""
    second = env.tmp / "second"
    g(env.repo, "worktree", "add", str(second), "develop")
    before_main = snapshot(env.repo)
    assert run_merge(env) == (True, "", "")
    assert snapshot(env.repo) == before_main
    assert g(second, "rev-parse", "HEAD") == g(env.repo, "rev-parse", "develop")
    assert (second / "added").read_text() == "feature\n"
    assert not env.rec.commands("update-ref")
    assert env.rec.commands("merge")[-1][:2] == ("merge", "--ff-only")


def test_req10b_dirty_target_checkout_holds_without_send_back(env):
    """REQ-10 (b) / REQ-103 (c): tracked changes under the target → checkout, held."""
    g(env.repo, "checkout", "-q", "develop")
    (env.repo / "tracked").write_text("dirty\n")
    g(env.repo, "status", "--porcelain")
    before, refs_before = snapshot(env.repo), refs(env.repo)
    ok, why, kind = run_merge(env)
    assert (ok, kind) == (False, "checkout") and "uncommitted changes" in why
    assert snapshot(env.repo) == before
    assert g(env.repo, "rev-parse", "develop") == env.old
    assert env.log.closes == []
    assert gitops.route_merge_failure("db", ISSUE, env.s, why, kind) == "held"
    assert env.log.labels_added == ["ready-to-merge", "needs-human"]
    assert env.log.status == []  # no reopen, no role change
    st = ticket_repo(env.s).ticket("db", "t-1")
    assert st.sendbacks == 0 and st.findings is None
    assert not env.rec.commands("update-ref") and not env.rec.commands("merge")
    # The ticket branch ref is unchanged as well; only the worktree-side refs may differ.
    assert g(env.repo, "rev-parse", "feature/x") == env.head
    assert refs(env.repo).splitlines().count(f"refs/heads/develop {env.old}") == 1
    assert refs_before == refs(env.repo)


def test_req10b_after_revert_second_attempt_fast_forwards(env):
    g(env.repo, "checkout", "-q", "develop")
    (env.repo / "tracked").write_text("dirty\n")
    assert run_merge(env)[2] == "checkout"
    g(env.repo, "checkout", "--", "tracked")
    assert run_merge(env) == (True, "", "")
    assert g(env.repo, "rev-parse", "HEAD") == g(env.repo, "rev-parse", "develop")
    assert g(env.repo, "status", "--porcelain") == ""
    assert not env.rec.commands("update-ref")


def test_req10_untracked_collision_is_checkout_hold(env):
    """REQ-103 (e) through do_merge: a refused fast-forward is a checkout hold."""
    g(env.repo, "checkout", "-q", "develop")
    (env.repo / "added").write_text("keep me\n")
    before = snapshot(env.repo)
    ok, why, kind = run_merge(env)
    assert (ok, kind) == (False, "checkout") and why.startswith("Fast-forward of")
    assert snapshot(env.repo) == before
    assert g(env.repo, "rev-parse", "develop") == env.old
    assert gitops.route_merge_failure("db", ISSUE, env.s, why, kind) == "held"


def test_req10d_req103f_worktree_list_failure_is_env_hold(env):
    """REQ-10 (d) / REQ-103 (f): a failing `git worktree list` is env, never "no checkout"."""

    def fail(args, kw):
        if args[:2] == ("worktree", "list"):
            return subprocess.CompletedProcess(args, 1, "", "boom")

    env.rec.hook = fail
    before = refs(env.repo)
    ok, why, kind = run_merge(env)
    assert (ok, kind) == (False, "env") and "git worktree list failed" in why
    assert not env.rec.commands("update-ref") and not env.rec.commands("merge")
    assert g(env.repo, "rev-parse", "develop") == env.old
    assert refs(env.repo).splitlines().count(f"refs/heads/develop {env.old}") == 1
    assert before.count("feature/x") == refs(env.repo).count("feature/x")
    assert gitops.route_merge_failure("db", ISSUE, env.s, why, kind) == "held"
    assert env.log.status == []


def test_req10d_merge_gate_that_cannot_start_is_env_hold(env, monkeypatch):
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, "gate setup failed", "env"))
    ok, why, kind = run_merge(env)
    assert (ok, kind) == (False, "env") and "gate setup failed" in why
    assert g(env.repo, "rev-parse", "develop") == env.old
    assert not env.rec.commands("update-ref") and not env.rec.commands("commit-tree")
    assert gitops.route_merge_failure("db", ISSUE, env.s, why, kind) == "held"
    assert env.log.labels_added == ["ready-to-merge", "needs-human"]
    assert ticket_repo(env.s).ticket("db", "t-1").sendbacks == 0


def test_req99a_always_timing_out_merge_gate_is_bound_at_three(env, monkeypatch):
    """REQ-99 (a): a merge gate that times out every time is sent back three times, then held."""
    timeout = "Acceptance gate timed out (sleep 60) after 10 s; last output:\n"
    monkeypatch.setattr(gitops.C, "general", {}, raising=False)  # the default limit
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, timeout, "code"))
    for n in (1, 2, 3):
        ok, why, kind = run_merge(env)
        assert (ok, kind) == (False, "gate") and "timed out" in why
        assert gitops.route_merge_failure("db", ISSUE, env.s, why, kind) == "sent back"
        st = ticket_repo(env.s).ticket("db", "t-1")
        assert st.sendbacks == n
        assert st.history[-1].startswith("Sent back: ") and "timed out" in st.history[-1]
        assert env.log.status.count("open") == n
    assert "needs-human" not in env.log.labels_added
    ok, why, kind = run_merge(env)
    assert gitops.route_merge_failure("db", ISSUE, env.s, why, kind) == "sent back"
    assert env.log.labels_added == ["needs-human"]
    assert env.log.labels_removed[-1] == "ready-to-merge"
    assert env.log.status.count("open") == 3, "a fourth reopen"
    assert ticket_repo(env.s).ticket("db", "t-1").sendbacks == 3
    assert any("send-back limit reached:" in n[1] and "timed out" in n[1] for n in env.log.notes)
    assert g(env.repo, "rev-parse", "develop") == env.old
    assert env.log.closes == [] and not env.rec.commands("update-ref")


@pytest.mark.parametrize("kind", ["env", "checkout"])
def test_req10_hold_kinds_never_touch_role_or_count(env, kind):
    assert gitops.route_merge_failure("db", ISSUE, env.s, "why", kind) == "held"
    assert env.log.status == [] and env.log.labels_removed == []
    assert ticket_repo(env.s).ticket("db", "t-1").sendbacks == 0


# ---------------------------------------------------------------- end to end with the fake bd


def _ticket(ws):
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "0",
    )["id"]
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    return tid


def _toolkit(ws):
    return ws.root / "csaf-toolkit"


def test_req10a_flow_main_on_docs_branch_with_all_kinds_of_changes(workspace):
    """REQ-10 (a): approve while main is on docs/x with tracked, staged and untracked changes."""
    ws = workspace()
    tid = _ticket(ws)
    tk = _toolkit(ws)
    g(tk, "checkout", "-qb", "docs/x")
    (tk / "README").write_text("modified but not committed\n")
    (tk / "staged.txt").write_text("staged\n")
    g(tk, "add", "staged.txt")
    (tk / "untracked.txt").write_text("untracked\n")
    g(tk, "status", "--porcelain")
    before = snapshot(tk)
    out = ws.approve_and_run(tid)
    assert "merged" in out.lower()
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "closed"
    assert "needs-human" not in (i.get("labels") or [])
    assert snapshot(tk) == before
    assert g(tk, "show", "-s", "--format=%P", "develop").count(" ") == 1  # a real merge commit


def test_req10b_flow_dirty_develop_holds_then_fast_forwards(workspace):
    """REQ-10 (b): a tracked change under develop holds; reverting and approving merges."""
    ws = workspace()
    tid = _ticket(ws)
    tk = _toolkit(ws)
    labels_before = ws.issues("csaf-toolkit")[tid]["labels"]
    role_before = sorted(x for x in labels_before if x.startswith("role:"))
    st_before = _state_ticket(ws, "csaf-toolkit", tid) or {}
    develop = g(tk, "rev-parse", "develop")
    (tk / "README").write_text("modified but not committed\n")
    g(tk, "status", "--porcelain")
    before = snapshot(tk)

    out = ws.approve_and_run(tid)
    assert "merged into" not in out
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "ready-to-merge" in labels and "needs-human" in labels
    assert sorted(x for x in labels if x.startswith("role:")) == role_before
    assert ws.issues("csaf-toolkit")[tid]["status"] not in ("open", "closed")
    st = _state_ticket(ws, "csaf-toolkit", tid) or {}
    assert st.get("findings") == st_before.get("findings")
    assert st.get("sendbacks", 0) == st_before.get("sendbacks", 0)
    assert g(tk, "rev-parse", "develop") == develop
    assert snapshot(tk) == before

    g(tk, "checkout", "--", "README")
    out = ws.approve_and_run(tid)
    assert "merged" in out.lower()
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "closed"
    assert "needs-human" not in (i.get("labels") or [])
    assert g(tk, "rev-parse", "HEAD") == g(tk, "rev-parse", "develop") != develop
    assert g(tk, "status", "--porcelain", "--untracked-files=no") == ""


def test_req10d_flow_gate_that_cannot_start_holds(workspace):
    """REQ-10 (d): a merge gate whose setup cannot run is an env hold, as in (b)."""
    ws = workspace()
    tid = _ticket(ws)
    tk = _toolkit(ws)
    path = ws.root / "sys" / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            'require_approval = true\ntest_command = "true"\ngate_setup = "false"',
        ),
        encoding="utf-8",
    )
    develop = g(tk, "rev-parse", "develop")
    st_before = _state_ticket(ws, "csaf-toolkit", tid) or {}
    ws.approve_and_run(tid)
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "ready-to-merge" in labels and "needs-human" in labels
    assert ws.issues("csaf-toolkit")[tid]["status"] not in ("open", "closed")
    assert g(tk, "rev-parse", "develop") == develop
    st = _state_ticket(ws, "csaf-toolkit", tid) or {}
    assert st.get("sendbacks", 0) == st_before.get("sendbacks", 0)


def test_req596_ticket_merge_through_adapter(env, monkeypatch):
    """REQ-596: an approved ticket merge is built by GitVcs.merge_into, a two-parent commit."""
    calls = []
    real = adapters_git.GitVcs.merge_into

    def spy(self, branch, target, **kw):
        calls.append((branch, target))
        return real(self, branch, target, **kw)

    monkeypatch.setattr(adapters_git.GitVcs, "merge_into", spy)
    assert run_merge(env) == (True, "", "")
    assert calls == [("feature/x", "develop")]
    parents = g(env.repo, "rev-list", "--parents", "-n", "1", "develop").split()[1:]
    assert parents == [env.old, env.head]
    assert (
        g(env.repo, "log", "-1", "--format=%s", "develop")
        == "Merge branch 'feature/x' into develop"
    )
