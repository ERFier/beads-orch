"""Ticket merge specs, the `MergeEffects` over `gitops`, and the service wiring (REQ-621).

`gitops` functions are called through the module attribute at call time, so the monkeypatches
of the tests keep working (ADR-0133 Decision 3). `gitops.do_merge`, `finish_merged` and
`_finish_change_merge` call it.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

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
)
from ..core.units import TicketRecord, UnitKind, UnitRef
from ..ports.tracker import Issue
from ..ports.units import TicketRepository
from ..ports.vcs import SyncOutcome
from ..services.merge import MergeService
from ..store.tickets import tickets
from ..util import utc_z
from . import events as app_events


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
) -> MergeSpec:
    member = found_key is not None and target != gitops.base_of(db)
    dscope = f"change:{_change_name(found_key)}" if member and found_key else "base"
    return MergeSpec(
        kind=MergeKind.TICKET_INTO_CHANGE_BRANCH if member else MergeKind.TICKET_INTO_BASE,
        db=db,
        source=branch,
        target=target,
        checkout=checkout,
        gate_scope="integration" if member else "full",
        sync="base",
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
        decided=decided, approved=approved,
    )  # fmt: skip


def change_spec(
    db: str, tid: str, s: dict, k: str, rec: object, name: str, base: str, *, what: str = ""
) -> MergeSpec:
    """The spec of a change merge: the integration branch into the base."""
    return MergeSpec(
        kind=MergeKind.CHANGE_MERGE,
        db=db,
        source=name,
        target=base,
        checkout=None,
        gate_scope="full",
        sync="none",
        approval=ApprovalPolicy(None, False),
        conflict=ConflictHandling(),
        after=AfterEffects(
            close_reason=f"Change merged into {base}",
            decision_scope="base",
            change_key=k,
            change_merge=True,
            what=f"{what}change {name} ",
        ),
    )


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
        resolving = found is not None and gitops.resolution_of(db, tid, s) is not None
        if found is not None:
            k = found.key
            if found.blocked or (gitops._conflict_of(found) and not resolving):
                return MergeResult(False, f"Change {k} is held; the merge waits.", "change")
            if not resolving:
                state = gitops.sync_integration(db, found, s)[0]
                if state in ("conflict", "retry"):
                    why = f"Merging {gitops.base_of(db)} into {target} did not finish ({state})."
                    return MergeResult(False, why, "change" if state == "conflict" else "moved")
        return None

    def check(self, spec: MergeSpec) -> MergeResult | None:
        s, db, tid = self.s, self.db, self.tid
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
        return SyncOutcome("ok")

    def discarded(self, spec: MergeSpec, commit: str, reason: str) -> None:
        gitops._journal_discarded(
            ticket=str(self.tid), repo=self.db, target=spec.target, commit=commit, reason=reason
        )

    def before_close(self, spec: MergeSpec) -> None:
        rec = gitops.ticket_repo(self.s).ticket(self.db, self.tid)
        if rec.decision:
            decisions.register_merged(
                self.s, self.db, self.tid, rec, spec.after.decision_scope, spec.target
            )
        if spec.kind is MergeKind.CHANGE_MERGE:
            held = gitops._record_at(self.s, spec.after.change_key)
            if held is not None:
                gitops._test_budget(self.db, self.tid, held, self.s)

    def after_close(self, spec: MergeSpec) -> None:
        if spec.kind is not MergeKind.CHANGE_MERGE:  # its branch is deleted by the caller
            gitops._finish_replan(self.db, self.tid, self.s, spec.target)
            gitops.remove_worktree(self.db, self.tid, spec.source)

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
        decided=None, approved=False, what="recovered: ",
    )  # fmt: skip
    commit = gitops.vcs(db).head(f"refs/heads/{target}")
    return _service(db, tid, s, i, target).finish(UnitRef(UnitKind.TICKET, db, tid), spec, commit)


def finish_change(
    db: str, tid: str, s: dict, epic_issue: dict, k: str, rec: object, name: str, base: str,
    *, what: str = "",
) -> bool:  # fmt: skip
    """The epilogue of a change merge (the epic's close, events and effects) via the service."""
    spec = change_spec(db, tid, s, k, rec, name, base, what=what)
    commit = gitops.vcs(db).head(f"refs/heads/{base}")
    return _service(db, tid, s, epic_issue, base).finish(
        UnitRef(UnitKind.TICKET, db, tid), spec, commit
    )
