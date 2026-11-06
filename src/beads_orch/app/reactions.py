"""The reactions of ADR-0129: subscribers of the app event bus that act on domain events.

`release-trigger` is the only writer of release triggers (REQ-599); `journal` is the only
caller of `journal.append_pipeline` (REQ-602).
"""

from __future__ import annotations

from .. import journal as journal_log
from .. import state
from ..config import base_of
from ..core.events import Event
from ..core.units import UnitKind
from ..util import parse_time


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


def journal(event: Event) -> None:
    """Event-bus subscriber `journal`: one pipeline line per run step result (REQ-602)."""
    if event.NAME != "UnitTransitioned" or event.unit.kind not in (
        UnitKind.PIPELINE_RUN,
        UnitKind.RELEASE_RUN,
    ):
        return
    before = getattr(event, "before", "")
    after = getattr(event, "after", "")
    if (
        after in ("started", "released")
        or not isinstance(before, str)
        or not isinstance(after, str)
    ):
        return
    data = event.data
    start, end = parse_time(data.get("start")), parse_time(data.get("end"))
    command, code, label = data.get("command"), data.get("exit"), data.get("label")
    change = data.get("change")
    if start is None or end is None:
        return
    if not all(isinstance(x, str) or x is None for x in (command, change, label)):
        return
    if not (code is None or isinstance(code, int)):
        return
    kind = "pipeline"
    if label is None and event.unit.kind is UnitKind.RELEASE_RUN:
        kind = "release-pipeline"
    journal_log.append_pipeline(
        kind=kind,
        repo=event.unit.db,
        run=event.unit.key,
        change=change,  # type: ignore[arg-type]
        step=before if label is None else f"{before}:{label}",
        outcome=after,
        command=command,  # type: ignore[arg-type]
        exit=code,
        start=start,
        end=end,
        duration_s=(end - start).total_seconds(),
    )
