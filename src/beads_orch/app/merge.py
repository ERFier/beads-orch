"""Ticket merge specs, the `MergeEffects` over `gitops`, and the service wiring (REQ-621).

`gitops` functions are called through the module attribute at call time, so the monkeypatches
of the tests keep working (ADR-0133 Decision 3). `gitops.do_merge` and `finish_merged` call it.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from .. import decisions, gitops
from ..adapters.beads import BeadsTracker
from ..adapters.gate import GitGateRunner
from ..core.events import ChangeArchived, Event
from ..core.merge import (
    AfterEffects,
    ApprovalPolicy,
    ConflictHandling,
    MergeKind,
    MergeResult,
    MergeSpec,
    MergeStep,
)
from ..core.units import BugBatchRecord, ChangeRecord, TicketRecord, UnitKind, UnitRef
from ..ports.merge import MergeSteps
from ..ports.tracker import Issue
from ..ports.units import ChangeUnit, TicketRepository
from ..ports.vcs import AutoMerge, SyncOutcome
from ..services.merge import MergeService
from ..state import save_state
from ..store.changes import changes as change_repo
from ..store.merges import steps as merge_steps
from ..store.runs import set_release_commit
from ..store.tickets import tickets
from ..util import utc_z
from . import events as app_events
from . import flowshadow


def _change_name(key: str) -> str:
    return PurePosixPath(key.split(":", 1)[1]).name


def _ticket_spec(
    db: str,
    s: dict,
    target: str,
    branch: str,
    checkout: Path | None,
    found_key: str | None,
    *,
    decided: str | None,
    approved: bool,
    what: str = "",
    mini: bool = False,
    resolution: bool = False,
) -> MergeSpec:
    member = found_key is not None and target != gitops.base_of(db)
    dscope = f"change:{_change_name(found_key)}" if member and found_key else "base"
    kind = MergeKind.TICKET_INTO_CHANGE_BRANCH if member else MergeKind.TICKET_INTO_BASE
    if mini and not member:
        kind = MergeKind.MINI_CHANGE
    if resolution and member:
        kind = MergeKind.RESOLUTION
    return MergeSpec(
        kind=kind,
        db=db,
        source=branch,
        target=target,
        checkout=checkout,
        gate_scope="integration" if member else "full",
        sync="none" if kind is MergeKind.RESOLUTION else "base",
        approval=ApprovalPolicy(frozenset({decided}) if decided is not None else None, approved),
        conflict=ConflictHandling(),
        after=AfterEffects(
            close_reason=f"Merged into {target}",
            decision_scope=dscope,
            change_key=found_key or "",
            what=what,
        ),
    )


def ticket_spec(
    db: str, tid: str, s: dict, target: str | None, *, decided: str | None, approved: bool
) -> MergeSpec:
    """The spec of a ticket merge: into its change branch for a change member, else the base."""
    i = gitops.issue(db, tid)
    if target is None:
        target = gitops.ticket_base(db, i, s)
    path, branch = gitops._worktree_of(s, db, i, target)
    found = gitops.change_of(db, tid, s, held=True)
    return _ticket_spec(
        db, s, target, branch, path, found.key if found else None,
        decided=decided, approved=approved, mini=_is_mini(db, tid, s, target),
        resolution=found is not None and gitops.resolution_of(db, tid, s) is not None,
    )  # fmt: skip


def resolution_preview(db: str, tid: str, s: dict, theirs: str) -> AutoMerge | None:
    """Git's automatic merge of `theirs` into the integration branch of a resolution ticket."""
    target = gitops.ticket_base(db, gitops.issue(db, tid), s)
    spec = ticket_spec(db, tid, s, target, decided=None, approved=False)
    return _service(db, tid, s, gitops.issue(db, tid), target).preview(spec, theirs)


def _is_mini(db: str, tid: str, s: dict, target: str) -> bool:
    """True when `tid` is the replanned ticket of an open mini change and merges into the base."""
    return (
        target == gitops.base_of(db) and gitops.replan_record_of(db, tid, s, held=True) is not None
    )


def change_spec(
    db: str,
    tid: str,
    s: dict,
    rec: ChangeUnit,
    *,
    decided: str | None,
    approved: bool,
    what: str = "",
) -> MergeSpec:
    """The spec of a change merge: the integration branch into the base (REQ-640)."""
    base, name = gitops.base_of(db), gitops._stored_branch(rec)
    return MergeSpec(
        kind=MergeKind.BUG_BATCH if isinstance(rec, BugBatchRecord) else MergeKind.CHANGE_MERGE,
        db=db,
        source=name,
        target=base,
        checkout=None,
        gate_scope="full",
        sync="integration",
        approval=ApprovalPolicy(frozenset({decided}) if decided is not None else None, approved),
        conflict=ConflictHandling(),
        after=AfterEffects(
            close_reason=f"Change merged into {base}",
            decision_scope="base",
            change_key=rec.key,
            change_merge=True,
            what=f"{what}change {name} ",
        ),
        detached=True,
    )


_CHANGE_KINDS = (MergeKind.CHANGE_MERGE, MergeKind.BUG_BATCH)


def _observe_merged(db: str, tid: str, s: dict, spec: MergeSpec) -> None:
    # F2 (beads-orch-r28a): the ticket is merged and closed; a failing read never stops the loop.
    try:
        record = gitops.ticket_repo(s).get(db, tid)
    except Exception:  # noqa: BLE001 - the shadow only watches
        record = None
    integration = spec.kind is MergeKind.TICKET_INTO_CHANGE_BRANCH
    flowshadow.observe(
        db, tid, "merge", "merged", "merged",
        record=record, flags=("integration",) if integration else (),
    )  # fmt: skip


class GitMergeEffects:
    """`MergeEffects` over the legacy `gitops` functions."""

    def __init__(self, s: dict, db: str, tid: str, issue: dict) -> None:
        self.s, self.db, self.tid, self.issue = s, db, tid, issue
        self.preflown = False

    def preflight(self, target: str) -> MergeResult | None:
        """The checks that come before the worktree of a ticket exists (as `do_merge` did)."""
        s, db, tid = self.s, self.db, self.tid
        kids = gitops.open_descendants(tid, gitops.open_issues(db))
        if kids:
            why = f"Open sub-tickets: {', '.join(kids)}. Close them before merging."
            return MergeResult(False, why, "children")
        found = gitops.change_of(db, tid, s, held=True)
        if found is not None:
            held = MergeResult(False, f"Change {found.key} is held; the merge waits.", "change")
            if gitops.resolution_of(db, tid, s) is not None:
                return held if found.blocked else None  # no integration sync for a resolution
            if found.blocked or gitops._conflict_of(found):
                return held
            state = gitops.sync_integration(db, found, s)[0]
            if state in ("conflict", "retry"):
                why = f"Merging {gitops.base_of(db)} into {target} did not finish ({state})."
                return MergeResult(False, why, "change" if state == "conflict" else "moved")
        return None

    def _check_change(self, spec: MergeSpec) -> MergeResult | None:
        """The checks of a change merge, in the order `do_merge` made them (ADR-0038 Decision 9)."""
        s, db, tid = self.s, self.db, self.tid
        held = gitops._record_at(s, spec.after.change_key)
        ct = gitops._ticket_of(held) if held is not None else None
        if ct and (gitops._ticket(db, ct) or {}).get("status") != "closed":
            why = (
                f"Change {spec.after.change_key} is resolving a base conflict in {ct}; "
                "the merge waits."
            )
            return MergeResult(False, why, "change")
        kids = gitops.open_descendants(tid, gitops.open_issues(db))
        if kids:
            why = f"Open sub-tickets: {', '.join(kids)}. Close them before merging."
            return MergeResult(False, why, "children")
        err = gitops._prepare_decision(s, db, tid, self.issue, "base")
        return MergeResult(False, err, "env") if err is not None else None

    def check(self, spec: MergeSpec) -> MergeResult | None:
        s, db, tid = self.s, self.db, self.tid
        if spec.kind in _CHANGE_KINDS:
            return self._check_change(spec)
        if not self.preflown:
            early = self.preflight(spec.target)
            if early is not None:
                return early
        outside = gitops._proposal_outside(db, tid, s, spec.target, spec.source)
        if outside is not None:
            return MergeResult(False, outside, "proposal")
        uncovered = gitops._proposal_coverage(db, tid, s, spec.source)
        if uncovered is not None:
            return MergeResult(False, uncovered, "proposal")
        if gitops.ticket_repo(s).ticket(db, tid).decision:
            dscope = spec.after.decision_scope
            if dscope.startswith("change:") and not gitops.change_value_ok(dscope[7:]):
                return MergeResult(False, "decision record not created: invalid change name", "env")
            err = gitops._prepare_decision(s, db, tid, self.issue, dscope)
            if err is not None:
                return MergeResult(False, err, "env")
        return None

    def sync(self, spec: MergeSpec) -> SyncOutcome:
        if spec.sync != "integration":
            return SyncOutcome("ok")
        rec = gitops._record_at(self.s, spec.after.change_key)  # the record as it is now
        if rec is None:
            return SyncOutcome("ok")
        state, paths = gitops.sync_integration(self.db, rec, self.s)
        return SyncOutcome(state, tuple(paths))

    def discarded(self, spec: MergeSpec, commit: str, reason: str) -> None:
        gitops._journal_discarded(
            ticket=str(self.tid), repo=self.db, target=spec.target, commit=commit, reason=reason
        )

    def before_close(self, spec: MergeSpec) -> None:
        s, db = self.s, self.db
        held: ChangeUnit | None = None
        if spec.kind in _CHANGE_KINDS:
            key = spec.after.change_key
            held = gitops._record_at(s, key)
            if held is not None and getattr(held, "change_merge", None) == "merged":
                held = None  # a retried close: the budget was measured with the merge
            elif held is not None:
                held = gitops._apply(s, held, lambda r: r.merged())
            decisions.promote_change(s, db, _change_name(key))
        self._register_decision(spec)
        if spec.kind in _CHANGE_KINDS and held is not None:
            gitops._test_budget(db, self.tid, held, s)

    def _register_decision(self, spec: MergeSpec) -> None:
        rec = gitops.ticket_repo(self.s).ticket(self.db, self.tid)
        if rec.decision:  # register_merged skips a record that is registered already
            decisions.register_merged(
                self.s, self.db, self.tid, rec, spec.after.decision_scope, spec.target
            )

    def _delete_branch(self, key: str, name: str) -> None:
        r = gitops.git("branch", "-D", name, cwd=gitops.repo_path(self.db), check=False)
        if r.returncode:
            gitops.log(f"{key}: could not delete {name}: {r.stderr[-300:]}")

    def after_close(self, spec: MergeSpec) -> None:
        s, db = self.s, self.db
        _observe_merged(db, self.tid, s, spec)
        if spec.kind in _CHANGE_KINDS:
            key = spec.after.change_key
            held = gitops._record_at(s, key)
            if held is not None:
                gitops._apply(s, held, lambda r: r.finished())
            self._delete_branch(key, spec.source)
            return
        if spec.kind is MergeKind.MINI_CHANGE:
            found = gitops.replan_record_of(db, self.tid, s, held=True)
            if found is not None:
                rec = gitops._apply(s, found, lambda r: r.finished())
                name = rec.integration_branch or gitops.integration_branch(rec.key, rec)
                self._delete_branch(rec.key, name)
        gitops.remove_worktree(db, self.tid, spec.source)

    def extra_events(self, spec: MergeSpec, commit: str) -> tuple[Event, ...]:
        key = spec.after.change_key
        archive = getattr(gitops._record_at(self.s, key), "archive", None) if key else None
        if key and archive is not None and archive.ticket == self.tid:
            unit = UnitRef(UnitKind.CHANGE, self.db, _change_name(key))
            return (ChangeArchived(unit, 0, utc_z(), target=spec.target, commit=commit),)
        return ()


class _GitopsTracker(BeadsTracker):
    """The tracker whose merge-epilogue calls go through `gitops` at call time (ADR-0133).

    The row of the merged ticket is the one the caller already read: the epilogue adds no read.
    """

    def __init__(self, db: str, row: dict | None = None) -> None:
        super().__init__(db)
        self._row = row

    def get(self, issue_id: str, *, check: bool = True) -> Issue | None:
        if self._row is not None and self._row.get("id") == issue_id:
            return self._row
        return gitops.issue(self.db, issue_id) or None

    def remove_label(self, issue_id: str, label: str, *, check: bool = False) -> None:
        gitops.label_rm(self.db, issue_id, label)

    def close(self, issue_id: str, reason: str) -> None:
        gitops.bd_close(self.db, issue_id, reason)


class _SafeTickets:
    """The ticket repository of a merge: a failed save never stops the loop.

    The branch has moved and the ticket is closed when `commit` runs, so a failing state write
    is logged and the record that `put` stored in memory is used (REQ-585, AGENTS.md).
    """

    def __init__(self, repo: TicketRepository) -> None:
        self._repo = repo

    def ticket(self, db: str, tid: str) -> TicketRecord:
        return self._repo.ticket(db, tid)

    def commit(self, record: TicketRecord) -> TicketRecord:
        try:
            return self._repo.commit(record)
        except Exception as e:  # noqa: BLE001 - merge and close are done; never stop the loop
            gitops.log(f"{record.ref.key}: could not save the ticket record after the merge: {e}")
            return record


class _SafeSteps:
    """The merge steps of a merge: a failed save is logged and never stops the merge.

    The step then only lacks its recovery (REQ-655, like `_SafeTickets`).
    """

    def __init__(self, inner: MergeSteps, s: dict) -> None:
        self._inner = inner
        self._s = s

    def get(self, unit: UnitRef) -> MergeStep | None:
        return self._inner.get(unit)

    def put(self, step: MergeStep) -> None:
        try:
            self._inner.put(step)
            save_state(self._s)
        except Exception as e:  # noqa: BLE001 - the merge goes on without its recovery step
            gitops.log(f"{step.unit}: could not save the merge step: {e}")

    def drop(self, unit: UnitRef) -> None:
        try:
            self._inner.drop(unit)
            save_state(self._s)
        except Exception as e:  # noqa: BLE001 - the merge goes on without its recovery step
            gitops.log(f"{unit}: could not save the merge step: {e}")

    def all(self) -> tuple[MergeStep, ...]:
        return self._inner.all()


def _service(
    db: str, tid: str, s: dict, issue: dict, target: str, effects: GitMergeEffects | None = None
) -> MergeService:
    repo = tickets(s)
    return MergeService(
        gitops.vcs(db),
        GitGateRunner(s, db, tid, issue, target),
        _GitopsTracker(db, issue),
        _SafeTickets(repo),  # type: ignore[arg-type]
        effects or GitMergeEffects(s, db, tid, issue),
        app_events.publish,
        lambda *a: gitops.log(*a),
        utc_z,
        steps=_SafeSteps(merge_steps(s), s),
        allowed=lambda b: gitops.movable(db, b, s),
        trailers=lambda t: gitops.review_trailers(repo.ticket(db, t)),
    )


def merge_ticket(
    db: str, tid: str, s: dict, target: str | None, *, decided: str | None, approved: bool
) -> tuple[bool, str, str]:
    """Merge a ticket (not a change epic) through the merge service: (ok, why, kind)."""
    if approved and decided is None:
        raise ValueError("an approved merge needs the approved tip (decided).")
    i = gitops.issue(db, tid)
    if target is None:
        target = gitops.ticket_base(db, i, s)
    if not gitops.movable(db, target, s):
        raise ValueError(f"{target} is not a branch orch may move in {db}.")
    effects = GitMergeEffects(s, db, tid, i)
    early = effects.preflight(target)  # before the ticket's worktree is created
    if early is not None:
        return early.as_tuple()
    effects.preflown = True  # `check` does not repeat them
    spec = ticket_spec(db, tid, s, target, decided=decided, approved=approved)
    unit = UnitRef(UnitKind.TICKET, db, tid)
    return _service(db, tid, s, i, target, effects).merge(unit, spec).as_tuple()


def finish_ticket(db: str, tid: str, s: dict, target: str) -> bool:
    """Crash recovery: the epilogue of a ticket whose branch is merged already."""
    i = gitops.issue(db, tid)
    branch = gitops.ticket_repo(s).ticket(db, tid).branch or gitops.branch_name(i)
    found = gitops.change_of(db, tid, s, held=True)
    spec = _ticket_spec(
        db, s, target, branch, None, found.key if found else None,
        decided=None, approved=False, what="recovered: ", mini=_is_mini(db, tid, s, target),
    )  # fmt: skip
    commit = gitops.vcs(db).head(f"refs/heads/{target}")
    return _service(db, tid, s, i, target).finish(UnitRef(UnitKind.TICKET, db, tid), spec, commit)


def finish_change(
    db: str, tid: str, s: dict, epic_issue: dict, k: str, rec: ChangeUnit, name: str, base: str,
    *, what: str = "",
) -> bool:  # fmt: skip
    """The epilogue of a change merge (records, close, events, branch) via the service."""
    spec = replace(
        change_spec(db, tid, s, rec, decided=None, approved=False, what=what),
        source=name,
        target=base,
    )
    commit = gitops.vcs(db).head(f"refs/heads/{base}")
    effects = GitMergeEffects(s, db, tid, epic_issue)
    return _service(db, tid, s, epic_issue, base, effects).finish(
        UnitRef(UnitKind.TICKET, db, tid), spec, commit
    )


def merge_change(
    db: str, tid: str, s: dict, rec: ChangeUnit, *, decided: str | None, approved: bool
) -> tuple[bool, str, str]:
    """Merge a change epic through the merge service: (ok, why, kind); `do_merge` calls it."""
    if approved and decided is None:
        raise ValueError("an approved merge needs the approved tip (decided).")
    i = gitops.issue(db, tid)
    base = gitops.base_of(db)
    if not gitops.movable(db, base, s):
        raise ValueError(f"{base} is not a branch orch may move in {db}.")
    spec = change_spec(db, tid, s, rec, decided=decided, approved=approved)
    unit = UnitRef(UnitKind.TICKET, db, tid)
    return _service(db, tid, s, i, base).merge(unit, spec).as_tuple()


def change_ready(s: dict, db: str, k: str) -> ChangeUnit:
    """All tickets of the change `k` (`<db>:<key>`) are merged: start or finish its change merge."""
    rec = change_repo(s).get(db, k.partition(":")[2])
    if not isinstance(rec, (ChangeRecord, BugBatchRecord)):
        raise KeyError(k)
    state = rec.change_merge
    if state == "pending":
        return rec  # waits for approval or a human
    epic = rec.epic
    if epic is None:
        raise KeyError("epic")
    if state == "merged":
        base = gitops.base_of(db)
        spec = change_spec(db, epic, s, rec, decided=None, approved=False)
        commit = gitops.vcs(db).head(f"refs/heads/{base}")
        _service(db, epic, s, gitops.issue(db, epic), base).finish(
            UnitRef(UnitKind.TICKET, db, epic), spec, commit
        )
    else:
        change_repo(s).put(rec.merge_pending())  # written first: merge_or_hold reads it
        store = tickets(s)
        store.put(store.ticket(db, epic).evolve(branch=rec.integration_branch))
        gitops.log(f"{k}: all tickets merged into {rec.integration_branch} → change merge")
        gitops.merge_or_hold(db, gitops.issue(db, epic), s)
    after = change_repo(s).get(db, rec.ref.key)
    if after is None:
        raise KeyError(k)
    return after


# ---------------------------------------------------------------- the release merges (REQ-653)

_RELEASE_KINDS = (MergeKind.RELEASE_INTO_RELEASE_BRANCH, MergeKind.RELEASE_MERGE_BACK)


def release_spec(ctx: Any, rel: dict, kind: MergeKind, source: str, target: str) -> MergeSpec:
    """The spec of a release merge: no gate, no close; the merge-back may sync the release branch.

    A merge-back from the release branch (not the fast path: `source` is not the release
    target) first merges a moved base into it, so its sync rule is `release`.
    """
    if kind not in _RELEASE_KINDS:
        raise ValueError(f"not a release merge kind: {kind}")
    rb = ctx.cfg.get("release_branch")
    back = kind is MergeKind.RELEASE_MERGE_BACK
    sync = "release" if back and source != rb and _needs_sync(ctx.db, rel, target) else "none"
    return MergeSpec(
        kind=kind,
        db=ctx.db,
        source=source,
        target=target,
        checkout=None,
        gate_scope="none",
        sync=sync,
        approval=ApprovalPolicy(None, False),
        conflict=ConflictHandling(retries=0, moved_kind="conflict"),
        after=AfterEffects(close_reason="", decision_scope="base", what="release "),
        detached=True,  # the pinned head is the tip of the source, as the merge reads it
    )


def _needs_sync(db: str, rel: dict, base: str) -> bool:
    from .. import pipeline

    back = rel.get("back")
    return back is None or not pipeline._is_ancestor(db, f"refs/heads/{base}", back)


class ReleaseMergeEffects:
    """`MergeEffects` of the release merges: today's checks and sync of `pipeline`, no close."""

    def __init__(self, ctx: Any, rel: dict, paths: tuple[str, str] | None = None) -> None:
        self.ctx, self.rel, self._paths = ctx, rel, paths
        self.failure = ""  # the text of the sync that did not finish
        self.merged: str | None = None  # the merge commit the service published

    def _towncrier(self) -> tuple[str, str]:
        from .. import pipeline

        if self._paths is None:
            self._paths = pipeline._towncrier_paths(self.ctx.db, self.ctx.record.commit)
        return self._paths

    def check(self, spec: MergeSpec) -> MergeResult | None:
        from .. import pipeline

        out: Any = None
        try:
            if spec.kind is MergeKind.RELEASE_INTO_RELEASE_BRANCH:
                out = self._check_main(spec, *self._towncrier())
            else:
                out = self._check_back(spec)
        except ValueError as ex:
            out = pipeline._fail(pipeline.one_line(pipeline.clean(str(ex)), 200))
        return MergeResult(False, out.message, "check") if out is not None else None

    def _check_main(self, spec: MergeSpec, directory: str, filename: str) -> Any:
        from .. import pipeline

        ctx, rel, db = self.ctx, self.rel, self.ctx.db
        run_commit, branch, commit = ctx.record.commit, rel["branch"], rel["commit"]
        tip = pipeline._rev(db, f"refs/heads/{branch}")
        if tip != commit:
            return pipeline._moved(f"refs/heads/{branch}", commit, tip)
        r = pipeline.git(
            "rev-list", "--parents", "-n", "1", commit, cwd=pipeline.ref_dir(db), check=False
        )
        parents = (r.stdout or "").split()[1:]
        if parents != [run_commit]:
            return pipeline._moved(
                f"parent of {commit}", str(run_commit), " ".join(parents) or None
            )
        bad = pipeline._diff_violation(db, str(run_commit), commit, directory, filename)
        if bad is not None:
            return pipeline._fail(
                bad[1:]
                if bad.startswith("!")
                else f"release commit changes {bad} outside the changelog"
            )
        if not pipeline._rb_movable(ctx, spec.target):
            return pipeline._fail(f"{spec.target} is not a branch orch may move")
        return None

    def _check_back(self, spec: MergeSpec) -> Any:
        from .. import pipeline

        ctx, rel, db, base = self.ctx, self.rel, self.ctx.db, spec.target
        rb = ctx.cfg.get("release_branch")
        tip = pipeline._rev(db, f"refs/heads/{rb}")
        if tip != rel["main_merge"]:
            return pipeline._moved(f"refs/heads/{rb}", rel["main_merge"], tip)
        if not gitops.movable(db, base, ctx.s):
            return pipeline._fail(f"{base} is not a branch orch may move")
        if spec.sync != "release" and spec.source != rb:
            branch = rel["branch"]
            tip = pipeline._rev(db, f"refs/heads/{branch}")
            if tip != rel["back"]:
                return pipeline._moved(f"refs/heads/{branch}", rel["back"], tip)
        return None

    def sync(self, spec: MergeSpec) -> SyncOutcome:
        from .. import pipeline

        try:
            directory, filename = self._towncrier()
        except ValueError as ex:
            self.failure = pipeline.one_line(pipeline.clean(str(ex)), 200)
            return SyncOutcome("conflict")
        out = pipeline._merge_base_into_release(
            self.ctx, self.rel, spec.target, directory, filename
        )
        if out is not None:
            self.failure = out.message
            return SyncOutcome("conflict")
        branch = self.rel["branch"]
        tip = pipeline._rev(self.ctx.db, f"refs/heads/{branch}")
        if tip != self.rel.get("back"):  # only the release commit and its sync may go back
            moved = pipeline._moved(f"refs/heads/{branch}", str(self.rel.get("back")), tip)
            self.failure = moved.message
            return SyncOutcome("conflict")
        return SyncOutcome("merged")

    def discarded(self, spec: MergeSpec, commit: str, reason: str) -> None:
        return None  # no gate ran: nothing was discarded, and no journal line (as before)

    def before_close(self, spec: MergeSpec) -> None:
        return None

    def after_close(self, spec: MergeSpec) -> None:
        commit = self.merged or gitops.vcs(spec.db).head(f"refs/heads/{spec.target}")
        field = (
            "main_merge" if spec.kind is MergeKind.RELEASE_INTO_RELEASE_BRANCH else "merged_back"
        )
        set_release_commit(self.rel, field, commit)

    def extra_events(self, spec: MergeSpec, commit: str) -> tuple[Event, ...]:
        return ()


class _NoGate:
    """The gate runner of a release merge: its specs have gate scope `none`."""

    def run(self, request: Any) -> Any:
        raise RuntimeError("a release merge runs no gate")


def merge_release(
    ctx: Any, rel: dict, spec: MergeSpec, *, paths: tuple[str, str] | None = None
) -> MergeResult:
    """Run a release merge through the merge service; kind `sync` carries the sync's own text."""
    from .. import pipeline

    db = ctx.db
    effects = ReleaseMergeEffects(ctx, rel, paths)
    if spec.kind is MergeKind.RELEASE_INTO_RELEASE_BRANCH:
        allowed = lambda b: pipeline._rb_movable(ctx, b)  # noqa: E731
    else:
        allowed = lambda b: gitops.movable(db, b, ctx.s)  # noqa: E731
    run = str(ctx.record.run or "")

    def publish(*events: Any) -> None:
        for event in events:
            if getattr(event, "NAME", "") == "UnitMerged":
                effects.merged = event.commit  # the epilogue records this, not a re-read head
        app_events.publish(*events)

    def log(*a: Any) -> None:
        # no gate ran: the service's "merge gate passed, but ..." lines would be false
        if not (a and isinstance(a[0], str) and "merge gate passed, but" in a[0]):
            gitops.log(*a)

    service = MergeService(
        gitops.vcs(db),
        _NoGate(),
        _GitopsTracker(db),
        _SafeTickets(tickets(ctx.s)),  # type: ignore[arg-type]
        effects,
        publish,
        log,
        utc_z,
        steps=_SafeSteps(merge_steps(ctx.s), ctx.s),
        allowed=allowed,
    )
    result = service.merge(UnitRef(UnitKind.RELEASE_RUN, db, run), spec)
    if result.kind == "sync":
        return MergeResult(False, effects.failure, "sync")
    return result
