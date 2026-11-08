"""The MergeEffects port: the kind-specific steps around one merge."""

from __future__ import annotations

from typing import Protocol

from ..core.events import Event
from ..core.merge import MergeResult, MergeSpec, MergeStep
from ..core.units import UnitRef
from .vcs import SyncOutcome


class MergeEffects(Protocol):
    """Hooks the merge service calls for the parts that differ per merge kind."""

    def check(self, spec: MergeSpec) -> MergeResult | None:
        """Return a refusal before anything moves, or None to go on."""
        ...

    def sync(self, spec: MergeSpec) -> SyncOutcome:
        """The integration sync of a change record: state ok, merged, conflict or retry."""
        ...

    def discarded(self, spec: MergeSpec, commit: str, reason: str) -> None:
        """The merge commit was made but not kept (the target moved or the gate failed)."""
        ...

    def before_close(self, spec: MergeSpec) -> None:
        """Run after the target moved and before the ticket is closed."""
        ...

    def after_close(self, spec: MergeSpec) -> None:
        """Run after the ticket was closed."""
        ...

    def extra_events(self, spec: MergeSpec, commit: str) -> tuple[Event, ...]:
        """Events a kind adds to the merge's own."""
        ...


class MergeSteps(Protocol):
    """The store of unfinished merge steps, one per unit."""

    def get(self, unit: UnitRef) -> MergeStep | None: ...

    def put(self, step: MergeStep) -> None: ...

    def drop(self, unit: UnitRef) -> None: ...

    def all(self) -> tuple[MergeStep, ...]: ...

    def drop_misfiled(self) -> tuple[str, ...]:
        """Drop entries that parse but sit under another key than their unit; return the keys."""
        ...
