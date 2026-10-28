"""The label scanner behind the docs label check (ADR-0058 Decision 8).

It reads Python source with `ast` and fails closed: every position that may hold a label and
that it cannot resolve is an error unless the caller's `known_sites` names the function.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LABEL_COLUMNS = ["Label", "Meaning", "Set by", "Read by", "Human may set", "Human may remove"]


ORCH_FREE = {"human", "config"}


@dataclass
class Scan:
    labels: dict[str, str] = field(default_factory=dict)  # label or prefix -> "module:line"
    deps: dict[str, str] = field(default_factory=dict)  # dependency type -> "module:line"
    unresolved: list[tuple[str, str, int, str]] = field(default_factory=list)
    used_sites: set[tuple[str, str]] = field(default_factory=set)

    def errors(self) -> list[str]:
        return [f"{m}:{n}: cannot resolve labels of {c}" for m, _, n, c in self.unresolved]


def parse_tables(text: str) -> dict[str, tuple[list[str], list[list[str]]]]:
    """The pipe tables of a page by the heading above them: (header cells, body rows)."""
    tables: dict[str, tuple[list[str], list[list[str]]]] = {}
    heading = ""
    rows: list[list[str]] = []

    def close() -> None:
        if rows:
            tables[heading] = (rows[0], rows[2:])
        rows.clear()

    for line in text.splitlines():
        if line.startswith("#"):
            close()
            heading = line.lstrip("#").strip()
        elif line.startswith("|"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
        else:
            close()
    close()
    return tables


def spans(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def entry(span: str) -> str:
    """`role:<name>` is the prefix `role:`; any other span is itself."""
    return span.split("<", 1)[0] if "<" in span else span


def matches(row: str, found: str) -> bool:
    """A prefix entry on either side stands for every label that starts with it."""
    if row.endswith(":"):
        return found.startswith(row)
    if found.endswith(":"):
        return row.startswith(found)
    return row == found


def _human_or_config_only(set_by: str) -> bool:
    """Set by names, outside parentheses, only human, config and connectives, and one of them."""
    words = set(re.findall(r"[a-z]+", re.sub(r"\([^)]*\)", "", set_by).lower()))
    return bool(words & ORCH_FREE) and words <= ORCH_FREE | {"and", "or"}


def check_page(scan: Scan, text: str) -> list[str]:
    """What is missing on the page for the code, and what the page says that the code does not."""
    tables = parse_tables(text)
    errors = scan.errors()
    rows = tables.get("Labels", ([], []))[1]
    row_entries = [(entry(c), c, r) for r in rows for c in spans(r[0])]
    for label, where in sorted(scan.labels.items()):
        # A found prefix needs its own `prefix:<...>` row; a concrete row never stands for it.
        covered = any(
            e == label if label.endswith(":") else matches(e, label) for e, _, _ in row_entries
        )
        if not covered:
            errors.append(f"{where}: label {label} has no row in the label table")
    for e, c, r in row_entries:
        if any(matches(e, label) for label in scan.labels):
            continue
        if not _human_or_config_only(r[2] if len(r) > 2 else ""):
            errors.append(f"label table row `{c}` is not found in the code")
    dep_rows = tables.get("Dependency types", ([], []))[1]
    dep_spans = {c for r in dep_rows for c in spans(r[0])}
    for dep, where in sorted(scan.deps.items()):
        if dep not in dep_spans:
            errors.append(f"{where}: dependency type {dep} has no row in the dependency table")
    return errors
