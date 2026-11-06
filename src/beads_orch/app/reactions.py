"""The reactions of ADR-0129: subscribers of the app event bus that act on domain events.

`release-trigger` is the only writer of release triggers (REQ-599).
"""

from __future__ import annotations

from .. import state
from ..config import base_of
from ..core.events import Event


def _write(db: str, source: str, after: str | None) -> None:
    """Write the trigger into state.json; the pass's later `save_state` adopts it."""

    def apply(doc: dict) -> dict:
        state.write_release_trigger(doc, db, source, after)
        return doc

    state._rewrite_state(apply, "release-trigger")


def release_trigger(event: Event) -> None:
    """Event-bus subscriber `release-trigger`: the release trigger of a flagged row (REQ-599)."""
    name = event.NAME
    after: str | None = None
    if name == "UnitMerged":
        target = getattr(event, "target", "")
        change = getattr(event, "change", "")
        if target == base_of(event.unit.db):
            after = None
        elif isinstance(change, str) and change:
            after = change
        else:
            return
    elif name == "UnitClosed" and getattr(event, "outcome", "") == "finished":
        after = None
    else:
        return
    tid = event.row.get("id")
    if not isinstance(tid, str) or not tid or not state.flagged(dict(event.row)):
        return
    _write(event.unit.db, tid, after)
