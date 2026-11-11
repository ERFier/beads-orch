"""Count flaky reruns and render their fixed fix-ticket text."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta

from ..platform import util
from ..platform.hooks import Feature, register_feature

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
