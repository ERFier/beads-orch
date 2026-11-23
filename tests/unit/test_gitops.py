"""sync_with_base, ensure_base, unmerged_paths and paths_text on temporary git repos."""

from __future__ import annotations

from contextlib import nullcontext

import pytest

from beads_orch.adapters.git import ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.ports.vcs import MergeOutcome, SyncOutcome
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_gitops import TW_KEY, _s


def test_paths_text():
    assert gitops.paths_text([]) == "(no paths reported)"
    assert gitops.paths_text(["a", "b", "c"]) == "a, b, c"
    names = [f"f{i}" for i in range(30)]
    assert gitops.paths_text(names) == ", ".join(names[:20]) + " (+10 more)"


# ---------------------------------------------------------------- send_back


def test_kinds_still_exports_needs_human():
    from beads_orch.app.kinds.common import needs_human

    assert needs_human is gitops.needs_human


@pytest.fixture
def dm(monkeypatch, tmp_path):
    """do_merge with the git and Beads steps replaced by recorders."""
    monkeypatch.setattr(gitops.C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(gitops.C, "state_file", tmp_path / "data" / "state.json", raising=False)
    calls = {"ensure": 0, "gate": 0, "merge_into": [], "close": [], "update-ref": 0}
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: [])
    monkeypatch.setattr(gitops, "foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "worktree", lambda db, i, st, base=None: ("/wt", "feature/x"))
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/repo")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: "/repo")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/repo")
    monkeypatch.setattr("beads_orch.adapters.git.ops._head", lambda path, rev="HEAD": "abc")
    monkeypatch.setattr("beads_orch.app.gitops._head", lambda path, rev="HEAD": "abc")
    monkeypatch.setattr(gitops, "label_rm", lambda *a: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.remove_worktree", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.remove_worktree", lambda *a: None)
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "bd_close", lambda db, tid, why: calls["close"].append(why))

    def ensure(db, path, base=None):
        calls["ensure"] += 1
        return "ok", []

    def gate(*a, **k):
        calls["gate"] += 1
        return True, "", "code"

    monkeypatch.setattr(ops, "ensure_base", ensure)
    monkeypatch.setattr(gates, "run_gate", gate)
    results = []

    class Vcs:
        def merge_into(self, branch, target, **kw):
            calls["merge_into"].append((branch, target))
            return MergeOutcome(*results.pop(0))

        def sync(self, checkout, target):
            state, paths = ops.ensure_base("db", checkout, base=target)
            return SyncOutcome(state, tuple(paths))

        def head(self, rev="HEAD", *, at=None):
            return ops._head(at or "/repo", rev)

    monkeypatch.setattr("beads_orch.app.gitops.vcs", lambda db: Vcs())
    monkeypatch.setattr("beads_orch.adapters.git.ops.vcs", lambda db: Vcs())
    monkeypatch.setattr("beads_orch.app.gitops.vcs", lambda db: Vcs())
    monkeypatch.setattr(gitops.journal, "append_gate_discarded", lambda **e: True)
    return calls, results


MOVED_ONCE = "t-1: merge gate passed, but develop moved to 0123456789ab; updating the branch and gating again"
MOVED_AGAIN = "t-1: merge gate passed, but develop moved to 0123456789ab again; the merge waits"


@pytest.fixture
def discards(monkeypatch):
    """Capture the gate_discarded journal records; the moved target is always 0123456789abcdef."""
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops._head", lambda path, rev="HEAD": "0123456789abcdef"
    )
    monkeypatch.setattr("beads_orch.app.gitops._head", lambda path, rev="HEAD": "0123456789abcdef")
    events = []
    monkeypatch.setattr(gitops.journal, "append_gate_discarded", lambda **e: events.append(e))
    return events


@pytest.fixture
def mc(monkeypatch, tmp_path, discards):
    """app.merge.merge_change with git, the gate and the merge stubbed; merge_into is set per test."""
    monkeypatch.setattr(gitops.C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(gitops.C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: str(tmp_path))
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: str(tmp_path))
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: str(tmp_path))
    monkeypatch.setattr(gitops, "open_descendants", lambda *a: [])
    monkeypatch.setattr(gitops, "foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(gitops, "label_rm", lambda *a: None)
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "bd_close", lambda *a: None)
    monkeypatch.setattr(gitops, "sync_integration", lambda *a: ("merged", ""))
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops._change_worktree", lambda db, name: tmp_path / "worktree"
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops._change_worktree", lambda db, name: tmp_path / "worktree"
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.git",
        lambda *a, **k: type("Result", (), {"returncode": 0, "stderr": ""})(),
    )
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.git",
        lambda *a, **k: type("Result", (), {"returncode": 0, "stderr": ""})(),
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.git",
        lambda *a, **k: type("Result", (), {"returncode": 0, "stderr": ""})(),
    )
    gate = []
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: gate.append(1) or (True, "", "code"))
    results = []

    class Vcs:
        def merge_into(self, *a, **k):
            return MergeOutcome(*(results.pop(0) if results else (True, "", "")))

        def detached(self, branch):
            return nullcontext(tmp_path / "worktree")

        def head(self, rev="HEAD", *, at=None):
            return ops._head(str(at or tmp_path), rev)

    monkeypatch.setattr("beads_orch.app.gitops.vcs", lambda db: Vcs())
    monkeypatch.setattr("beads_orch.adapters.git.ops.vcs", lambda db: Vcs())
    monkeypatch.setattr("beads_orch.app.gitops.vcs", lambda db: Vcs())
    monkeypatch.setattr("beads_orch.store.decisions.promote_change", lambda *a: None)
    monkeypatch.setattr(gitops, "ticket_text", lambda *a: "text")
    return {"gate": gate, "results": results}


def _merge_change(tid="t-1"):
    s = _s()
    s["specs"] = {
        "db:change/demo": {
            "integration_branch": "change/demo",
            "epic": tid,
            "change_merge": "pending",
        }
    }
    return gitops.do_merge("db", tid, s)


def test_do_merge_target_moved_once_merges_after_second_base_check(dm, discards):
    calls, results = dm
    results += [(False, "conflict", "target moved"), (True, "", "")]
    assert gitops.do_merge("db", "t-1", _s()) == (True, "", "")
    assert calls["ensure"] == 2 and calls["gate"] == 2
    assert calls["close"] == ["Merged into develop"]


@pytest.mark.req("REQ-515")
def test_req515_failed_merge_writes_no_release_trigger(dm, discards, monkeypatch):
    calls, results = dm
    monkeypatch.setattr(
        gitops, "issue", lambda db, tid: {"id": tid, "metadata": {"release_after_merge": "true"}}
    )
    results.append((False, "env", "boom"))  # merge_into (ok, kind, why) refuses: nothing moved
    s = _s()
    assert gitops.do_merge("db", "t-1", s) == (False, "boom", "env")
    assert calls["close"] == [] and not s.get("release_triggers")


def test_do_merge_journals_every_discarded_gate(dm, discards, capsys):
    calls, results = dm
    results += [(False, "conflict", "target moved"), (False, "conflict", "target moved again")]
    assert gitops.do_merge("db", "t-1", _s()) == (False, "target moved again", "moved")
    out = capsys.readouterr().out
    assert out.count(MOVED_ONCE) == 1
    assert out.count(MOVED_AGAIN) == 1
    assert len(discards) == 2
    assert discards[0]["commit"] == discards[1]["commit"] == "0123456789abcdef"


def test_do_merge_target_moved_once_journals_one_discard(dm, discards):
    calls, results = dm
    results += [(False, "conflict", "target moved"), (True, "", "")]
    assert gitops.do_merge("db", "t-1", _s()) == (True, "", "")
    assert len(discards) == 1
    assert discards[0]["commit"] == "0123456789abcdef"
    assert discards[0]["target"] == "develop"


def test_merge_change_journals_every_discarded_gate(mc, discards, capsys):
    mc["results"] += [
        (False, "conflict", "target moved"),
        (False, "conflict", "target moved again"),
    ]
    assert _merge_change() == (False, "target moved again", "moved")
    out = capsys.readouterr().out
    assert out.count(MOVED_ONCE) == 1
    assert out.count(MOVED_AGAIN) == 1
    assert len(discards) == 2


def test_merge_change_target_moved_once_journals_one_discard(mc, discards):
    mc["results"] += [(False, "conflict", "target moved")]
    assert _merge_change() == (True, "", "")
    assert len(mc["gate"]) == 2
    assert len(discards) == 1


def test_do_merge_target_moved_twice_returns_moved(dm):
    calls, results = dm
    s = _s()
    results += [(False, "conflict", "target moved"), (False, "conflict", "target moved again")]
    assert gitops.do_merge("db", "t-1", s) == (False, "target moved again", "moved")
    assert calls["ensure"] == 2 and calls["close"] == []
    assert ticket_repo(s).ticket("db", "t-1").sendbacks == 0


@pytest.mark.parametrize("kind", ["checkout", "env"])
def test_do_merge_returns_other_merge_kinds_as_is(dm, kind):
    calls, results = dm
    results.append((False, kind, "why"))
    assert gitops.do_merge("db", "t-1", _s()) == (False, "why", kind)
    assert calls["ensure"] == 1


def test_do_merge_branch_moved_during_gate(dm, monkeypatch):
    calls, _ = dm
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops._head",
        lambda path, rev="HEAD": "abc" if path == "/wt" else "def",
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops._head", lambda path, rev="HEAD": "abc" if path == "/wt" else "def"
    )
    ok, why, kind = gitops.do_merge("db", "t-1", _s())
    assert (ok, kind) == (False, "moved") and calls["merge_into"] == []


def test_do_merge_second_base_check_conflict(dm, monkeypatch):
    calls, results = dm
    results.append((False, "conflict", "target moved"))
    seen = iter([("ok", []), ("conflict", ["a.txt"])])
    monkeypatch.setattr(ops, "ensure_base", lambda db, path, base=None: next(seen))
    ok, why, kind = gitops.do_merge("db", "t-1", _s())
    assert (ok, kind) == (False, "conflict") and "a.txt" in why


def test_do_merge_gate_failure_kinds(dm, monkeypatch):
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, "red", "env"))
    assert gitops.do_merge("db", "t-1", _s())[2] == "env"
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, "red", "code"))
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


# ------------------------------------------------------------------ base keyword


# ------------------------------------------------------------------ ticket_worktree


@pytest.fixture
def tw(tmp_path, monkeypatch):
    """ticket_worktree with a recording `worktree` and a scripted `ensure_integration`."""
    out = {"worktrees": [], "ensured": [], "ensure_result": True, "sync_result": "ok", "synced": []}
    monkeypatch.setattr(
        gitops, "_hold_member", lambda db, i, why: out.setdefault("held", []).append(i["id"])
    )
    monkeypatch.setattr("beads_orch.adapters.git.ops.wt_path", lambda db, tid: tmp_path / db / tid)
    monkeypatch.setattr("beads_orch.app.gitops.wt_path", lambda db, tid: tmp_path / db / tid)
    monkeypatch.setattr(
        gitops,
        "worktree",
        lambda db, i, st, base=None: out["worktrees"].append(base) or (tmp_path, "b"),
    )

    def ensure(db, rec, s):
        out["ensured"].append(rec.key)
        return out["ensure_result"]

    def sync(db, rec, s):
        out["synced"].append(rec.key)
        return out["sync_result"], []

    out["update_why"] = ""
    out["updated"] = []

    def update(path, ref):
        out["updated"].append(ref)
        return out["update_why"]

    monkeypatch.setattr(gitops, "update_checkout", update)
    monkeypatch.setattr(gitops, "ensure_integration", ensure)
    monkeypatch.setattr(gitops, "sync_integration", sync)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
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
    assert tw["synced"] == [TW_KEY] and tw["updated"] == ["refs/heads/feature/x"]


def test_ticket_worktree_update_checkout_reason_defers_and_logs(tw, tmp_path, monkeypatch):
    (tmp_path / "db" / "db-1.1").mkdir(parents=True)
    tw["update_why"] = "dirty: f.py"
    logs: list[str] = []
    monkeypatch.setattr(gitops, "log", logs.append)
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"]()) is None
    assert len(logs) == 1 and "rerun deferred" in logs[0] and "dirty: f.py" in logs[0]
    assert str(tmp_path) in logs[0] and "its work is kept" in logs[0]


def test_ticket_worktree_update_checkout_conflict_returns_worktree_for_the_agent(
    tw, tmp_path, monkeypatch
):
    # a member sent back for an integration-branch conflict: dispatch's sync_with_base
    # (leave_conflict=True) puts the conflict in front of the agent, so no deferral here
    (tmp_path / "db" / "db-1.1").mkdir(parents=True)
    tw["update_why"] = "conflict: tests/unit/test_x.py"
    logs: list[str] = []
    monkeypatch.setattr(gitops, "log", logs.append)
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"]()) == (tmp_path, "b")
    assert logs == []


@pytest.mark.parametrize("exists", [True, False])
def test_ticket_worktree_deferred_while_integration_branch_is_claimed(
    tw, tmp_path, monkeypatch, exists
):
    if exists:
        (tmp_path / "db" / "db-1.1").mkdir(parents=True)
    logs: list[str] = []
    monkeypatch.setattr(gitops, "log", logs.append)
    monkeypatch.setattr(gitops.pool, "claim", lambda *a, **k: nullcontext(False))
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"]()) is None
    assert tw["worktrees"] == [] and tw["synced"] == []
    assert logs == ["db-1.1: feature/x is merging; dispatch deferred until the base is synced"]


def test_ticket_worktree_without_change_uses_base(tw):
    assert gitops.ticket_worktree("db", {"id": "db-9"}, tw["state"]()) is not None
    assert tw["ensured"] == [] and tw["worktrees"] == ["develop"]


def test_ticket_worktree_none_for_blocked_record(tw):
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"](blocked="why")) is None
    assert tw["ensured"] == [] and tw["worktrees"] == []


def test_ticket_worktree_none_for_conflicting_change(tw):
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"](conflict=["x"])) is None
    assert tw["worktrees"] == []


def test_ticket_worktree_none_when_ensure_integration_fails(tw):
    tw["ensure_result"] = False
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"]()) is None
    assert tw["ensured"] == [TW_KEY] and tw["worktrees"] == []


def test_ticket_worktree_none_for_member_of_finished_change(tw):
    """A recorded member of a finished change is held (one question), not based on develop."""
    assert gitops.ticket_worktree("db", {"id": "db-1.1"}, tw["state"](done=True)) is None
    assert tw["worktrees"] == [] and tw["held"] == ["db-1.1"]


# ------------------------------------------------------------------ check_changes / do_merge hold


def test_member_merge_keys_leave_the_base_key_free(monkeypatch):
    """A member merge into its integration branch does not hold the base key (beads-orch-0gvgo)."""
    from beads_orch.app import pool

    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    epic = change_repo({"specs": {"db:specs/x": {"integration_branch": "change/x"}}}).get(
        "db", "specs/x"
    )
    monkeypatch.setattr(gitops, "change_epic", lambda db, tid, s: epic)
    member = gitops.merge_keys("db", "m-1", "change/x", {})
    assert member == {pool.target_key("db", "change/x")}
    p = pool.Pool(max_parallel=lambda: 2)
    with p._condition:
        p._owned.update(member)
    base = {pool.target_key("db", "develop")}
    assert p.refusal("merge", base) is None
