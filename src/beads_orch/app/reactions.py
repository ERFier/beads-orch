"""The reactions of ADR-0129: subscribers of the app event bus that act on domain events.

`release-trigger` is the only writer of release triggers (REQ-599); `journal` is the only
caller of `journal.append_pipeline` (REQ-602); `notifications` is the only sender of
`change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` and `released`
(REQ-601).
"""

from __future__ import annotations

from collections.abc import Mapping

from .. import journal as journal_log
from .. import state
from ..config import base_of, key
from ..core.events import Event
from ..core.units import UnitKind
from ..notify import event as notify_event
from ..notify import safe, ticket_text
from ..util import log, parse_time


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
    if not (code is None or type(code) is int):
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


def _change_text(data: Mapping[str, object]) -> str:
    """The change a run works on, for a notification text; empty when it has none."""
    name = data.get("name")
    return f"change {safe(name, 100)}" if name else ""


def _notification(event: Event) -> tuple[str, str, str, str] | None:
    """(event name, prefix-less text, prefix, subject key) of today's texts, or None."""
    data = event.data
    unit = event.unit
    prefix = "release" if unit.kind is UnitKind.RELEASE_RUN else "pipeline"
    if unit.kind is UnitKind.CHANGE and event.NAME == "UnitMerged":
        tid = event.row.get("id")
        if not isinstance(tid, str) or not tid:
            return None
        title = event.row.get("title")
        text = (
            f"change {safe(getattr(event, 'source', ''), 100)} merged into "
            f"{safe(getattr(event, 'target', ''), 100)}: "
            f"{ticket_text(unit.db, tid, title if isinstance(title, str) else None)}"
        )
        return "change-merged", text, "change", key(unit.db, tid)
    if unit.kind not in (UnitKind.PIPELINE_RUN, UnitKind.RELEASE_RUN):
        return None
    change = _change_text(data)
    suffix = f", {change}" if change else ""
    if event.NAME == "UnitClosed":
        if getattr(event, "outcome", "") != "finished":
            return None
        return "pipeline-finished", f"run {unit.key} finished{suffix}", prefix, unit.db
    if event.NAME != "UnitTransitioned":
        return None
    after = getattr(event, "after", "")
    if after == "started":
        return "pipeline-started", str(data.get("message") or ""), prefix, unit.db
    if after == "released":
        text = f"released v{safe(data.get('version'), 100)}, tag {safe(data.get('tag'), 100)}" + (
            f", {data.get('changes')}" if data.get("changes") else ""
        )
        return "released", text, prefix, unit.db
    if after == "done" and data.get("label") is None:
        msg = data.get("message")
        text = (
            f"{safe(getattr(event, 'before', ''), 100)} done"
            + suffix
            + (f": {safe(msg, 300)}" if msg else "")
        )
        return "pipeline-step", text, prefix, unit.db
    return None


def notifications(event: Event) -> None:
    """Event-bus subscriber `notifications`: merge and run notifications (REQ-601)."""
    found = _notification(event)
    if found is None:
        return
    name, text, prefix, subject = found
    db = event.unit.db
    try:
        if name == "change-merged":
            notify_event(name, text, db=db, subject=subject)
        else:
            notify_event(name, f"{prefix} {safe(db, 100)}: {text}", db=db, subject=subject)
    except Exception as ex:  # noqa: BLE001 - a failed notification never stops the loop
        log(f"{prefix} {db}: notification failed: {type(ex).__name__}")
