"""MergeService with in-memory fakes of the ports (REQ-620, REQ-623, REQ-585)."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from beads_orch.core.merge import (
    AfterEffects,
    ApprovalPolicy,
    ConflictHandling,
    MergeKind,
    MergeResult,
    MergeSpec,
    MergeStep,
)
from beads_orch.core.units import TicketRecord, UnitKind, UnitRef
from beads_orch.ports.gate_runner import GateOutcome
from beads_orch.ports.vcs import AutoMerge, MergeOutcome, SyncOutcome
from beads_orch.services.merge import MergeService

UNIT = UnitRef(UnitKind.TICKET, "repo", "t-1")
AT = "2026-11-05T12:00:00Z"


class World:
    """One recorder shared by the fakes of Vcs, GateRunner, Tracker, TicketRepository, effects."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.heads = ["a", "a"]
        self.sync_out = SyncOutcome("ok")
        self.merges = [MergeOutcome(True, "", "", "c0ffee" * 6)]
        self.gate = GateOutcome(True, 0.0)
        self.check_result: MergeResult | None = None
        self.close_error: Exception | None = None
        self.version = 9
        self.publish_error: Exception | None = None
        self.published: list = []
        self.logs: list[str] = []
        self.discards: list[str] = []
        self.ancestors: set[tuple[str, str]] = set()
        self.row: dict = {}
        self.post_close_errors: list[Exception] = []
        self.detached_opened = 0
        self.detached_closed = 0
        self.gate_paths: list = []
        self.stored: dict = {}
        self.seen_at_merge: list = []
        self.merge_commits: dict = {}
        self.auto = AutoMerge("tree", ("a.py",))

    # Vcs
    def sync(self, checkout, target):
        self.calls.append("sync")
        return self.sync_out

    @contextmanager
    def detached(self, branch):
        self.calls.append("detached")
        self.detached_opened += 1
        try:
            yield Path("/detached")
        finally:
            self.calls.append("detached_end")
            self.detached_closed += 1

    def head(self, rev="HEAD", *, at=None):
        self.calls.append("head")
        if rev.startswith("refs/heads/main"):
            return "tip0000000000000"
        return self.heads.pop(0) if len(self.heads) > 1 else self.heads[0]

    def resolve(self, rev, *, at=None):
        return "tip"

    def is_ancestor(self, old, new):
        return (old, new) in self.ancestors

    def base_merge_on(self, head, accepted, target):
        tip = self.resolve(f"refs/heads/{target}")
        return bool(
            head
            and tip
            and self.is_ancestor(tip, head)
            and any(self.is_ancestor(a, head) for a in accepted)
        )

    def merge_into(self, source, target, *, allowed, trailers=()):
        self.calls.append("merge_into")
        self.seen_at_merge.append(dict(self.stored))
        return self.merges.pop(0)

    def merge_commit_of(self, tip, target):
        return self.merge_commits.get((tip, target))

    def auto_merge(self, ours, theirs):
        self.calls.append(f"auto_merge {ours} {theirs}")
        return self.auto

    # MergeSteps
    def put(self, step):
        self.stored[step.unit] = step

    def drop(self, unit):
        self.stored.pop(unit, None)

    def drop_misfiled(self):
        return ()

    # GateRunner
    def run(self, request):
        self.calls.append("gate")
        self.gate_paths.append(request.checkout)
        return self.gate

    # Tracker
    def get(self, issue_id, *, check=True):
        if isinstance(issue_id, UnitRef):  # MergeSteps.get
            return self.stored.get(issue_id)
        if self.post_close_errors and "close" in self.calls:
            raise self.post_close_errors.pop(0)
        return {"id": issue_id, **self.row}

    def remove_label(self, issue_id, label, *, check=False):
        self.calls.append("remove_label")

    def close(self, issue_id, reason):
        if self.close_error:
            raise self.close_error
        self.calls.append("close")

    # TicketRepository
    def ticket(self, db, tid):
        return TicketRecord(UNIT)

    def commit(self, record):
        self.calls.append("commit")
        return replace(record, version=self.version)

    # effects
    def effects_sync(self, spec):
        self.calls.append("sync")
        return self.sync_out

    def check(self, spec):
        self.calls.append("check")
        return self.check_result

    def discarded(self, spec, commit, reason):
        self.calls.append("discarded")
        self.discards.append(reason)

    def before_close(self, spec):
        self.calls.append("before_close")

    def after_close(self, spec):
        self.calls.append("after_close")

    def extra_events(self, spec, commit):
        return ()

    def publish(self, *events):
        self.calls.append("publish")
        if self.publish_error:
            raise self.publish_error
        self.published.extend(events)


def spec(**kw) -> MergeSpec:
    base = dict(
        kind=MergeKind.TICKET_INTO_BASE,
        db="repo",
        source="feature/x",
        target="main",
        checkout=Path("/w"),
        gate_scope="full",
        sync="base",
        approval=ApprovalPolicy(None, False),
        conflict=ConflictHandling(),
        after=AfterEffects("done", "scope"),
    )
    base.update(kw)
    return MergeSpec(**base)


def service(w: World) -> MergeService:
    return MergeService(w, w, w, w, w, w.publish, w.logs.append, lambda: AT, steps=w)


def test_req620_order_of_a_passing_merge():
    w = World()
    result = service(w).merge(UNIT, spec())
    assert result == MergeResult(True)
    assert w.calls == [
        "check", "sync", "head", "gate", "head", "merge_into",
        "remove_label", "remove_label", "before_close", "close", "commit", "publish", "after_close",
    ]  # fmt: skip


def test_req620_check_refusal_returns_before_anything_moves():
    w = World()
    w.check_result = MergeResult(False, "no", "refused")
    assert service(w).merge(UNIT, spec()) == MergeResult(False, "no", "refused")
    assert w.calls == ["check"]


def test_req620_target_moved_during_the_gate():
    w = World()
    w.merges = [MergeOutcome(False, "conflict", "x"), MergeOutcome(False, "conflict", "x")]
    result = service(w).merge(UNIT, spec())
    assert (result.ok, result.kind) == (False, "moved")
    assert w.calls.count("gate") == 2 and w.calls.count("discarded") == 2
    assert any("updating the branch and gating again" in m for m in w.logs)
    assert any("again; the merge waits" in m for m in w.logs)


@pytest.mark.parametrize(("approved", "kind"), [(True, "approval-moved"), (False, "moved")])
def test_req620_head_moved_after_the_approval(approved, kind):
    w = World()
    w.heads = ["b"]
    result = service(w).merge(UNIT, spec(approval=ApprovalPolicy(frozenset({"a"}), approved)))
    assert result.kind == kind
    assert "gate" not in w.calls


def test_req620_orch_base_merge_on_an_accepted_tip_is_accepted():
    w = World()
    w.sync_out = SyncOutcome("merged")
    w.heads = ["m", "m"]
    w.ancestors = {("a", "m"), ("tip", "m")}
    result = service(w).merge(UNIT, spec(approval=ApprovalPolicy(frozenset({"a"}), True)))
    assert result.ok


@pytest.mark.parametrize(("failure", "kind"), [("code", "gate"), ("env", "env")])
def test_req620_failing_gate(failure, kind):
    w = World()
    w.gate = GateOutcome(False, 0.0, failure, "boom")
    result = service(w).merge(UNIT, spec())
    assert result == MergeResult(False, "After merging main: boom", kind)
    assert "merge_into" not in w.calls


def test_req620_sync_conflict():
    w = World()
    w.sync_out = SyncOutcome("conflict", ("a.py", "b.py"))
    result = service(w).merge(UNIT, spec())
    assert result == MergeResult(
        False,
        "Merging main into feature/x conflicts in: a.py, b.py. Merge it and resolve the conflicts.",
        "conflict",
    )


def test_req585_failed_close():
    w = World()
    w.close_error = OSError("bd down")
    assert service(w).finish(UNIT, spec(), "abc") is False
    assert "commit" not in w.calls and "publish" not in w.calls
    assert w.logs == ["t-1: could not close the ticket after the merge: bd down"]


def test_req620_raising_publish_is_logged():
    w = World()
    w.publish_error = RuntimeError("hook")
    assert service(w).merge(UNIT, spec()).ok
    assert "t-1: could not publish the merge events: hook" in w.logs


def test_req623_events_carry_the_saved_version():
    w = World()
    service(w).finish(UNIT, spec(), "abcdef1234567890")
    assert [(type(e).__name__, e.version) for e in w.published] == [
        ("UnitMerged", 9),
        ("UnitClosed", 9),
    ]
    w = World()
    after = AfterEffects("done", "scope", change_key="repo:openspec/changes/c", change_merge=True)
    service(w).finish(UNIT, spec(after=after), "abcdef1234567890")
    assert all(e.version == 0 and e.unit.kind is UnitKind.CHANGE for e in w.published)
    assert "commit" not in w.calls


def change_spec(**kw) -> MergeSpec:
    after = AfterEffects("done", "scope", change_key="repo:openspec/changes/c", change_merge=True)
    base = dict(
        kind=MergeKind.CHANGE_MERGE,
        source="feature/c",
        checkout=None,
        sync="integration",
        detached=True,
        after=after,
    )
    base.update(kw)
    return spec(**base)


def change_service(w: World) -> MergeService:
    effects = _Effects(w)
    return MergeService(w, w, w, w, effects, w.publish, w.logs.append, lambda: AT, steps=w)


class _Effects:
    """The world as MergeEffects, with `sync` taken from `effects_sync`."""

    def __init__(self, w: World) -> None:
        self._w = w
        self.sync = w.effects_sync

    def __getattr__(self, name):
        return getattr(self._w, name)


def test_req639_base_sync_conflicts():
    w = World()
    w.sync_out = SyncOutcome("conflict")
    result = change_service(w).merge(UNIT, change_spec())
    assert result == MergeResult(
        False, "Merging main into feature/c did not finish (conflict).", "change"
    )
    assert "gate" not in w.calls and "merge_into" not in w.calls and w.detached_opened == 0


def test_req639_integration_sync_retry():
    w = World()
    w.sync_out = SyncOutcome("retry")
    result = change_service(w).merge(UNIT, change_spec())
    assert result == MergeResult(
        False, "Merging main into feature/c did not finish (retry).", "moved"
    )


def test_req639_base_moved_during_change_gate():
    w = World()
    w.merges = [MergeOutcome(False, "conflict", "x"), MergeOutcome(False, "conflict", "x")]
    result = change_service(w).merge(UNIT, change_spec())
    assert (result.ok, result.kind) == (False, "moved")
    assert w.calls.count("gate") == 2 and w.calls.count("discarded") == 2
    assert (w.detached_opened, w.detached_closed) == (2, 2)
    assert w.gate_paths == [Path("/detached")] * 2


def test_req639_failing_change_gate():
    w = World()
    w.gate = GateOutcome(False, 0.0, "code", "boom")
    result = change_service(w).merge(UNIT, change_spec())
    assert (result.ok, result.kind) == (False, "gate")
    assert result.why.startswith("After merging main: ")
    assert "merge_into" not in w.calls
    assert (w.detached_opened, w.detached_closed) == (1, 1)


def test_req641_epic_closed_by_hand():
    w = World()
    w.row = {"status": "closed"}
    assert change_service(w).finish(UNIT, change_spec(), "abc") is True
    assert "close" not in w.calls and "publish" not in w.calls and "remove_label" not in w.calls
    assert w.calls == ["before_close", "after_close"]
    assert w.logs == []


def test_req639_order_of_a_passing_detached_merge():
    w = World()
    assert change_service(w).merge(UNIT, change_spec()).ok
    assert w.calls == [
        "check", "sync", "detached", "head", "gate", "head", "merge_into", "detached_end",
        "remove_label", "remove_label", "before_close", "close", "publish", "after_close",
    ]  # fmt: skip


STEP = MergeStep(UNIT, MergeKind.TICKET_INTO_BASE, "feature/x", "main", "a", AT)


def test_req655_step_saved_before_the_target_moves():
    w = World()
    service(w).merge(UNIT, spec())
    assert w.seen_at_merge == [{UNIT: STEP}]


def test_req655_step_dropped_after_the_merge():
    w = World()
    assert service(w).merge(UNIT, spec()).ok
    assert w.stored == {}


@pytest.mark.parametrize(
    "merges",
    [
        [MergeOutcome(False, "conflict", "x"), MergeOutcome(False, "conflict", "x")],
        [MergeOutcome(False, "refused", "no")],
    ],
)
def test_req655_failed_merge_into(merges):
    w = World()
    w.merges = merges
    result = service(w).merge(UNIT, spec())
    assert not result.ok
    assert w.seen_at_merge[0] == {UNIT: STEP} and w.stored == {}


@pytest.mark.xfail(strict=True, reason="beads-orch-0p8zk")
def test_req655_raising_merge_into_drops_the_step():
    w = World()

    def boom(*a, **kw):
        raise OSError("git gone")

    w.merge_into = boom  # type: ignore[method-assign]
    with pytest.raises(OSError):
        service(w).merge(UNIT, spec())
    assert w.stored == {}


@pytest.mark.xfail(strict=True, reason="beads-orch-ja6il")
def test_req655_raising_put_does_not_stop_the_merge():
    w = World()

    def boom(step):
        raise OSError("state.json unwritable")

    w.put = boom  # type: ignore[method-assign]
    assert service(w).merge(UNIT, spec()).ok
    assert "merge_into" in w.calls


def test_req655_failed_close_keeps_the_step():
    w = World()
    w.close_error = OSError("bd down")
    assert service(w).merge(UNIT, spec()).ok
    assert w.stored == {UNIT: STEP} and w.published == []


def test_req656_crash_after_the_merge():
    w = World()
    w.stored[UNIT] = STEP
    w.merge_commits[("a", "main")] = "m" * 12
    assert service(w).resume(STEP, spec()) is True
    assert w.calls.count("close") == 1
    assert [type(e).__name__ for e in w.published].count("UnitMerged") == 1
    assert w.published[0].commit == "m" * 12 and w.stored == {}


def test_req656_crash_before_the_merge():
    w = World()
    w.stored[UNIT] = STEP
    assert service(w).resume(STEP, spec()) is False
    assert w.stored == {} and w.published == [] and "close" not in w.calls


def release_spec(**kw) -> MergeSpec:
    base = dict(
        kind=MergeKind.RELEASE_INTO_RELEASE_BRANCH,
        gate_scope="none",
        sync="release",
        after=AfterEffects("", "", what="release "),
    )
    base.update(kw)
    return spec(**base)


def test_req653_no_gate_in_a_release_merge():
    w = World()
    assert change_service(w).merge(UNIT, release_spec()).ok
    assert "gate" not in w.calls and "merge_into" in w.calls


def test_req653_no_close_epilogue():
    w = World()
    assert change_service(w).merge(UNIT, release_spec()).ok
    assert w.calls[-2:] == ["publish", "after_close"]
    assert not {"close", "remove_label", "before_close", "commit"} & set(w.calls)
    assert [(type(e).__name__, e.version) for e in w.published] == [("UnitMerged", 0)]
    assert w.stored == {}


@pytest.mark.parametrize("state", ["conflict", "retry"])
def test_req653_release_sync_not_finished(state):
    w = World()
    w.sync_out = SyncOutcome(state)
    result = change_service(w).merge(UNIT, release_spec())
    assert result == MergeResult(False, "", "sync")
    assert "merge_into" not in w.calls


def test_req654_preview_only_for_a_resolution():
    w = World()
    res = spec(kind=MergeKind.RESOLUTION, target="dev")
    assert service(w).preview(res, "abc") == w.auto
    assert "auto_merge refs/heads/dev abc" in w.calls
    assert service(w).preview(spec(), "abc") is None


def test_req656_failed_post_close_read_keeps_the_step_and_publishes_once_on_retry():
    w = World()
    w.stored[UNIT] = STEP
    w.row = {"metadata": {"fresh": "1"}}
    w.post_close_errors = [OSError("bd down")]
    svc = service(w)
    assert svc.finish(UNIT, spec(), "abc") is False
    assert w.stored[UNIT] == replace(STEP, closed=True) and w.published == []
    assert w.logs[-1] == "t-1: could not read the ticket after closing it: bd down"
    assert svc.finish(UNIT, spec(), "abc") is True
    assert w.calls.count("close") == 1 and w.calls.count("before_close") == 1
    assert w.calls.count("after_close") == 1 and w.stored == {}
    kinds = [type(e).__name__ for e in w.published]
    assert kinds == ["UnitMerged", "UnitClosed"]
    assert all(e.row["metadata"] == {"fresh": "1"} for e in w.published)
