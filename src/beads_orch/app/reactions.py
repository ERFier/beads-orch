"""The reactions of ADR-0129: subscribers of the app event bus that act on domain events.

`release-trigger` is the only writer of release triggers (REQ-599); `journal` is the only
caller of `journal.append_pipeline` (REQ-602); `notifications` is the only sender of
`change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` and `released`
(REQ-601); `follow-up` is the only writer of follow-up requests (REQ-603).
"""

from __future__ import annotations

from collections.abc import Mapping

from ..adapters.notify import event as notify_event
from ..adapters.notify import safe, ticket_text
from ..adapters.specs import repo_format
from ..core import text as core_text
from ..core.dispatch import check_change_name
from ..core.events import Event
from ..core.units import ReleaseTrigger, UnitKind
from ..platform import journal as journal_log
from ..platform import statelock
from ..platform.config import C, base_of, key
from ..platform.util import log, parse_time, utc_z
from ..store import state
from ..store.runs import runs
from . import archreview, debt


def _write(db: str, source: str, after: str | None) -> None:
    """Write the trigger into state.json; the pass's later `save_state` adopts it."""

    def apply(doc: dict) -> dict:
        runs(doc).add_trigger(ReleaseTrigger(db, source, after, ""), once=True)
        return doc

    statelock._rewrite_state(apply, "release-trigger")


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


def _lists_follow_up(db: str) -> bool:
    """Whether a change or release pipeline of `db` lists the `follow-up` step."""
    for table in (getattr(C, "pipelines", {}), getattr(C, "releases", {})):
        conf = table.get(db) if isinstance(table, dict) else None
        steps = conf.get("steps") if isinstance(conf, dict) else None
        if isinstance(steps, list) and "follow-up" in steps:
            return True
    return False


def _request(db: str, name: str, commit: str) -> None:
    """Write the request `<db>:<name>@<commit>` once; an existing one stays as it is."""
    k = f"{db}:{name}@{commit}"
    written = [False]

    def apply(doc: dict) -> dict:
        section = doc.get("follow_ups")
        if not isinstance(section, dict):
            section = doc["follow_ups"] = {}
        if k not in section:
            section[k] = {
                "db": db,
                "name": name,
                "change": f"{db}:openspec/changes/{name}",
                "commit": commit,
                "ticket": None,
                "due": False,
                "at": utc_z(),
            }
            written[0] = True
        return doc

    statelock._rewrite_state(apply, "follow-up")
    if written[0]:
        log(f"follow-up: {name} requested at {commit[:12]}")


def _mark_due(db: str, run: str, tag: str | None) -> None:
    """Mark every request of `db`, ticketed or not yet, as due for a release run's version.

    A request the pass is filing right now has no ticket on disk yet; it must not miss the mark.
    """

    def apply(doc: dict) -> dict:
        section = doc.get("follow_ups")
        for rec in section.values() if isinstance(section, dict) else ():
            if isinstance(rec, dict) and rec.get("db") == db:
                rec["due"] = True
                rec["run"] = run
                if tag:
                    rec["tag"] = tag
        return doc

    statelock._rewrite_state(apply, "follow-up")


def follow_up(event: Event) -> None:
    """Event-bus subscriber `follow-up`: requests of Workflow follow-ups (REQ-603, REQ-605).

    It writes only state.json; git and `bd` run in the pass (`pipeline.follow_ups`).
    """
    db = event.unit.db
    name = event.NAME
    if name == "UnitTransitioned":
        if getattr(event, "after", "") != "released" or event.unit.kind not in (
            UnitKind.PIPELINE_RUN,
            UnitKind.RELEASE_RUN,
        ):
            return
        tag = event.data.get("tag")
        version = event.data.get("version")
        if not isinstance(tag, str) and isinstance(version, str) and version:
            tag = f"v{version}"
        _mark_due(db, event.unit.key, tag if isinstance(tag, str) else None)
        return
    if name not in ("UnitMerged", "ChangeArchived") or event.unit.kind is not UnitKind.CHANGE:
        return
    commit = getattr(event, "commit", "")
    if getattr(event, "target", "") != base_of(db) or not (
        isinstance(commit, str) and core_text.OID_RE.fullmatch(commit)
    ):
        return
    if not _lists_follow_up(db):
        return
    try:
        if repo_format(db) == "speckit":
            return
    except Exception as ex:  # noqa: BLE001 - not knowing the format never loses the request
        log(f"follow-up: {name} format unknown: {type(ex).__name__}")
    try:
        check_change_name(event.unit.key)
    except ValueError:
        return  # not a change name: nothing to file, nothing to log
    _request(db, event.unit.key, commit)


def architecture_review(event: Event) -> None:
    """Event-bus subscriber `architecture-review`: count change merges and releases (REQ-697)."""
    try:
        unit = event.unit
        if event.NAME == "UnitMerged":
            if unit.kind is UnitKind.CHANGE and getattr(event, "target", "") == base_of(unit.db):
                archreview.record(unit.db, change=True)
            elif unit.kind is UnitKind.TICKET:
                archreview.file_candidates(unit.db, unit.key)
        elif event.NAME == "UnitTransitioned":
            if getattr(event, "after", "") == "released" and unit.kind in (
                UnitKind.PIPELINE_RUN,
                UnitKind.RELEASE_RUN,
            ):
                archreview.record(unit.db, request="release")
    except Exception as ex:  # noqa: BLE001 - a subscriber never stops the loop
        log(f"architecture-review: {type(ex).__name__}")


def debt_detectors(event: Event) -> None:
    """Event-bus subscriber `debt`: the `change-merge` debt detectors (REQ-714, REQ-719)."""
    if (
        event.NAME == "UnitMerged"
        and event.unit.kind is UnitKind.CHANGE
        and getattr(event, "target", "") == base_of(event.unit.db)
    ):
        debt.on_change_merged(event)
