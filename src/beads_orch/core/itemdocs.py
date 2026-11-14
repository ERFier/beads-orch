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
_WIDTH = 100
_CASE_INDENT = "      "
_LINK_SCAN_FACTOR = 20  # char steps of link scanning allowed per text char (keeps it linear)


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


def _backtick_run(text: str, pos: int) -> int:
    end = pos
    while end < len(text) and text[end] == "`":
        end += 1
    return end


def _mask(text: str) -> str:
    """`text` with code spans and backslash-escaped characters replaced by "x" (same length).

    A run of n backticks opens a span that closes at the next run of exactly n; one pass from
    the right records, per run length, the start of the next run of that length.
    """
    runs: list[tuple[int, int]] = []
    pos = 0
    while pos < len(text):
        if text[pos] == "`":
            end = _backtick_run(text, pos)
            runs.append((pos, end))
            pos = end
        else:
            pos += 1
    nxt: list[int | None] = [None] * len(runs)
    latest: dict[int, int] = {}
    for index in range(len(runs) - 1, -1, -1):
        length = runs[index][1] - runs[index][0]
        nxt[index] = latest.get(length)
        latest[length] = index
    starts = {start: index for index, (start, _) in enumerate(runs)}
    out = list(text)
    pos = 0
    while pos < len(text):
        char = text[pos]
        if char == "`":
            index = starts[pos]
            closer = nxt[index]
            if closer is None:
                pos = runs[index][1]
            else:
                end = runs[closer][1]
                out[pos:end] = "x" * (end - pos)
                pos = end
        elif char == "\\" and pos + 1 < len(text) and text[pos + 1] != " ":
            out[pos : pos + 2] = "xx"
            pos += 2
        else:
            pos += 1
    return "".join(out)


def _label_closers(masked: str) -> dict[int, int]:
    """For each `[` of the masked text its balanced `]`, if any."""
    stack: list[int] = []
    closers: dict[int, int] = {}
    for pos, char in enumerate(masked):
        if char == "[":
            stack.append(pos)
        elif char == "]" and stack:
            closers[stack.pop()] = pos
    return closers


def _destination_end(masked: str, pos: int, budget: list[int]) -> int | None:
    """End of the parenthesised part of a link whose `(` is at `pos`, or None."""
    depth = 1
    cur = pos + 1
    if cur < len(masked) and masked[cur] == "<":
        close = masked.find(">", cur)
        budget[0] -= (close if close >= 0 else len(masked)) - cur
        if close >= 0:
            cur = close + 1
    while cur < len(masked):
        budget[0] -= 1
        if budget[0] < 0:
            return None
        char = masked[cur]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return cur + 1
        elif char in "\"'" and masked[cur - 1] == " ":
            close = masked.find(char, cur + 1)
            if close < 0:
                budget[0] -= len(masked) - cur
                return None
            budget[0] -= close - cur
            cur = close
        cur += 1
    return None


def _break_points(text: str) -> list[int]:
    """Indexes of the single spaces where `text` may be broken (rules 2 to 4 of ADR-0177)."""
    masked = _mask(text)
    closers = _label_closers(masked)
    budget = [_LINK_SCAN_FACTOR * len(text) + 1000]
    points: list[int] = []
    pos = 0
    while pos < len(text):
        char = masked[pos]
        if char == "[" and pos in closers:
            close = closers[pos]
            if close + 1 < len(masked) and masked[close + 1] == "(":
                end = _destination_end(masked, close + 1, budget)
                if end is not None:
                    pos = end
                    continue
        elif char == " " and 0 < pos < len(text) - 1:
            if not masked[pos - 1].isspace() and not masked[pos + 1].isspace():
                points.append(pos)
        pos += 1
    return points


def _spans_of_text(text: str) -> list[str]:
    """`text` cut at its break points; the pieces joined by one space give `text` back."""
    cuts = [-1, *_break_points(text), len(text)]
    return [text[cuts[i] + 1 : cuts[i + 1]] for i in range(len(cuts) - 1)]


def _is_heading_start(piece: str) -> bool:
    """A line starting with this piece would read back as a `## ` heading."""
    return piece == "##" or piece.startswith("## ")


def _wrap(text: str, first: str = "", rest: str = "") -> list[str]:
    """Lay `text` out in lines of at most 100 characters, as far as unbreakable pieces allow."""
    lines: list[str] = []
    line = first
    fresh = True  # nothing but the prefix on `line`
    for piece in _spans_of_text(text):
        if fresh:
            line += piece
            fresh = False
        elif len(line) + 1 + len(piece) <= _WIDTH or (not rest and _is_heading_start(piece)):
            line += " " + piece
        else:
            lines.append(line)
            line = rest + piece
    lines.append(line)
    return lines


def _check_domain(item: Item) -> None:
    """Raise ValueError unless every paragraph and case text can be wrapped and parsed back."""
    for number, paragraph in enumerate(item.requirement.split("\n\n"), start=1):
        _check_text(item.id, f"requirement paragraph {number}", paragraph)
        if paragraph.startswith("## "):
            raise ValueError(f"{item.id}: requirement paragraph {number} starts with '## '")
    for letter, body in item.cases:
        _check_text(item.id, f"case ({letter})", body)


def _check_text(item_id: str, what: str, text: str) -> None:
    if not text:
        raise ValueError(f"{item_id}: {what} is empty")
    if len(text.splitlines()) != 1 or any(
        char in text for char in "\n\r\t\v\f\x1c\x1d\x1e\x85\u2028\u2029"
    ):
        raise ValueError(f"{item_id}: {what} contains a line break or tab")
    if text != text.strip():
        raise ValueError(f"{item_id}: {what} starts or ends with a space")


def render_item(kind: ItemKind, item: Item) -> str:
    """Render an item file, the inverse of `parse_item`; prose wraps at 100 characters.

    Raises ValueError for an item whose text `parse_item` could not read back unchanged.
    """
    _check_domain(item)
    out = [f"# {item.id}: {item.title}", ""]
    out += [f"- {name}: {value}" for name, value in item.headers]
    out += ["", _REQUIREMENT_HEADING, ""]
    for number, paragraph in enumerate(item.requirement.split("\n\n")):
        if number:
            out.append("")
        out += _wrap(paragraph)
    out += ["", f"## {kind.case_section}", ""]
    for letter, body in item.cases:
        out += _wrap(body, f"- ({letter}) ", _CASE_INDENT)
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
