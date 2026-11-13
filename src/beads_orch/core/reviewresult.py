"""The optional review result fields `checklist` and `late` (pure, untrusted input).

A reviewer may add `"checklist": [{"item": "...", "verdict": "ok" | "<finding id>"}]` and mark a
finding `"late": true` when it is new on code unchanged since the previous round. Both are
optional; an entry of the wrong shape is ignored and the rest still counts.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MAX_CHECKLIST = 200
_MAX_TEXT = 300


def checklist(res: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The valid `(item, verdict)` pairs of the result's checklist; unknown entries are ignored."""
    raw = res.get("checklist")
    if not isinstance(raw, list):
        return []
    out: list[tuple[str, str]] = []
    for entry in raw[:MAX_CHECKLIST]:
        if not isinstance(entry, Mapping):
            continue
        item, verdict = entry.get("item"), entry.get("verdict")
        if isinstance(item, str) and isinstance(verdict, str) and item and verdict:
            out.append((item[:_MAX_TEXT], verdict[:_MAX_TEXT]))
    return out


def finding_counts(res: object) -> tuple[int, int] | None:
    """`(findings, late findings)` of a valid review result, None for any other result.

    A result with a status but without a `findings` list (an approval) counts as `(0, 0)`.
    """
    if not isinstance(res, Mapping) or res.get("status") not in ("approved", "changes_requested"):
        return None
    raw = res.get("findings")
    if not isinstance(raw, list):
        return 0, 0
    late = sum(1 for f in raw if isinstance(f, Mapping) and f.get("late") is True)
    return len(raw), late


def review_rows(lines: list[dict]) -> list[dict]:
    """One row per tool of the review runs that reported findings: runs, findings, late ones."""
    acc: dict[str, dict] = {}
    for ln in lines:
        found, late = ln.get("findings"), ln.get("late_findings")
        tool = ln.get("tool")
        if ln.get("type") != "agent" or not isinstance(tool, str):
            continue
        if not all(
            isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (found, late)
        ):
            continue
        r = acc.setdefault(tool, {"tool": tool, "runs": 0, "findings": 0, "late": 0})
        r["runs"] += 1
        r["findings"] += found
        r["late"] += late
    return sorted(acc.values(), key=lambda r: r["tool"])
