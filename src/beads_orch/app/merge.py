"""Ticket merge specs, the `MergeEffects` over `gitops`, and the service wiring (REQ-621).

`gitops` functions are called through the module attribute at call time, so the monkeypatches
of the tests keep working (ADR-0133 Decision 3). `gitops.do_merge` and `resume_all` call it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from ..adapters.beads import BeadsTracker
from ..adapters.beads.bd import fresh_reads
from ..adapters.git import ops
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
from ..core.text import one_line
from ..core.units import BugBatchRecord, ChangeRecord, TicketRecord, UnitKind, UnitRef
from ..platform.config import C
from ..platform.util import utc_z
from ..ports.merge import MergeSteps
from ..ports.tracker import Issue
from ..ports.units import ChangeUnit, TicketRepository
from ..ports.vcs import AutoMerge, SyncOutcome
from ..services.merge import MergeService
from ..store import decisions
from ..store.changes import changes as change_repo
from ..store.merges import steps as merge_steps
from ..store.runs import set_release_commit
from ..store.state import load_state, save_state
from ..store.tickets import tickets
from . import basegate, changeflow, gitops, pool, ticketflow
from . import decisions as app_decisions
from . import events as app_events
from . import gate as gates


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
    gate_scope = "integration" if member else "full"
    if kind is MergeKind.TICKET_INTO_BASE and not resolution:  # REQ-748: resolutions stay full
        standalone = getattr(C, "repos", {}).get(db, {}).get("standalone_test_command")
        if isinstance(standalone, str) and standalone.strip():
            gate_scope = "standalone"
    return MergeSpec(
        kind=kind,
        db=db,
        source=branch,
        target=target,
        checkout=checkout,
        gate_scope=gate_scope,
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


def _fire_merged(db: str, tid: str, s: dict, spec: MergeSpec) -> None:
    """The ticket is merged and closed: `merged`, with `integration` for a change's branch.

    A ticket not at `merge` (a record from before the flow engine) is placed there first. A
    failing fire never stops the loop; the merge is done."""
    if spec.kind not in (MergeKind.TICKET_INTO_BASE, MergeKind.TICKET_INTO_CHANGE_BRANCH):
        return
    try:
        repo = gitops.ticket_repo(s)
        rec = repo.get(db, tid)
        if rec is None:
            return
        if rec.node == "merged":
            return  # a retried close: the merge was recorded already
        if rec.node != "merge":
            repo.put(rec.evolve(node="merge"))
        integration = spec.kind is MergeKind.TICKET_INTO_CHANGE_BRANCH
        ticketflow.fire(db, tid, "merged", flags=("integration",) if integration else (), state=s)
    except Exception as e:  # noqa: BLE001 - the ticket is merged; a node write never undoes it
        gitops.log(f"{tid}: flow: merged not recorded: {type(e).__name__}")


def _delete_branch(db: str, key: str, name: str) -> None:
    r = gitops.git("branch", "-D", name, cwd=gitops.repo_path(db), check=False)
    if r.returncode:
        gitops.log(f"{key}: could not delete {name}: {r.stderr[-300:]}")


def _report(s: dict, rec: ChangeUnit, outcome: str, at: str, effect: Any) -> None:
    """Fire `outcome` for a unit at node `at`; a unit elsewhere (a retried close, a record from
    before the flow engine) runs the effect without moving a node and without a refusal hold."""
    if rec.node == at:
        changeflow.fire(s, rec.ref, outcome)
    else:
        effect(s, rec.ref, None)


@changeflow.effect("change", "change-merge>done:into base")
def _fx_change_merged(s: dict, ref: UnitRef, _t: object) -> None:
    """Edge `change-merge>done:into base`: the change is finished, its branch is deleted."""
    rec = change_repo(s).get(ref.db, ref.key)
    if rec is None:
        return
    done = gitops._apply(s, rec, lambda r: r.finished())
    name = gitops._stored_branch(done)
    _delete_branch(ref.db, done.key, name)


@changeflow.effect("change", "tickets>done:merged")
def _fx_mini_merged(s: dict, ref: UnitRef, _t: object) -> None:
    """Edge `tickets>done:merged`: the mini change is finished, its branch is deleted."""
    rec = change_repo(s).get(ref.db, ref.key)
    if rec is None:
        return
    done = gitops._apply(s, rec, lambda r: r.finished())
    name = done.integration_branch or gitops.integration_branch(done.key, done)
    _delete_branch(ref.db, done.key, name)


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

    def _unarchived(self, spec: MergeSpec, rec: ChangeUnit | None) -> str | None:
        """The reason an OpenSpec change must not merge yet: its folder is still on the
        integration branch and no archive ticket was filed, whatever the record's done flag."""
        if not isinstance(rec, ChangeRecord) or not rec.epic:
            return None
        if rec.archive and rec.archive.ticket:
            return None
        folder = rec.ref.key
        if not folder.startswith("openspec/changes/") or not spec.source:
            return None
        rp = gitops.repo_path(self.db)
        on_branch = gitops.git(
            "cat-file", "-e", f"refs/heads/{spec.source}:{folder}", cwd=rp, check=False
        )
        if on_branch.returncode != 0:
            return None  # archived on the branch (or never there)
        from ..adapters import specs as adapters_specs

        name = folder.rpartition("/")[2]
        if adapters_specs._existing_archive_ticket(self.db, rec.epic, name):
            return None
        return (
            f"Change {name} is still unarchived on {spec.source} and has no archive ticket. "
            f"File or merge an archive ticket for {name} below {rec.epic}, then release the hold."
        )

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
        unarchived = self._unarchived(spec, held)
        if unarchived is not None:
            return MergeResult(False, unarchived, "archive")
        foreign = gitops.foreign_commits(
            db, tid, s, f"refs/heads/{spec.source}", spec.target, own=(spec.source,)
        )
        if foreign is not None:
            return MergeResult(False, foreign, "foreign")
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
        own: tuple[str, ...] = ()
        if spec.kind is MergeKind.MINI_CHANGE:  # its own open mini change is not foreign
            rec = gitops.replan_record_of(db, tid, s, held=True)
            if rec is not None and rec.integration_branch:
                own = (rec.integration_branch,)
        foreign = gitops.foreign_commits(
            db, tid, s, f"refs/heads/{spec.source}", spec.target, own=own
        )
        if foreign is not None:
            return MergeResult(False, foreign, "foreign")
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
        gates.journal_discarded(
            ticket=str(self.tid), repo=self.db, target=spec.target, commit=commit, reason=reason
        )

    def before_close(self, spec: MergeSpec) -> None:
        s, db = self.s, self.db
        _fire_merged(db, self.tid, s, spec)  # before the service records the version it publishes
        if spec.kind in _CHANGE_KINDS:
            key = spec.after.change_key
            held = gitops._record_at(s, key)
            if held is not None and getattr(held, "change_merge", None) != "merged":
                gitops._apply(s, held, lambda r: r.merged())
            decisions.promote_change(s, db, _change_name(key))
        self._register_decision(spec)

    def _register_decision(self, spec: MergeSpec) -> None:
        rec = gitops.ticket_repo(self.s).ticket(self.db, self.tid)
        if rec.decision:  # register_merged skips a record that is registered already
            app_decisions.register_merged(
                self.s, self.db, self.tid, rec, spec.after.decision_scope, spec.target
            )

    def after_close(self, spec: MergeSpec) -> None:
        s, db = self.s, self.db
        if spec.kind in _CHANGE_KINDS:
            held = gitops._record_at(s, spec.after.change_key)
            if held is not None:
                _report(s, held, "merged", "change-merge", _fx_change_merged)
            return
        if spec.kind is MergeKind.MINI_CHANGE:
            found = gitops.replan_record_of(db, self.tid, s, held=True)
            if found is not None:
                _report(s, found, "merged", "tickets", _fx_mini_merged)
        ops.remove_worktree(db, self.tid, spec.source)

    def extra_events(self, spec: MergeSpec, commit: str) -> tuple[Event, ...]:
        key = spec.after.change_key
        archive = getattr(gitops._record_at(self.s, key), "archive", None) if key else None
        if key and archive is not None and archive.ticket == self.tid:
            if archive.node == "merge":  # an archive that ran outside the engine has no step
                try:
                    changeflow.fire(self.s, archive.ref, "merged")
                except Exception as e:  # noqa: BLE001 - the merge is done; never stop the loop
                    gitops.log(f"{self.tid}: archive flow not moved: {type(e).__name__}: {e}")
            unit = UnitRef(UnitKind.CHANGE, self.db, _change_name(key))
            return (ChangeArchived(unit, 0, utc_z(), target=spec.target, commit=commit),)
        return ()


class _GitopsTracker(BeadsTracker):
    """The tracker whose merge-epilogue calls go through `gitops` at call time (ADR-0133).

    The epilogue reads the merged ticket afresh, past the pass cache: the row the caller read
    before the merge job started can lack a flag set since (`release_after_merge`).
    """

    def __init__(self, db: str, row: dict | None = None) -> None:
        super().__init__(db)
        self._row = row

    def get(self, issue_id: str, *, check: bool = True) -> Issue | None:
        with fresh_reads():
            row = gitops.issue(self.db, issue_id)
        if not row:
            raise OSError(f"{issue_id}: bd returned no row")  # the epilogue retries (ADR-0133)
        return row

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

    def drop_misfiled(self) -> tuple[str, ...]:
        """Remove the entries stored under a key that is not their unit (REQ-680)."""
        try:
            popped = self._inner.drop_misfiled()
        except Exception as e:  # noqa: BLE001 - the merge goes on without its recovery step
            gitops.log(f"merges: could not save the merge step: {e}")
            return ()
        if popped:
            try:
                save_state(self._s)
            except Exception as e:  # noqa: BLE001 - the merge goes on without its recovery step
                gitops.log(f"merges: could not save the merge step: {e}")
        return popped


def _service(
    db: str,
    tid: str,
    s: dict,
    issue: dict,
    target: str,
    effects: GitMergeEffects | None = None,
    gate: Any = None,
    *,
    review: bool = True,
) -> MergeService:
    """The merge service of one merge; `review=False` passes no Reviewed-by trailer (REQ-166)."""
    repo = tickets(s)
    return MergeService(
        gitops.vcs(db),
        gate or gates.TicketGate(s, db, tid, issue, target),
        _GitopsTracker(db, issue),
        _SafeTickets(repo),  # type: ignore[arg-type]
        effects or GitMergeEffects(s, db, tid, issue),
        app_events.publish,
        lambda *a: gitops.log(*a),
        utc_z,
        steps=_SafeSteps(merge_steps(s), s),
        allowed=lambda b: gitops.movable(db, b, s),
        trailers=(lambda t: gitops.review_trailers(repo.ticket(db, t)))
        if review
        else (lambda t: ()),
    )


class _TestedGate:
    """Wrap a gate runner; note the commit a full, unnarrowed passed gate tested (REQ-749 a)."""

    def __init__(self, inner: Any, db: str) -> None:
        self.inner, self.db = inner, db
        self.tested: str | None = None

    def run(self, request: Any) -> Any:
        out = self.inner.run(request)
        if out.passed and getattr(out, "full", False):
            try:
                self.tested = gitops.vcs(self.db).head(at=request.checkout)
            except Exception as e:  # noqa: BLE001 - the reset never stops a merge
                gitops.log(f"{self.db}: tested commit not read: {type(e).__name__}: {e}")
        return out


def _reset_base_gate(db: str, tid: str, tested: str | None) -> None:
    """A passed full gate resets the count by the commit it tested. Never raises."""
    if not tested:
        return
    try:
        basegate.reset_covered_saved(db, tested)
    except Exception as e:  # noqa: BLE001 - the reset never stops the loop
        gitops.log(f"{tid}: base gate count not reset: {type(e).__name__}: {e}")


def _note_base_gate(spec: MergeSpec, tid: str, result: MergeResult) -> None:
    """Count a standalone merge with the base head it left. Never raises: the merge is done."""
    if not result.ok or spec.gate_scope != "standalone":
        return
    try:
        head = gitops.vcs(spec.db).head(f"refs/heads/{spec.target}")
        basegate.count_saved(spec.db, tid, head)
    except Exception as e:  # noqa: BLE001 - the count never stops the loop
        gitops.log(f"{tid}: base gate count not saved: {type(e).__name__}: {e}")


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
    tested = _TestedGate(gates.TicketGate(s, db, tid, i, target), db)
    result = _service(db, tid, s, i, target, effects, gate=tested).merge(unit, spec)
    _note_base_gate(spec, tid, result)
    if result.ok and spec.gate_scope == "full":
        _reset_base_gate(db, tid, tested.tested)
    return result.as_tuple()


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
    # a change merge carries no review trailer: its epic's review_tool is not the reviewer of
    # the merged tickets (REQ-166 (e), ADR-0027 D6)
    tested = _TestedGate(gates.TicketGate(s, db, tid, i, base), db)
    result = _service(db, tid, s, i, base, gate=tested, review=False).merge(unit, spec)
    if result.ok:
        _reset_base_gate(db, tid, tested.tested)
    return result.as_tuple()


@changeflow.effect("change", "tickets>change-merge:done")
@changeflow.effect("change", "archive>change-merge:integration branch")
def _fx_change_ready(s: dict, ref: UnitRef, _t: object) -> None:
    """The change merge starts (once: `change_ready` waits on a pending or merged one)."""
    change_ready(s, ref.db, f"{ref.db}:{ref.key}")


def change_ready(s: dict, db: str, k: str) -> ChangeUnit:
    """All tickets of the change `k` (`<db>:<key>`) are merged: start its change merge."""
    rec = change_repo(s).get(db, k.partition(":")[2])
    if not isinstance(rec, (ChangeRecord, BugBatchRecord)):
        raise KeyError(k)
    state = rec.change_merge
    if state == "pending":
        return rec  # waits for approval or a human
    epic = rec.epic
    if epic is None:
        raise KeyError("epic")
    unit = UnitRef(UnitKind.TICKET, db, epic)
    if merge_steps(s).get(unit) is not None:
        return rec  # merged already: `resume_all` finishes it, never a second change merge
    if state == "merged":
        return rec  # merged: only the merge service and its store write steps (REQ-655)
    # written first: merge_or_hold reads it, and a merge that completes inside it finds its node
    change_repo(s).put(rec.evolve(change_merge="pending", node="change-merge"))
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
    from .pipeline import release

    back = rel.get("back")
    return back is None or not release._is_ancestor(db, f"refs/heads/{base}", back)


class ReleaseMergeEffects:
    """`MergeEffects` of the release merges: today's checks and sync of `pipeline`, no close."""

    def __init__(self, ctx: Any, rel: dict, paths: tuple[str, str] | None = None) -> None:
        self.ctx, self.rel, self._paths = ctx, rel, paths
        self.failure = ""  # the text of the sync that did not finish
        self.merged: str | None = None  # the merge commit the service published

    def _towncrier(self) -> tuple[str, str]:
        from .pipeline import release

        if self._paths is None:
            self._paths = release._towncrier_paths(self.ctx.db, self.ctx.record.commit)
        return self._paths

    def check(self, spec: MergeSpec) -> MergeResult | None:
        from .pipeline import release
        from .pipeline import run as pipeline

        out: Any = None
        try:
            if spec.kind is MergeKind.RELEASE_INTO_RELEASE_BRANCH:
                out = self._check_main(spec, *self._towncrier())
            else:
                out = self._check_back(spec)
        except ValueError as ex:
            out = release._fail(pipeline.one_line(pipeline.clean(str(ex)), 200))
        return MergeResult(False, out.message, "check") if out is not None else None

    def _check_main(self, spec: MergeSpec, directory: str, filename: str) -> Any:
        from .pipeline import release
        from .pipeline import run as pipeline

        ctx, rel, db = self.ctx, self.rel, self.ctx.db
        run_commit, branch, commit = ctx.record.commit, rel["branch"], rel["commit"]
        tip = pipeline._rev(db, f"refs/heads/{branch}")
        if tip != commit:
            return release._moved(f"refs/heads/{branch}", commit, tip)
        r = pipeline.git(
            "rev-list", "--parents", "-n", "1", commit, cwd=pipeline.ref_dir(db), check=False
        )
        parents = (r.stdout or "").split()[1:]
        if parents != [run_commit]:
            return release._moved(f"parent of {commit}", str(run_commit), " ".join(parents) or None)
        bad = release._diff_violation(db, str(run_commit), commit, directory, filename)
        if bad is not None:
            return release._fail(
                bad[1:]
                if bad.startswith("!")
                else f"release commit changes {bad} outside the changelog"
            )
        if not release._rb_movable(ctx, spec.target):
            return release._fail(f"{spec.target} is not a branch orch may move")
        return None

    def _check_back(self, spec: MergeSpec) -> Any:
        from .pipeline import release
        from .pipeline import run as pipeline

        ctx, rel, db, base = self.ctx, self.rel, self.ctx.db, spec.target
        rb = ctx.cfg.get("release_branch")
        tip = pipeline._rev(db, f"refs/heads/{rb}")
        if tip != rel["main_merge"]:
            return release._moved(f"refs/heads/{rb}", rel["main_merge"], tip)
        if not gitops.movable(db, base, ctx.s):
            return release._fail(f"{base} is not a branch orch may move")
        if spec.sync != "release" and spec.source != rb:
            branch = rel["branch"]
            tip = pipeline._rev(db, f"refs/heads/{branch}")
            if tip != rel["back"]:
                return release._moved(f"refs/heads/{branch}", rel["back"], tip)
        return None

    def sync(self, spec: MergeSpec) -> SyncOutcome:
        from .pipeline import release
        from .pipeline import run as pipeline

        try:
            directory, filename = self._towncrier()
        except ValueError as ex:
            self.failure = pipeline.one_line(pipeline.clean(str(ex)), 200)
            return SyncOutcome("conflict")
        out = release._merge_base_into_release(self.ctx, self.rel, spec.target, directory, filename)
        if out is not None:
            self.failure = out.message
            return SyncOutcome("conflict")
        branch = self.rel["branch"]
        tip = pipeline._rev(self.ctx.db, f"refs/heads/{branch}")
        if tip != self.rel.get("back"):  # only the release commit and its sync may go back
            moved = release._moved(f"refs/heads/{branch}", str(self.rel.get("back")), tip)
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


def _release_service(
    ctx: Any, rel: dict, kind: MergeKind, paths: tuple[str, str] | None = None
) -> tuple[MergeService, ReleaseMergeEffects]:
    from .pipeline import release

    db = ctx.db
    effects = ReleaseMergeEffects(ctx, rel, paths)
    if kind is MergeKind.RELEASE_INTO_RELEASE_BRANCH:
        allowed = lambda b: release._rb_movable(ctx, b)  # noqa: E731
    else:
        allowed = lambda b: gitops.movable(db, b, ctx.s)  # noqa: E731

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
    return service, effects


def merge_release(
    ctx: Any, rel: dict, spec: MergeSpec, *, paths: tuple[str, str] | None = None
) -> MergeResult:
    """Run a release merge through the merge service; kind `sync` carries the sync's own text."""
    service, effects = _release_service(ctx, rel, spec.kind, paths)
    db = ctx.db
    run = str(ctx.record.run or "")
    result = service.merge(UnitRef(UnitKind.RELEASE_RUN, db, run), spec)
    if result.kind == "sync":
        return MergeResult(False, effects.failure, "sync")
    return result


# ------------------------------------------------- the resume of stored steps (REQ-656)

_PINNED = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_TICKET_KINDS = (
    MergeKind.TICKET_INTO_BASE,
    MergeKind.TICKET_INTO_CHANGE_BRANCH,
    MergeKind.MINI_CHANGE,
    MergeKind.RESOLUTION,
)


def _epic_record(s: dict, db: str, tid: str, *, merged: bool = False) -> ChangeUnit | None:
    """The open record whose epic is `tid`; with `merged` also one left in state `merged`."""
    allowed = ("pending", "merged") if merged else ("pending",)
    for rec in change_repo(s).changes(db):
        if rec.done or rec.epic != tid:
            continue
        if getattr(rec, "change_merge", None) in allowed:
            return rec
    return None


_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")


def _ticket_branch_ok(db: str, tid: str, s: dict, branch: str, target: str) -> bool:
    """`branch` is the ticket's branch: the recorded one, else (the record is cleared after a
    merge) a plain name that is neither the target nor a branch orch may move."""
    recorded = gitops.ticket_repo(s).ticket(db, tid).branch
    if recorded:
        return branch == recorded
    return bool(
        _BRANCH.fullmatch(branch)
        and ".." not in branch
        and not branch.startswith("refs/")
        and not branch.endswith((".lock", "/"))
        and branch == gitops.branch_name(gitops.issue(db, tid))
        and branch != target
        and not gitops.movable(db, branch, s)
    )


def _recovery_ticket_spec(db: str, tid: str, s: dict, target: str, branch: str) -> MergeSpec:
    """The spec of a ticket whose merge was interrupted (no checkout: it is merged already)."""
    found = gitops.change_of(db, tid, s, held=True)
    return _ticket_spec(
        db, s, target, branch, None, found.key if found else None,
        decided=None, approved=False, what="recovered: ", mini=_is_mini(db, tid, s, target),
        resolution=found is not None and gitops.resolution_of(db, tid, s) is not None,
    )  # fmt: skip


def _check_step(step: MergeStep, spec: MergeSpec, *, target: str) -> str | None:
    """Why the step does not match the spec its unit gives, else None."""
    if step.source != spec.source or step.target != spec.target or step.target != target:
        return "its source or target is not the unit's"
    return None


def _resume_ticket(s: dict, step: MergeStep) -> bool | None:
    """Resume a ticket or change step; None when the step is dropped as invalid or gone."""
    db, tid = step.unit.db, step.unit.key
    i = gitops.issue(db, tid)
    if not i:
        gitops.log(f"{step.unit}: dropped the merge step: the ticket is gone")
        return None
    if step.kind in _CHANGE_KINDS:
        rec = _epic_record(s, db, tid, merged=True)
        if rec is None:
            gitops.log(f"{step.unit}: dropped the merge step: no open change record")
            return None
        spec = change_spec(db, tid, s, rec, decided=None, approved=False, what="recovered: ")
        expected = gitops.base_of(db)
        if spec.kind is not step.kind:
            gitops.log(f"{step.unit}: dropped the merge step: its kind is not the change's")
            return None
    else:
        expected = gitops.ticket_base(db, i, s)
        if not _ticket_branch_ok(db, tid, s, step.source, expected):
            gitops.log(f"{step.unit}: dropped the merge step: its source is not the ticket's")
            return None
        spec = _recovery_ticket_spec(db, tid, s, expected, step.source)
    why = _check_step(step, spec, target=expected)
    if why is not None:
        gitops.log(f"{step.unit}: dropped the merge step: {why}")
        return None
    return _service(db, tid, s, i, step.target).resume(step, spec)


def _release_context(s: dict, step: MergeStep) -> tuple[Any, dict] | None:
    """The step context and recorded release of the run a release step belongs to."""
    from ..store.runs import runs as run_repo
    from .pipeline import run as pipeline

    db = step.unit.db
    for kind in pipeline.KINDS:
        table = kind.tables().get(db)
        rec = run_repo(s).run(kind.unit, db)
        if table is None or rec.run != step.unit.key or not rec.release:
            continue
        index = rec.index if 0 <= rec.index < len(rec.steps) else 0
        name = rec.steps[index] if rec.steps else "release"
        ctx = pipeline.StepContext(
            db, name, "", index, pipeline.run_stored(rec), {}, table, s, datetime.now(UTC),
            None, lambda: False, kind, rec,
        )  # fmt: skip
        return ctx, dict(rec.release)
    return None


def _resume_release(s: dict, step: MergeStep) -> bool | None:
    from .pipeline import release
    from .pipeline import run as pipeline

    found = _release_context(s, step)
    if found is None:
        gitops.log(f"{step.unit}: dropped the merge step: no run record of it")
        return None
    ctx, rel = found
    rb = ctx.cfg.get("release_branch")
    branch = rel.get("branch")
    if step.kind is MergeKind.RELEASE_INTO_RELEASE_BRANCH:
        ok = step.source == branch and step.target == rb
    else:
        ok = step.source in (branch, rb) and step.target == gitops.base_of(ctx.db)
    if not ok or not isinstance(rb, str):
        gitops.log(f"{step.unit}: dropped the merge step: its source or target is not the run's")
        return None
    spec = release_spec(ctx, rel, step.kind, step.source, step.target)
    service, _ = _release_service(ctx, rel, step.kind)
    done = service.resume(step, spec)
    release._keep_release(ctx, rel)
    pipeline._save(s, ctx.record)
    return done


def resume_all(s: dict, *, busy: set[str]) -> set[tuple[str, str]]:
    """Finish every stored merge step whose target is free (REQ-656, design Decision 5).

    Returns the `(db, key)` of the units whose step it finished, so a caller that read
    tickets before the call skips exactly those without reading them again.

    A step that is malformed or whose unit is gone is dropped and logged; one failing step is
    logged and the next is tried. The step is validated before any git call.

    Two more rules run before any busy check, claim or git call (REQ-680, ADR-0155): an entry
    stored under a key that is not its unit is dropped, and so is a step of a db that is not
    configured.
    """
    finished: set[tuple[str, str]] = set()
    steps = merge_steps(s)
    for misfiled in _SafeSteps(steps, s).drop_misfiled():
        gitops.log(f"{misfiled}: dropped the merge step: its key is not its unit")
    for step in steps.all():
        if step.unit.db not in C.repos:
            gitops.log(f"{step.unit}: dropped the merge step: its repo is not configured")
            _drop(s, step)
            continue
        key = pool.target_key(step.unit.db, step.target)
        if key in busy:
            continue
        try:
            if not _PINNED.fullmatch(step.pinned):
                gitops.log(f"{step.unit}: dropped the merge step: pinned is not a commit id")
                _drop(s, step)
                continue
            with pool.claim({key}, wait=False, stopping=lambda: False) as ok:
                if not ok:
                    continue
                # the stored section, not the pass's copy: a job may have finished the step
                if _stored_step(s, step) != step:
                    continue  # finished or replaced since the snapshot (a pipeline job)
                if step.kind in _RELEASE_KINDS:
                    done = _resume_release(s, step)
                else:
                    done = _resume_ticket(s, step)
            if done is None:
                _drop(s, step)
            elif done:
                finished.add((step.unit.db, step.unit.key))
            else:
                gitops.log(f"{step.unit}: merge step not finished yet")
        except Exception as e:  # noqa: BLE001 - a failing step never stops the loop or the rest
            gitops.log(f"{step.unit}: could not resume the merge step: {one_line(str(e))}")
    return finished


def _stored_step(s: dict, step: MergeStep) -> MergeStep | None:
    """The step as stored now (a job may have finished it since the pass loaded `s`)."""
    try:
        return merge_steps(load_state()).get(step.unit)
    except Exception:  # noqa: BLE001 - an unreadable state: trust the snapshot
        return merge_steps(s).get(step.unit)


def _drop(s: dict, step: MergeStep) -> None:
    _SafeSteps(merge_steps(s), s).drop(step.unit)


def migrate_steps(s: dict, interrupted: Iterable[tuple[str, str]]) -> None:
    """Once: derive steps from interrupted tickets and records left `merged` (REQ-656)."""
    if isinstance(s.get("merges"), dict):
        return
    steps = merge_steps(s)
    s["merges"] = {}
    found: list[MergeStep] = []
    now = utc_z()

    def derive(db: str, tid: str) -> MergeStep | None:
        i = gitops.issue(db, tid)
        if not i or i.get("status") == "closed":
            return None
        rec = gitops.change_epic(db, tid, s)
        unit = UnitRef(UnitKind.TICKET, db, tid)
        if rec is not None:
            return _change_step(s, db, unit, rec, now)
        target = gitops.ticket_base(db, i, s)
        branch = gitops.ticket_repo(s).ticket(db, tid).branch or gitops.branch_name(i)
        spec = _recovery_ticket_spec(db, tid, s, target, branch)
        pinned = gitops.vcs(db).head(f"refs/heads/{spec.source}")
        return MergeStep(unit, spec.kind, spec.source, target, pinned, now) if pinned else None

    for db, tid in interrupted:
        try:
            step = derive(db, tid)
        except Exception as e:  # noqa: BLE001 - a failing derivation never stops the start
            gitops.log(f"{tid}: merge step not derived: {one_line(str(e))}")
            continue
        if step is not None:
            found.append(step)
    for rec in change_repo(s).changes():
        if rec.done or getattr(rec, "change_merge", None) != "merged" or rec.epic is None:
            continue
        unit = UnitRef(UnitKind.TICKET, rec.ref.db, rec.epic)
        try:
            step = _change_step(s, rec.ref.db, unit, rec, now)
        except Exception as e:  # noqa: BLE001 - a failing derivation never stops the start
            gitops.log(f"{rec.key}: merge step not derived: {one_line(str(e))}")
            continue
        if step is not None and all(f.unit != unit for f in found):
            found.append(step)
    for step in found:
        steps.put(step)
    if found:
        gitops.log(f"derived {len(found)} merge step(s) from an older state")


def _change_step(s: dict, db: str, unit: UnitRef, rec: ChangeUnit, now: str) -> MergeStep | None:
    spec = change_spec(db, unit.key, s, rec, decided=None, approved=False)
    pinned = gitops.vcs(db).head(f"refs/heads/{spec.source}")
    return MergeStep(unit, spec.kind, spec.source, spec.target, pinned, now) if pinned else None
