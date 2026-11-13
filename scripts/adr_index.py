#!/usr/bin/env python3
"""The ADR index and the generated status lines of docs/adr (ADR-0174 Decision 4).

Developer tool, not part of the package. Sources:

- `docs/adr/NNNN-*.md`: the ADRs. From ADR-0174 on, each names what it changes in the header lines
  `Amends: ADR-0046 D2, D3; ADR-0081` and `Supersedes: ADR-0073` (`none` when nothing changes).
- `docs/adr/links.toml`: the links of the ADRs written before that format, recorded by the review
  of 2026-11-12, the places where the code deliberately differs from an ADR (`code_differs`),
  and the old flat module names with their current paths.

Outputs: `docs/adr/index.md`, and in every ADR that a later one changed one generated line after
its status paragraph. `python scripts/adr_index.py` rewrites both; `--check` only reports
differences (exit 1). Accepted ADRs are never edited otherwise.
"""

from __future__ import annotations

import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADR_DIR = ROOT / "docs" / "adr"
LINKS = ADR_DIR / "links.toml"
INDEX = ADR_DIR / "index.md"
SOURCE = ROOT / "src" / "beads_orch"
FORMAT_FROM = 174  # ADR-0174: the first ADR with Amends:/Supersedes: lines
MARK = "> **Status today** (generated from later ADRs, see the [ADR index](index.md)):"
KINDS = ("amends", "supersedes")
_FILE = re.compile(r"^(\d{4})-[a-z0-9-]+\.md$")
_DECISION = re.compile(r"^D\d+$")


@dataclass
class Link:
    target: str  # the ADR that is changed
    by: str  # the later ADR that changes it
    kind: str  # amends | supersedes
    decisions: list[str]
    note: str = ""


@dataclass
class Adr:
    number: str
    path: Path
    title: str
    text: str
    withdrawn: str = ""
    in_place: list[str] = field(default_factory=list)
    code_differs: list[str] = field(default_factory=list)


def load_adrs(adr_dir: Path = ADR_DIR) -> dict[str, Adr]:
    adrs: dict[str, Adr] = {}
    for path in sorted(adr_dir.glob("*.md")):
        m = _FILE.match(path.name)
        if not m:
            continue
        text = path.read_text(encoding="utf-8")
        first = text.splitlines()[0] if text else ""
        title = re.sub(r"^#\s*ADR-\d{4}:\s*", "", first).strip()
        adrs[m.group(1)] = Adr(m.group(1), path, title, text)
    return adrs


def header_lines(text: str) -> dict[str, str]:
    """`Amends:`/`Supersedes:` lines above the first `## ` heading."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("## "):
            break
        for key in ("Amends", "Supersedes"):
            if line.startswith(f"{key}:"):
                out[key.lower()] = line.split(":", 1)[1].strip()
    return out


def parse_refs(value: str) -> list[tuple[str, list[str]]]:
    """`ADR-0046 D2, D3; ADR-0081` -> [("0046", ["D2", "D3"]), ("0081", [])]; `none` -> []."""
    if value.strip().lower() in ("", "none"):
        return []
    refs: list[tuple[str, list[str]]] = []
    for token in re.split(r"[,;]\s*", value.strip().rstrip(".")):
        words = token.split()
        if not words:
            continue
        m = re.fullmatch(r"\[?ADR-(\d{4})\]?(?:\([^)]*\))?", words[0])
        if m:
            refs.append((m.group(1), [w for w in words[1:] if _DECISION.match(w)]))
        elif _DECISION.match(words[0]) and refs:
            refs[-1][1].extend(w for w in words if _DECISION.match(w))
        else:
            raise ValueError(f"cannot read {token!r} in {value!r}")
    return refs


def load_links(adrs: dict[str, Adr], links_file: Path = LINKS) -> tuple[list[Link], dict[str, str]]:
    data = tomllib.loads(links_file.read_text(encoding="utf-8"))
    links: list[Link] = []
    for entry in data.get("adr", []):
        number = entry["id"]
        if number in adrs:
            adrs[number].withdrawn = entry.get("withdrawn", "")
            adrs[number].in_place = list(entry.get("in_place", []))
            adrs[number].code_differs = list(entry.get("code_differs", []))
        for raw in entry.get("links", []):
            links.append(
                Link(
                    number,
                    raw["by"],
                    raw["kind"],
                    list(raw.get("decisions", [])),
                    raw.get("note", ""),
                )
            )
    for number, adr in adrs.items():
        if int(number) < FORMAT_FROM:
            continue
        head = header_lines(adr.text)
        for kind, key in (("amends", "amends"), ("supersedes", "supersedes")):
            for target, decisions in parse_refs(head.get(key, "")):
                links.append(Link(target, number, kind, decisions))
    return links, dict(data.get("modules", {}))


def problems(adrs: dict[str, Adr], links: list[Link], modules: dict[str, str]) -> list[str]:
    out: list[str] = []
    for number, adr in adrs.items():
        if int(number) >= FORMAT_FROM:
            head = header_lines(adr.text)
            for key in ("amends", "supersedes"):
                if key not in head:
                    out.append(f"ADR-{number}: no `{key.capitalize()}:` line (ADR-0174 Decision 3)")
    seen: set[tuple[str, str, str]] = set()
    for link in links:
        where = f"ADR-{link.by} -> ADR-{link.target}"
        if link.target not in adrs:
            out.append(f"{where}: ADR-{link.target} does not exist")
        if link.by not in adrs:
            out.append(f"{where}: ADR-{link.by} does not exist")
        if link.by <= link.target:
            out.append(f"{where}: only a later ADR can change an earlier one")
        if link.kind not in KINDS:
            out.append(f"{where}: kind {link.kind!r} is not one of {KINDS}")
        bad = [d for d in link.decisions if not _DECISION.match(d)]
        if bad:
            out.append(f"{where}: decisions {bad} are not D<n>")
        key = (link.target, link.by, link.kind)
        if key in seen:
            out.append(f"{where}: {link.kind} listed twice")
        seen.add(key)
    for old, targets in modules.items():
        for target in (t.strip() for t in targets.split(",")):
            if not (SOURCE / target.rstrip("/")).exists():
                out.append(f"modules: {old} -> {target} does not exist under src/beads_orch")
    return out


def _ref(number: str, adrs: dict[str, Adr]) -> str:
    adr = adrs.get(number)
    return f"[ADR-{number}]({adr.path.name})" if adr else f"ADR-{number}"


def _change(link: Link, adrs: dict[str, Adr]) -> str:
    what = f" ({', '.join(link.decisions)})" if link.decisions else ""
    note = f": {link.note}" if link.note else ""
    return f"{_ref(link.by, adrs)}{what}{note}"


def status_of(adr: Adr, links: list[Link]) -> str:
    if adr.withdrawn:
        return "Withdrawn"
    mine = [link for link in links if link.target == adr.number]
    if any(link.kind == "supersedes" for link in mine):
        return "Superseded"
    if mine:
        return "Amended"
    return "Accepted"


def status_line(adr: Adr, links: list[Link], adrs: dict[str, Adr]) -> str:
    """The generated line of `adr`, or "" when nothing changed it."""
    mine = sorted((x for x in links if x.target == adr.number), key=lambda x: (x.by, x.kind))
    parts: list[str] = []
    if adr.withdrawn:
        parts.append(f"Withdrawn: {adr.withdrawn}.")
    sup = [x for x in mine if x.kind == "supersedes"]
    amd = [x for x in mine if x.kind == "amends"]
    if sup:
        parts.append("Superseded by " + "; ".join(_change(x, adrs) for x in sup) + ".")
    if amd:
        parts.append("Amended by " + "; ".join(_change(x, adrs) for x in amd) + ".")
    if adr.in_place:
        parts.append("Edited in place: " + "; ".join(adr.in_place) + ".")
    if adr.code_differs:
        parts.append("Code differs, the code stands: " + "; ".join(adr.code_differs) + ".")
    return f"{MARK} {' '.join(parts)}" if parts else ""


def with_status(text: str, line: str) -> str:
    """`text` with its generated line replaced, added after the status paragraph, or removed."""
    cleaned = text.split("\n")
    old = next((i for i, x in enumerate(cleaned) if x.startswith(MARK)), None)
    if old is not None:  # remove the generated line and the blank line inserted before it
        del cleaned[old - 1 if old and cleaned[old - 1] == "" else old : old + 1]
    if not line:
        return "\n".join(cleaned)
    start = next((i for i, x in enumerate(cleaned) if x.startswith("Status:")), None)
    if start is None:
        start = 0
    end = start
    while end + 1 < len(cleaned) and cleaned[end + 1].strip():
        end += 1
    return "\n".join([*cleaned[: end + 1], "", line, *cleaned[end + 1 :]])


def index_markdown(
    adrs: dict[str, Adr],
    links: list[Link],
    modules: dict[str, str],
    only: set[str] | None = None,
) -> str:
    """The index; `only` limits the rows to these ADRs (the check of an index that a newer
    ADR is not in yet)."""
    counts: dict[str, int] = {}
    rows = []
    listed = {n: a for n, a in adrs.items() if only is None or n in only}
    for number, adr in sorted(listed.items()):
        status = status_of(adr, links)
        counts[status] = counts.get(status, 0) + 1
        mine = sorted((x for x in links if x.target == number), key=lambda x: (x.by, x.kind))
        changed = "<br>".join(
            ("superseded by " if x.kind == "supersedes" else "") + _change(x, adrs) for x in mine
        )
        if adr.withdrawn:
            changed = (f"{adr.withdrawn}<br>" + changed) if changed else adr.withdrawn
        title = adr.title.replace("|", "\\|")
        rows.append(
            f"| [{number}]({adr.path.name}) | {title} | {status} | {changed.replace('|', '/')} |"
        )
    summary = ", ".join(f"{counts[k]} {k.lower()}" for k in sorted(counts))
    out = [
        "# ADR index",
        "",
        "Generated by `python scripts/adr_index.py` from the ADRs and `links.toml`;",
        "do not edit by hand.",
        "",
        "An ADR is **Amended** when a later ADR changes some of its decisions, **Superseded**",
        "when a later ADR replaces it, **Withdrawn** when it records no decision that holds",
        "today. The decision in force is the latest one; read an amended ADR together with the",
        "ADRs that change it. Since [ADR-0174](0174-adr-threshold.md) every ADR names what it",
        "changes in its `Amends:` and `Supersedes:` lines; the links of older ADRs come from",
        "the review of 2026-11-12.",
        "",
        f"{len(listed)} ADRs: {summary}.",
        "",
        "| ADR | Title | Status | Changed by |",
        "| --- | --- | --- | --- |",
        *rows,
        "",
        "## Module names in older ADRs",
        "",
        "Before [ADR-0168](0168-legacy-dissolution.md) the package was flat. Older ADRs name those",
        "modules; this is where their code is now (a list means the module was split).",
        "",
        "| Old module | Now in `src/beads_orch/` |",
        "| --- | --- |",
        *(
            f"| `{old}` | {', '.join(f'`{t.strip()}`' for t in new.split(','))} |"
            for old, new in sorted(modules.items())
        ),
        "",
    ]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    check = "--check" in argv
    adrs = load_adrs()
    links, modules = load_links(adrs)
    found = problems(adrs, links, modules)
    for p in found:
        print(p, file=sys.stderr)
    if found:
        return 1
    stale: list[str] = []
    for adr in adrs.values():
        new = with_status(adr.text, status_line(adr, links, adrs))
        if new != adr.text:
            stale.append(str(adr.path.relative_to(ROOT)))
            if not check:
                adr.path.write_text(new, encoding="utf-8")
    index = index_markdown(adrs, links, modules)
    if not INDEX.exists() or INDEX.read_text(encoding="utf-8") != index:
        stale.append(str(INDEX.relative_to(ROOT)))
        if not check:
            INDEX.write_text(index, encoding="utf-8")
    if check and stale:
        print("out of date (run python scripts/adr_index.py):", *stale, sep="\n  ", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
