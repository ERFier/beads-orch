"""The orch candidates commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
from datetime import UTC, datetime

from ...adapters.beads.bd import (
    issue,
    labels,
)
from ...core import candidates as core_candidates
from ...core.units import RankingRecord, RankOpen
from ...platform.config import (
    C,
    all_dbs,
)
from ...store.ranking import ranking as ranking_repo
from ...store.ranking import thaw
from ...store.state import (
    load_state,
    log,
    save_state,
)
from .. import candidates


def _note_unranked(s: dict, ids: list[str]) -> None:
    """Say that a ranking is requested for open candidates no ranking holds (REQ-552)."""
    if candidates.rank_role_problem() is not None:
        return
    e = ranking_repo(s).ranking()
    held = {c for b in thaw(e.batches) for c in b["candidates"]}
    for i in dict.fromkeys(ids):
        if i not in held and i not in e.asked and _open_candidate(i):
            print(f"{i} is not in the ranking; orch requests a ranking at its next poll")


def _ranking_needs_human(o: RankOpen | None) -> bool:
    if o is None:
        return False
    try:
        return "needs-human" in labels(issue(o.db, o.id) or {})
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def _spent_pins(e: RankingRecord) -> list[tuple[str, str]]:
    """Pins outside the stored batches that Beads shows as used up, with the reason."""
    spent: list[tuple[str, str]] = []
    for cid in candidates.missing_pinned(e):
        found: list[dict] = []
        failed = False
        for db in all_dbs():
            try:
                i = issue(db, cid)
            except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
                failed = True  # a repo that does not hold the id fails like an unreadable one
                continue
            if isinstance(i, dict) and i:
                found.append(i)
        if failed and not found:
            continue  # nothing read anywhere: the pin is kept
        reason = candidates.pin_spent(cid, found)
        if reason is not None:
            spent.append((cid, reason))
    return spent


def _candidates_show(a) -> int:
    s = load_state()
    candidates.open_ticket(s)  # drops a closed ticket from the entry
    e = ranking_repo(s).ranking()
    lines = candidates.drop_pins(s, _spent_pins(e))
    with contextlib.redirect_stdout(sys.stderr) if a.json else contextlib.nullcontext():
        for line in lines:
            log(line)  # on stderr with --json, so stdout stays one JSON document
    if e.ticket is not None and candidates.settle_closed(s):
        save_state(s)  # housekeeping closes that are already done are not asked of the operator
        e = ranking_repo(s).ranking()
    elif lines:
        e = ranking_repo(s).ranking()
    marks = candidates._expedited(s)
    rs = candidates.rows(e, marks)
    autonomy = C.candidates["autonomy"]
    kw = {"autonomy": autonomy, "expedited": marks, "needs_human": _ranking_needs_human(e.open)}
    if a.json:
        print(json.dumps(candidates.render_json(e, rs, **kw), ensure_ascii=False))
    else:
        print("\n".join(candidates.render_table(e, rs, **kw)))
    if e.ticket is not None:
        candidates.put_ranking(s, e.shown_set(core_candidates.shown_binding(e, rs)))
        save_state(s)
    elif lines:
        save_state(s)
    return 0


def _candidates_rank() -> int:
    problem = candidates.rank_role_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    s = load_state()
    created, db, tid = candidates.request(
        s, "requested with orch candidates rank", datetime.now(UTC)
    )
    if not created:
        print(f"Ranking ticket {tid} ({db}) is already open; no second one created.")
        return 0
    save_state(s)
    print(
        f"Created ranking ticket {tid} ({db}). orch run dispatches it like any new ticket; "
        f"orch expedite {tid} runs it first."
    )
    return 0


def _open_candidate(x: str) -> bool:
    """True when x is an open candidate in any repo (read from Beads, never from the ranking)."""
    if not core_candidates.id_ok(x):
        return False
    for db in all_dbs():
        try:
            i = issue(db, x)
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
            continue
        if candidates.is_open_candidate(i, x):
            return True
    return False


def _candidates_pin(a) -> int:
    if a.clear == bool(a.names):  # both, or neither
        print(
            "orch candidates pin: give candidate ids or --clear, not both or neither",
            file=sys.stderr,
        )
        return 2
    s = load_state()
    pinned: list[str] = []
    if not a.clear:
        stored = {b["name"]: b["candidates"] for b in thaw(ranking_repo(s).ranking().batches)}
        for n in a.names:
            if _open_candidate(n):
                pinned.append(n)
            elif n in stored:  # deprecated alias: the batch's current candidates
                print(
                    f"orch candidates pin: pinning batch names is deprecated; pinning the "
                    f"candidates of {candidates._s(n, 40)} instead. Pin candidate ids.",
                    file=sys.stderr,
                )
                pinned += stored[n]
            else:
                print(
                    f"orch candidates pin: {candidates._s(n, 200)} is not an open candidate",
                    file=sys.stderr,
                )
                return 1
        pinned = list(dict.fromkeys(pinned))
    candidates.put_ranking(s, ranking_repo(s).ranking().pins_set(pinned))
    save_state(s)
    print("Pins cleared." if a.clear else "Pinned: " + ", ".join(pinned))
    _note_unranked(s, pinned)
    return 0


def _candidates_accept(a) -> int:
    items = a.items
    if "all" in items and items != ["all"]:
        print("orch candidates accept: all cannot be mixed with row numbers", file=sys.stderr)
        return 2
    if items != ["all"] and not all(i.isascii() and i.isdigit() for i in items):
        print("orch candidates accept: give row numbers or all", file=sys.stderr)
        return 2
    s = load_state()
    keys, refusal = candidates.accept_keys(
        ranking_repo(s).ranking(), C.candidates["autonomy"], items
    )
    if refusal:
        print(refusal, file=sys.stderr)
        return 1
    shown = ranking_repo(s).ranking().shown.keys  # type: ignore[union-attr]
    result = candidates.apply(s, keys, stale=items == ["all"], path="accept")
    bad = False
    for k, outcome in result:
        print(f"{shown.index(k) + 1}: {outcome}")
        bad = bad or outcome == "skipped" or outcome.startswith("failed")
    return 1 if bad else 0


def cmd_candidates(a) -> None:
    """Dispatch on a.action; main ignores return values, so a failure raises SystemExit."""
    action = a.action
    if action is None:
        code = _candidates_show(a)
    elif action == "rank":
        code = _candidates_rank()
    elif action == "pin":
        code = _candidates_pin(a)
    else:
        code = _candidates_accept(a)
    if code:
        raise SystemExit(code)
