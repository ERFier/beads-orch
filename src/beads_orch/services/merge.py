"""The merge service: the one fixed sequence of every merge and its epilogue (REQ-620, REQ-623).

Order: pre-merge checks, sync of the source with its target, head pinned and checked against
the approval, gate in the spec's scope, `merge_into`, then `finish`. A target that moved
during the gate is retried `spec.conflict.retries` times. Imports only core, ports and
services (ADR-0119); nothing calls it yet.

Two things the ports do not carry are constructor keywords with safe defaults: `allowed`
(which branches `merge_into` may move; default none) and `trailers` (the commit trailers of
a ticket; default none). The base-merge-on-accepted case of the approval check is expressed
with `Vcs.is_ancestor`/`resolve`: after a sync that merged, the pinned head counts as the
accepted one when an accepted tip and the target tip are both its ancestors.
"""

from __future__ import annotations

import dataclasses
import subprocess
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path, PurePosixPath
from typing import Any

from ..core.events import UnitClosed, UnitMerged
from ..core.merge import MergeKind, MergeResult, MergeSpec, MergeStep
from ..core.units import UnitKind, UnitRef
from ..ports.gate_runner import GateRequest, GateRunner
from ..ports.merge import MergeEffects, MergeSteps
from ..ports.tracker import Tracker
from ..ports.units import TicketRepository
from ..ports.vcs import AutoMerge, Vcs

_NOWHERE = Path(".")


def _paths_text(paths: tuple[str, ...]) -> str:
    return ", ".join(paths) if paths else "(unknown paths)"


class MergeService:
    """Run one merge through the fixed sequence."""

    def __init__(
        self,
        vcs: Vcs,
        gate: GateRunner,
        tracker: Tracker,
        tickets: TicketRepository,
        effects: MergeEffects,
        publish: Callable[..., None],
        log: Callable[[str], None],
        now: Callable[[], str],
        *,
        steps: MergeSteps,
        allowed: Callable[[str], bool] = lambda branch: False,
        trailers: Callable[[str], tuple[str, ...]] = lambda tid: (),
        command: Callable[[UnitRef], str] = lambda unit: "",
    ) -> None:
        self._vcs = vcs
        self._gate = gate
        self._tracker = tracker
        self._tickets = tickets
        self._effects = effects
        self._publish = publish
        self._log = log
        self._now = now
        self._steps = steps
        self._allowed = allowed
        self._trailers = trailers
        self._command = command

    def merge(self, unit: UnitRef, spec: MergeSpec) -> MergeResult:
        """Merge `spec.source` into `spec.target`; the result is the callers' (ok, why, kind)."""
        refused = self._effects.check(spec)
        if refused is not None:
            return refused
        source, target, db = spec.source, spec.target, spec.db
        tid = unit.key
        approval = spec.approval
        accepted = approval.accepted  # grows over the attempts, as orch's own base merges land
        for attempt in range(1 + spec.conflict.retries):
            state = "ok"
            if spec.sync == "base" and spec.checkout is not None:
                synced = self._vcs.sync(spec.checkout, target)
                state = synced.state
                if state == "conflict":
                    why = (
                        f"Merging {target} into {source} conflicts in: "
                        f"{_paths_text(synced.paths)}. Merge it and resolve the conflicts."
                    )
                    return MergeResult(False, why, "conflict")
            if spec.sync in ("integration", "release"):
                synced = self._effects.sync(spec)
                state = synced.state
                if state in ("conflict", "retry"):
                    why = f"Merging {target} into {source} did not finish ({state})."
                    if spec.sync == "release":
                        return MergeResult(False, "", "sync")
                    return MergeResult(False, why, "change" if state == "conflict" else "moved")
            commit: str | None = None
            checkouts = self._vcs.detached(source) if spec.detached else nullcontext(spec.checkout)
            with checkouts as path:
                pinned = self._vcs.head(at=path)
                if accepted is not None:
                    if state == "merged" and self._vcs.base_merge_on(pinned, accepted, target):
                        accepted = accepted | {pinned}
                    if pinned not in accepted:
                        if approval.approved:
                            why = f"{source} moved after the approval; run orch approve again."
                            return MergeResult(False, why, "approval-moved")
                        why = f"{source} moved after the approval decision; it is decided again."
                        return MergeResult(False, why, "moved")
                if spec.gate_scope != "none":
                    gate = self._gate.run(
                        GateRequest(unit, spec.gate_scope, self._command(unit), path or _NOWHERE)
                    )
                    if not gate.passed:
                        kind = "env" if gate.failure == "env" else "gate"
                        return MergeResult(False, f"After merging {target}: {gate.why}", kind)
                if not pinned or self._vcs.head(f"refs/heads/{source}") != pinned:
                    why = f"{source} changed while the merge gate ran."
                    return MergeResult(False, why, "moved")
                self._steps.put(MergeStep(unit, spec.kind, source, target, pinned, self._now()))
                merged = self._vcs.merge_into(
                    source, target, allowed=self._allowed, trailers=self._trailers(tid)
                )
                if not merged.ok:
                    self._steps.drop(unit)
                if merged.ok:
                    commit = merged.commit or self._vcs.head(f"refs/heads/{target}")
                elif merged.kind == "conflict":
                    moved_to = self._vcs.head(f"refs/heads/{target}")
                    reason = f"{target} moved to {moved_to[:12]}"
                    self._effects.discarded(spec, moved_to, reason)
                    if attempt < spec.conflict.retries:
                        self._log(
                            f"{tid}: merge gate passed, but {reason}; "
                            "updating the branch and gating again"
                        )
                        continue
                    self._log(f"{tid}: merge gate passed, but {reason} again; the merge waits")
            if commit is not None:
                self.finish(unit, spec, commit)
                return MergeResult(True)
            kind = spec.conflict.moved_kind if merged.kind == "conflict" else merged.kind
            return MergeResult(False, merged.why, kind)
        return MergeResult(False, f"{source} was not merged into {db}/{target}.", "moved")

    def resume(self, step: MergeStep, spec: MergeSpec) -> bool:
        """Finish a stored step whose merge commit is on the target; else drop it (REQ-656)."""
        commit = self._vcs.merge_commit_of(step.pinned, step.target)
        if commit is None:
            self._steps.drop(step.unit)
            return False
        return self.finish(step.unit, spec, commit)

    def preview(self, spec: MergeSpec, theirs: str) -> AutoMerge | None:
        """Git's automatic merge of `theirs` into the target of a resolution spec, else None."""
        if spec.kind is not MergeKind.RESOLUTION:
            return None
        return self._vcs.auto_merge(f"refs/heads/{spec.target}", theirs)

    def finish(self, unit: UnitRef, spec: MergeSpec, commit: str) -> bool:
        """The epilogue once the target moved. False when the ticket could not be closed."""
        done = self._epilogue(unit, spec, commit)
        if done:
            self._steps.drop(unit)
        return done

    def _epilogue(self, unit: UnitRef, spec: MergeSpec, commit: str) -> bool:
        tid, target, db = unit.key, spec.target, spec.db
        after = spec.after
        if not after.close_reason:  # no close (release merges): only the merge event
            event = UnitMerged(
                unit, 0, self._now(), source=spec.source, target=target, commit=commit,
                change=after.change_key,
            )  # fmt: skip
            try:
                self._publish(event)
            except Exception as e:  # noqa: BLE001 - the merge is done; never stop the loop
                self._log(f"{tid}: could not publish the merge events: {e}")
            self._effects.after_close(spec)
            return True
        step = self._steps.get(unit)
        if step is None or not step.closed:
            try:
                row = dict(self._tracker.get(tid, check=False) or {})
            except (OSError, subprocess.SubprocessError) as e:
                # a stale row could miss a flag set since (`release_after_merge`): retry
                self._log(f"{tid}: could not read the ticket before closing it: {e}")
                return False
            if row.get("status") == "closed":  # closed by hand: only the hooks around the close run
                self._effects.before_close(spec)
                self._effects.after_close(spec)
                return True
            self._tracker.remove_label(tid, "ready-to-merge")
            self._tracker.remove_label(tid, "needs-human")
            self._effects.before_close(spec)
            try:
                self._tracker.close(tid, after.close_reason)
            except (OSError, subprocess.SubprocessError) as e:
                self._log(f"{tid}: could not close the ticket after the merge: {e}")
                return False
            if step is not None:
                self._steps.put(dataclasses.replace(step, closed=True))
        try:  # a flag accepted before the close (`orch release after` refuses closed tickets)
            row = dict(self._tracker.get(tid, check=False) or {})
        except (OSError, subprocess.SubprocessError) as e:
            self._log(f"{tid}: could not read the ticket after closing it: {e}")
            return False
        if not row:
            self._log(f"{tid}: could not read the ticket after closing it: empty row")
            return False
        self._log(f"{tid}: {after.what}merged into {db}/{target}")
        version = 0
        if not after.change_merge:
            record = self._tickets.ticket(db, tid)
            version = self._tickets.commit(
                record.noted(f"Merged into {target} at {commit[:12]}")
            ).version
        at = self._now()
        event_unit = unit
        if after.change_merge:
            name = PurePosixPath(after.change_key.split(":", 1)[-1]).name or unit.key
            event_unit = UnitRef(UnitKind.CHANGE, db, name)
        events: tuple[Any, ...] = (
            UnitMerged(
                event_unit, version, at, source=spec.source, target=target, commit=commit,
                change=after.change_key, row=row,
            ),
            UnitClosed(
                event_unit, version, at, reason=after.close_reason, outcome="merged",
                target=target, row=row,
            ),
            *self._effects.extra_events(spec, commit),
        )  # fmt: skip
        try:
            self._publish(*events)
        except Exception as e:  # noqa: BLE001 - merge and close are done; never stop the loop
            self._log(f"{tid}: could not publish the merge events: {e}")
        self._effects.after_close(spec)
        return True
