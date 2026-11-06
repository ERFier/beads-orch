"""The MergeEffects port: the kind-specific steps around one merge."""

from __future__ import annotations

from typing import Protocol

from ..core.events import Event
from ..core.merge import MergeResult, MergeSpec


class MergeEffects(Protocol):
    """Hooks the merge service calls for the parts that differ per merge kind."""

    def check(self, spec: MergeSpec) -> MergeResult | None:
        """Return a refusal before anything moves, or None to go on."""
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
