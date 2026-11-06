"""The ranking record of a state dict as plain values, for tests that compare stored layouts."""

from __future__ import annotations

from typing import Any

from beads_orch.core.units import RankingRecord, RankOpen, ShownRanking
from beads_orch.store.ranking import ranking, thaw


def view(s: object) -> dict[str, Any]:
    """The record `ranking(s).ranking()` as the plain dict the layout tests compare against."""
    r = ranking(s if isinstance(s, dict) else {}).ranking()
    shown, open_ = r.shown, r.open
    return {
        "v": 1,
        "at": r.at,
        "db": r.db,
        "ticket": r.ticket,
        "requested_at": r.requested_at,
        "batches": thaw(r.batches),
        "housekeeping": thaw(r.housekeeping),
        "bug_batches": thaw(r.bug_batches),
        "triage": thaw(r.triage),
        "overlaps": thaw(r.overlaps),
        "bug_where": thaw(r.bug_where),
        "bug_origin": thaw(r.bug_origin),
        "where": thaw(r.where),
        "previous": thaw(r.previous) if r.previous is not None else None,
        "asked": list(r.asked),
        "pinned": list(r.pins),
        "applied": list(r.applied),
        "shown": {"ticket": shown.ticket, "at": shown.at, "keys": list(shown.keys)}
        if shown is not None
        else None,
        "open": {"db": open_.db, "id": open_.id, "since": open_.since, "trigger": open_.trigger}
        if open_ is not None
        else None,
        "done_seen": list(r.done_seen) if r.done_seen is not None else None,
    }


def record(e: dict[str, Any]) -> RankingRecord:
    """The record of a plain dict written in the layout of `view` (tests arrange entries so)."""
    shown, open_ = e.get("shown"), e.get("open")
    seen = e.get("done_seen")
    return RankingRecord(
        at=e.get("at"),
        db=e.get("db"),
        ticket=e.get("ticket"),
        requested_at=e.get("requested_at"),
        batches=tuple(e.get("batches", ())),
        housekeeping=tuple(e.get("housekeeping", ())),
        bug_batches=tuple(e.get("bug_batches", ())),
        triage=tuple(e.get("triage", ())),
        overlaps=tuple(e.get("overlaps", ())),
        bug_where=e.get("bug_where", {}),
        bug_origin=e.get("bug_origin", {}),
        where=e.get("where", {}),
        asked=tuple(e.get("asked", ())),
        pins=tuple(e.get("pinned", ())),
        applied=tuple(e.get("applied", ())),
        shown=ShownRanking(shown["ticket"], shown["at"], tuple(shown["keys"])) if shown else None,
        open=RankOpen(open_["db"], open_["id"], open_["since"], open_["trigger"])
        if open_
        else None,
        done_seen=tuple(seen) if seen is not None else None,
    )
