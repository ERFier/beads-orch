"""Count flaky reruns and render their fixed fix-ticket text."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from . import journal, util
from .beads import bd_create, ensure_ticket, key_part
from .config import C, all_dbs, key
from .hooks import Feature, register_feature
from .notify import event as notify_event
from .notify import ticket_text as notify_text

_PARAMETER = re.compile(r"\[[^\[\]]*\]$")


def group(test_id: str) -> str:
    """Remove one trailing parameter part from a test id."""
    return _PARAMETER.sub("", test_id)


def counts(
    lines: Iterable[object],
    db: str,
    now: datetime,
    window_days: int,
    recorded: Mapping[str, datetime],
) -> dict[str, list[dict]]:
    """Return each group's qualifying journal lines, newest first."""
    cutoff = now - timedelta(days=window_days)
    found: dict[str, list[tuple[datetime, dict]]] = {}
    for line in lines:
        if (
            not isinstance(line, dict)
            or line.get("type") != "gate"
            or line.get("repo") != db
            or line.get("stage") != "rerun"
            or line.get("flaky") is not True
        ):
            continue
        tests = line.get("flaky_tests")
        if not isinstance(tests, list) or not tests or not all(isinstance(t, str) for t in tests):
            continue
        raw_start = line.get("start")
        if not isinstance(raw_start, str):
            continue
        try:
            # parse_time normalizes naive stored times; journal input must already be aware.
            if datetime.fromisoformat(raw_start.strip()).tzinfo is None:
                continue
        except ValueError:
            continue
        start = util.parse_time(raw_start)
        if start is None or not cutoff < start <= now:
            continue
        for test in {group(t) for t in tests}:
            filed = recorded.get(test)
            if filed is None or start > filed:
                found.setdefault(test, []).append((start, line))
    return {
        test: [line for _, line in sorted(entries, key=lambda entry: entry[0], reverse=True)]
        for test, entries in found.items()
    }


def title(group: str) -> str:
    """Render the bounded fix-ticket title."""
    return f"Fix flaky test {group[:120]}"


def ticket_text(
    db: str, group: str, lines: Sequence[dict], threshold: int, window_days: int
) -> str:
    """Render fixed instructions with journal evidence quoted only as JSON."""
    cases = sorted(
        {
            test
            for line in lines
            for test in line.get("flaky_tests", [])
            if isinstance(test, str) and _PARAMETER.sub("", test) == group
        }
    )[:10]
    newest = sorted(
        lines,
        key=lambda line: util.parse_time(line.get("start")) or datetime.min.replace(tzinfo=UTC),
        reverse=True,
    )[:10]
    flakes = [
        {
            "ticket": line.get("ticket"),
            "start": line.get("start"),
            "stage": line.get("rerun_of"),
            "command": line.get("command"),
        }
        for line in newest
    ]
    evidence = json.dumps(
        {"group": group, "cases": cases, "flakes": flakes},
        ensure_ascii=True,
        indent=1,
        sort_keys=True,
    )
    return (
        "## Flaky test\n\n"
        f"Repo {json.dumps(db, ensure_ascii=True)} has {len(lines)} flaky reruns of this test "
        f"against a threshold of {threshold} within a window of {window_days} days. "
        "Find the cause in the test or the code and fix it. Reproduce the flake before and "
        "after the fix (for example run the test repeatedly or under load, as the gate does). "
        "Never skip, mark expected-to-fail, delete or weaken the test. "
        "Report the cause and how the fix was checked.\n\n"
        f"```json\n{evidence}\n```\n"
    )


MAX_PER_CHECK = 3
_seen: tuple | None = None


def _recorded(s: dict, db: str, cutoff: datetime) -> dict[str, datetime]:
    """Read the state of one repo: the filing times in the window per group.

    A malformed entry is logged and counts as absent; entries before the window are dropped
    from the state.
    """
    state = s.get("flaky_debt")
    if not isinstance(state, dict):
        state = s["flaky_debt"] = {}
    entries = state.get(db)
    if entries is None:
        return {}
    if not isinstance(entries, dict):
        util.log(f"{db}: flaky debt state ignored for {db} (malformed)")
        state[db] = {}
        return {}
    times: dict[str, datetime] = {}
    for grp in list(entries):
        entry = entries[grp]
        filed = None
        if isinstance(entry, dict) and isinstance(entry.get("ticket"), str):
            raw = entry.get("filed")
            try:
                if isinstance(raw, str) and datetime.fromisoformat(raw.strip()).tzinfo is not None:
                    filed = util.parse_time(raw)
            except ValueError:
                filed = None
        if filed is None:
            util.log(f"{db}: flaky debt state ignored for {str(grp)[:120]} (malformed)")
            del entries[grp]
            continue
        if filed < cutoff:
            del entries[grp]
            continue
        times[grp] = filed
    return times


def _check_one(s: dict, db: str, lines: list[dict], now: datetime) -> bool:
    """File the tickets of one repo; False when the cap held a group back."""
    cfg = C.repos[db]
    threshold = cfg["flaky_debt_threshold"]
    days = cfg.get("flaky_debt_window_days", 7)
    role = cfg.get("flaky_debt_role", "impl-complex")
    times = _recorded(s, db, now - timedelta(days=days))
    found = counts(lines, db, now, days, times)
    due = sorted(
        ((grp, rows) for grp, rows in found.items() if len(rows) >= threshold),
        key=lambda item: (-len(item[1]), item[0]),
    )
    entries = s["flaky_debt"].setdefault(db, {})
    new = 0
    for grp, rows in due:
        if new >= MAX_PER_CHECK:
            return False
        head = title(grp)
        made: list[str] = []

        def make(*args: Any, _made: list[str] = made, **kwargs: Any) -> str:
            tid = bd_create(*args, **kwargs)
            _made.append(tid)
            return tid

        tid = ensure_ticket(
            db,
            f"flaky-debt:{db}:{key_part(grp)}",
            head,
            ticket_text(db, grp, rows, threshold, days),
            ["flaky-debt", f"role:{role}"],
            1,
            None,
            "bug",
            create=make,
            closed_ok=False,
        )
        entries[grp] = {"ticket": tid, "filed": util.utc_z(now)}
        if not made:
            continue
        new += 1
        util.log(f"{db}: filed {tid} (flaky test {grp[:120]}: {len(rows)} flakes in {days} days)")
        notify_event("flaky-debt", notify_text(db, tid, head), db=db, subject=key(db, tid))
    return True


def check(s: dict) -> None:
    """The flaky-debt check (ADR-0113); never raises."""
    global _seen
    try:
        dbs = [db for db in all_dbs() if C.repos[db].get("flaky_debt_threshold") is not None]
        if not dbs or not journal.enabled():
            return
        try:
            st = journal.path().stat()
            sig = (st.st_size, st.st_mtime_ns, C._mtime_ns)
        except OSError:
            sig = (-1, -1, C._mtime_ns)
        if sig == _seen:
            return
        lines = journal.read()
        now = journal.now()
    except Exception as ex:  # noqa: BLE001 - the check never stops the loop
        util.log(f"flaky debt check failed: {type(ex).__name__}: {str(ex)[:200]}")
        return
    complete = True
    for db in dbs:
        try:
            complete = _check_one(s, db, lines, now) and complete
        except Exception as ex:  # noqa: BLE001 - the check never stops the loop
            complete = False
            util.log(f"{db}: flaky debt check failed: {type(ex).__name__}: {str(ex)[:200]}")
    if complete:
        _seen = sig


register_feature(
    Feature(
        "flaky-debt",
        since="0.51.0",
        keys=("repos.*.flaky_debt_threshold",),
        docs="docs/guide/how/flaky-debt.md, docs/reference/configuration.md",
        summary="a test that keeps passing only on its gate rerun files one ticket to fix it",
        default_on=False,
        tunes=("repos.*.flaky_debt_window_days", "repos.*.flaky_debt_role"),
    ),
    module=__name__,
)
