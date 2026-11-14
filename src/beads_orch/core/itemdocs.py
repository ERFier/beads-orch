"""Item files of the security docs split (ADR-0177): parse, render and check. Pure text.

A requirement file is `# REQ-<n>: <title>`, a list of header lines (`- Name: value`), a
`## Requirement` section of prose and a case section with one `- (<letter>) text` item per case.
Nothing here reads or writes a file; the caller passes text and gets text back.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

_REQUIREMENT_HEADING = "## Requirement"
_RISK_ID = re.compile(r"R-\d+")
_RISK_ROW = re.compile(r"^\|\s*\*\*(R-\d+)\*\*")
_CASE_LINE = re.compile(r"^- \(([a-z])\)\s*(.*)$")
_HEADER_LINE = re.compile(r"^- ([^:]+):\s*(.*)$")
_TICKET = r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-[A-Za-z0-9]+(?:\.\d+)*"
_VALUE_FORMATS = {
    "Class": re.compile(r"security|functional"),
    "Risks": re.compile(r"R-\d+(?:, R-\d+)*"),
    "Blocks release": re.compile(r"yes|no"),
    "Spec": re.compile(r"[A-Za-z0-9][\w.-]*(?:: \S.*)?"),
    "Moving": re.compile(_TICKET),
    "ADR": re.compile(r"ADR-\d+(?:, ADR-\d+)*"),
    "System requirement": re.compile(r"SREQ-\d+|none"),
}
_MOVED = frozenset({"spec", "merged", "obsolete"})


@dataclass(frozen=True)
class ItemKind:
    """One kind of item file: its id prefix, folder, single-file index and layout."""

    prefix: str
    folder: str
    single_file: str
    header_fields: tuple[str, ...]
    case_section: str
    required_fields: int = 3  # the first n header fields must be present


@dataclass(frozen=True)
class Item:
    """One parsed item file."""

    id: str
    title: str
    headers: tuple[tuple[str, str], ...]
    requirement: str
    cases: tuple[tuple[str, str], ...]

    def header(self, name: str) -> str | None:
        """The value of the first header called `name`, or None."""
        for key, value in self.headers:
            if key == name:
                return value
        return None


REQ = ItemKind(
    prefix="REQ-",
    folder="requirements",
    single_file="security-requirements.md",
    header_fields=(
        "Class",
        "Risks",
        "Blocks release",
        "Spec",
        "Moving",
        "ADR",
        "System requirement",
    ),
    case_section="Security test cases",
)


def parse_item(kind: ItemKind, text: str) -> Item:
    """Parse one item file; raise ValueError naming the problem on a malformed title or header."""
    lines = text.splitlines()
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is None:
        raise ValueError("empty file: expected a title line")
    title_re = re.compile(rf"^# ({re.escape(kind.prefix)}\d+): (\S.*)$")
    match = title_re.match(lines[first].rstrip())
    if not match:
        raise ValueError(
            f"malformed title line {lines[first]!r}: expected '# {kind.prefix}<n>: <title>'"
        )
    headers: list[tuple[str, str]] = []
    pos = first + 1
    while pos < len(lines) and not lines[pos].startswith("## "):
        line = lines[pos].rstrip()
        pos += 1
        if not line.strip():
            continue
        head = _HEADER_LINE.match(line)
        if not head or head.group(1) not in kind.header_fields:
            raise ValueError(f"malformed header line {line!r}: expected '- <Name>: <value>'")
        problem = _value_problem(head.group(1), head.group(2).strip())
        if problem:
            raise ValueError(f"malformed header line {line!r}: {problem}")
        headers.append((head.group(1), head.group(2).strip()))
    _check_header_order(kind, headers)
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in lines[pos:]:
        if line.startswith("## "):
            current = sections.setdefault(line[3:].strip(), [])
        elif current is not None:
            current.append(line)
    return Item(
        id=match.group(1),
        title=match.group(2).strip(),
        headers=tuple(headers),
        requirement=_join_paragraphs(sections.get(_REQUIREMENT_HEADING[3:], [])),
        cases=_parse_cases(sections.get(kind.case_section, [])),
    )


def _check_header_order(kind: ItemKind, headers: list[tuple[str, str]]) -> None:
    """Each required header once, optional ones at most once, all in the order of the kind."""
    order = {name: i for i, name in enumerate(kind.header_fields)}
    seen: set[str] = set()
    last = -1
    for name, _ in headers:
        if name in seen:
            raise ValueError(f"duplicate header '{name}'")
        if order[name] < last:
            raise ValueError(
                f"header '{name}' is out of order: expected {', '.join(kind.header_fields)}"
            )
        seen.add(name)
        last = order[name]
    for name in kind.header_fields[: kind.required_fields]:
        if name not in seen:
            raise ValueError(f"missing required header '{name}'")


def _value_problem(name: str, value: str) -> str | None:
    """Why `value` does not fit the format of header `name`, or None."""
    pattern = _VALUE_FORMATS.get(name)
    if pattern is None or pattern.fullmatch(value):
        return None
    return f"'{value}' is not a valid {name} value"


def _join_paragraphs(lines: list[str]) -> str:
    paragraphs: list[str] = []
    current: list[str] = []
    for line in lines:
        if line.strip():
            current.append(line.strip())
        elif current:
            paragraphs.append(" ".join(current))
            current = []
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


def _parse_cases(lines: list[str]) -> tuple[tuple[str, str], ...]:
    cases: list[list[str]] = []
    for line in lines:
        match = _CASE_LINE.match(line.rstrip())
        if match:
            cases.append([match.group(1), match.group(2).strip()])
        elif line.strip() and cases:
            cases[-1][1] = f"{cases[-1][1]} {line.strip()}".strip()
    return tuple((letter, body) for letter, body in cases)


def render_item(kind: ItemKind, item: Item) -> str:
    """Render an item file: the inverse of `parse_item`, each paragraph and case on one line."""
    out = [f"# {item.id}: {item.title}", ""]
    out += [f"- {name}: {value}" for name, value in item.headers]
    out += ["", _REQUIREMENT_HEADING, ""]
    for number, paragraph in enumerate(item.requirement.split("\n\n")):
        if number:
            out.append("")
        out.append(paragraph)
    out += ["", f"## {kind.case_section}", ""]
    for letter, body in item.cases:
        out.append(f"- ({letter}) {body}")
    return "\n".join(out) + "\n"


def _register_status(kind: ItemKind, register_lines: Iterable[str]) -> dict[str, set[str]]:
    row = re.compile(rf"^\|\s*({re.escape(kind.prefix)}\d+)\s*\|\s*([a-z]+)\b")
    status: dict[str, set[str]] = {}
    for line in register_lines:
        match = row.match(line)
        if match:
            status.setdefault(match.group(1), set()).add(match.group(2))
    return status


def check(
    kind: ItemKind,
    items: Mapping[str, Item],
    register_lines: Iterable[str],
    risk_register_text: str,
) -> list[str]:
    """Problems of the item files, each naming the file; `items` maps file name to Item."""
    status = _register_status(kind, register_lines)
    known_risks = {
        m.group(1) for line in risk_register_text.splitlines() if (m := _RISK_ROW.match(line))
    }
    problems: list[str] = []
    for name in sorted(items):
        item = items[name]
        if name != f"{item.id}.md":
            problems.append(f"{name}: file name differs from the title id {item.id}")
        for state in sorted(status.get(item.id, set()) & _MOVED):
            problems.append(f"{name}: {item.id} is '{state}' in the register and has no file")
        bad = [p for key, value in item.headers if (p := _value_problem(key, value.strip()))]
        problems += [f"{name}: {p}" for p in bad]
        item_class = item.header("Class")
        if item_class == "security":
            named = [r.strip() for r in (item.header("Risks") or "").split(",")]
            valid = [r for r in named if _RISK_ID.fullmatch(r)]
            if not any(risk in known_risks for risk in valid):
                problems.append(f"{name}: no risk of the Risks line has a row in the risk register")
        elif item_class == "functional":
            if not _VALUE_FORMATS["Moving"].fullmatch((item.header("Moving") or "").strip()):
                problems.append(f"{name}: functional requirement without a Moving ticket id")
        elif not bad:
            problems.append(f"{name}: Class must be 'security' or 'functional'")
    return problems
