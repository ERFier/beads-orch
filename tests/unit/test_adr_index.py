"""The ADR index and the generated status lines stay current (ADR-0174 Decisions 3 and 4)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("adr_index", ROOT / "scripts" / "adr_index.py")
assert SPEC is not None and SPEC.loader is not None
adr_index = importlib.util.module_from_spec(SPEC)
sys.modules["adr_index"] = adr_index  # dataclasses look the module up
SPEC.loader.exec_module(adr_index)


def test_links_are_valid_and_the_index_is_current() -> None:
    adrs = adr_index.load_adrs()
    links, modules = adr_index.load_links(adrs)
    assert adr_index.problems(adrs, links, modules) == []
    stale = [
        adr.path.name
        for adr in adrs.values()
        if adr_index.with_status(adr.text, adr_index.status_line(adr, links, adrs)) != adr.text
    ]
    # An ADR merged by a change that does not know the index yet may be missing from it; every
    # row that is there must be current.
    committed = adr_index.INDEX.read_text(encoding="utf-8")
    listed = set(re.findall(r"^\| \[(\d{4})\]", committed, flags=re.MULTILINE))
    if committed != adr_index.index_markdown(adrs, links, modules, only=listed):
        stale.append("index.md")
    assert stale == [], "run `python scripts/adr_index.py` to update these files"


def test_an_adr_missing_from_the_index_is_allowed_until_the_next_run() -> None:
    adrs = adr_index.load_adrs()
    links, modules = adr_index.load_links(adrs)
    full = adr_index.index_markdown(adrs, links, modules)
    some = set(sorted(adrs)[:-1])
    partial = adr_index.index_markdown(adrs, links, modules, only=some)
    assert partial != full and f"{len(some)} ADRs:" in partial


@pytest.mark.parametrize(
    ("value", "refs"),
    [
        ("none", []),
        ("ADR-0046 D2, D3; ADR-0081", [("0046", ["D2", "D3"]), ("0081", [])]),
        ("ADR-0073.", [("0073", [])]),
        ("[ADR-0119](0119-target-architecture.md) D6 D8", [("0119", ["D6", "D8"])]),
    ],
)
def test_header_references_are_read(value: str, refs: list) -> None:
    assert adr_index.parse_refs(value) == refs


def test_unreadable_reference_is_an_error() -> None:
    with pytest.raises(ValueError):
        adr_index.parse_refs("the old one")


def test_status_line_is_added_replaced_and_removed_exactly() -> None:
    text = "# ADR-0001: T\n\nStatus: Accepted\nMore header.\n\n\n## Context\n\nBody.\n"
    one = adr_index.with_status(text, f"{adr_index.MARK} Amended by X.")
    assert one.split("\n")[3:7] == ["More header.", "", f"{adr_index.MARK} Amended by X.", ""]
    two = adr_index.with_status(one, f"{adr_index.MARK} Superseded by Y.")
    assert two.count(adr_index.MARK) == 1 and "Superseded by Y." in two
    assert adr_index.with_status(two, "") == text


def test_code_differs_shows_without_a_link() -> None:
    adr = adr_index.Adr("0168", ROOT, "T", "", code_differs=["D3 names a; the code has b"])
    line = adr_index.status_line(adr, [], {})
    assert line == f"{adr_index.MARK} Code differs, the code stands: D3 names a; the code has b."
    assert adr_index.status_of(adr, []) == "Accepted"


def _write(tmp: Path, name: str, text: str) -> None:
    (tmp / name).write_text(text, encoding="utf-8")


def test_new_adrs_need_both_lines_and_links_point_backwards(tmp_path: Path) -> None:
    _write(tmp_path, "0010-old.md", "# ADR-0010: Old\n\nStatus: Accepted\n\n## Context\n")
    _write(tmp_path, "0174-new.md", "# ADR-0174: New\n\nStatus: Accepted\nAmends: ADR-0010 D2\n")
    _write(tmp_path, "0175-bad.md", "# ADR-0175: Bad\n\nStatus: Accepted\nAmends: ADR-0176\n")
    _write(
        tmp_path,
        "0176-later.md",
        "# ADR-0176: L\n\nStatus: Accepted\nAmends: none\nSupersedes: none\n",
    )
    (tmp_path / "links.toml").write_text('[[adr]]\nid = "0010"\nlinks = []\n', encoding="utf-8")
    adrs = adr_index.load_adrs(tmp_path)
    links, modules = adr_index.load_links(adrs, tmp_path / "links.toml")
    found = adr_index.problems(adrs, links, modules)
    assert "ADR-0174: no `Supersedes:` line (ADR-0174 Decision 3)" in found
    assert "ADR-0175 -> ADR-0176: only a later ADR can change an earlier one" in found
    assert not any(p.startswith("ADR-0176") for p in found)
    old = adrs["0010"]
    assert adr_index.status_of(old, links) == "Amended"
    assert "[ADR-0174](0174-new.md) (D2)" in adr_index.status_line(old, links, adrs)
