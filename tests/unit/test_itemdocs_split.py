"""Locating the requirement tables of the single file (ADR-0177 Decision 6, REQ-757)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from beads_orch.core import itemdocs
from beads_orch.core.itemdocs import (
    REQ,
    SplitError,
    locate_tables,
    parse_item,
    split_cases,
    split_cells,
    split_single,
)

HEAD = "# Security requirements\n\n## Requirement index\n\nIndex intro words.\n\n"
INDEX = "| ID | class | where |\n|---|---|---|\n| REQ-10 | spec | cap: Name |\n"
TABLE_HEAD = "| ID | Requirement | Security test case | Blocks release |\n|---|---|---|---|\n"


def row(n: int, case: str = "Offline: (a) one; (b) two", blocks: str = "Yes") -> str:
    return f"| **REQ-{n}** (title {n}) | MUST do {n}. | {case} | {blocks} |\n"


def text_of(rows: str, between: str = "", after: str = "") -> str:
    return HEAD + INDEX + "\n" + between + "\n" + TABLE_HEAD + rows + "\n" + after


def test_req757_pipe_inside_a_code_span() -> None:
    assert split_cells("| a | `x | y` | c |") == ["a", "`x | y`", "c"]
    src = text_of(row(1, case="Offline: (a) uses `a | b` here; (b) two"))
    cells = locate_tables(REQ, src).req_rows[0][1]
    assert len(cells) == 4
    assert split_cases(cells[2])[1] == ("a", "uses `a | b` here;")


def test_req757_case_reference_inside_a_sentence() -> None:
    assert split_cases("(a) as in case (b) of REQ-49") == [("a", "as in case (b) of REQ-49")]
    assert split_cases("(a) x; (b) y; (c) z") == [("a", "x;"), ("b", "y;"), ("c", "z")]
    assert split_cases("(b) x; (a) y") == [("", "(b) x;"), ("a", "y")]
    assert split_cases("Pre: (a) x") == [("", "Pre:"), ("a", "x")]


def test_req757_notes_outside_the_tables() -> None:
    src = text_of(
        row(1),
        between="Between para one.\n\nBetween para two.\n",
        after="After one.\n\nAfter two.\n",
    )
    tables = locate_tables(REQ, src)
    order = ["Between para one.", "Between para two.", "After one.", "After two."]
    positions = [tables.history.index(p) for p in order]
    assert positions == sorted(positions)
    assert "| ID |" not in tables.history
    assert tables.index_rows == [["REQ-10", "spec", "cap: Name"]]
    assert [cells[0] for _, cells in tables.req_rows] == ["**REQ-1** (title 1)"]


def test_req757_three_cell_row_gets_an_empty_case_cell() -> None:
    src = text_of("| **REQ-3** | MUST. | No |\n")
    assert locate_tables(REQ, src).req_rows[0][1] == ["**REQ-3**", "MUST.", "", "No"]


def test_req757_unrelated_table_stays_in_history() -> None:
    other_req = TABLE_HEAD + "| **REQ-9** | MUST. | (a) x | Yes |\n"
    other_index = "| ID | class | where |\n|---|---|---|\n| REQ-77 | spec | x |\n"
    src = HEAD + INDEX + "\n" + row_table(row(1)) + "\n" + other_req + "\nMid.\n\n" + other_index
    tables = locate_tables(REQ, src)
    assert other_req.strip() in tables.history
    assert other_index.strip() in tables.history
    assert [cells[0] for _, cells in tables.req_rows] == ["**REQ-1** (title 1)"]
    assert [cells[0] for cells in tables.index_rows] == ["REQ-10"]


def row_table(rows: str) -> str:
    return TABLE_HEAD + rows


def test_req757_unknown_row_in_target_table_is_an_error() -> None:
    with pytest.raises(SplitError, match="not a requirement row"):
        locate_tables(REQ, text_of(row(1) + "| stray | cells | here | now |\n"))
    bad_index = text_of(row(1)).replace("| REQ-10 | spec", "| other | spec")
    with pytest.raises(SplitError, match="not an index line"):
        locate_tables(REQ, bad_index)
    with pytest.raises(SplitError, match="separator"):
        locate_tables(REQ, text_of(row(1)).replace("|---|---|---|---|\n", ""))


def test_req757_duplicate_id_is_an_error() -> None:
    with pytest.raises(SplitError, match="REQ-1"):
        locate_tables(REQ, text_of(row(1) + row(1, case="other")))


RISKS = "| **R-1** | threat | REQ-1, REQ-2, REQ-3 |\n"
SINGLE_ROWS = (
    "| **REQ-1** (title — cap, ADR-1) | MUST do one. | Offline: (a) one; (b) two | Yes |\n"
    "| **REQ-2** Plain | MUST do two. | (a) x | No (recommended x) |\n"
    "| **REQ-3** (t3) | MUST do three. | (a) y | Yes; case (h): z |\n"
)
INDEX5 = "".join(f"| REQ-{n} | spec | cap: N{n} |\n" for n in range(10, 15))


def single(rows: str = SINGLE_ROWS, index: str = INDEX5) -> str:
    head = "| ID | class | where |\n|---|---|---|\n"
    return HEAD + head + index + "\n" + TABLE_HEAD + rows + "\nAfter.\n"


def test_req757_lossless_split() -> None:
    files = split_single(REQ, single(), RISKS)
    assert sorted(files) == [
        "../security-requirements.md",
        "README.md",
        "REQ-1.md",
        "REQ-2.md",
        "REQ-3.md",
        "notes/history.md",
    ]
    assert sum(1 for ln in files["README.md"].splitlines() if ln.startswith("| REQ-")) == 8
    assert "requirements/README.md" in files["../security-requirements.md"]
    assert "|" not in files["../security-requirements.md"]
    for line in SINGLE_ROWS.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        item_id = cells[0].split("**")[1]
        source = cells[0].replace("**", "").split() + cells[1].split()
        pre = "Offline:" if item_id == "REQ-1" else None
        body = cells[2].split()
        source += [*body[:1], *cells[3].split(), *body[1:]] if pre else cells[3].split() + body
        text = files[f"{item_id}.md"]
        words = [
            w
            for ln in text.splitlines()
            if not ln.startswith(("## ", "- Class", "- Risks", "- Blocks"))
            for w in ln.removeprefix("# ").removeprefix("- ").split()
        ]
        words[0] = words[0].rstrip(":")
        assert words == source


def test_req757_word_mismatch_returns_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    real = itemdocs.render_item

    def lossy(kind: itemdocs.ItemKind, item: itemdocs.Item) -> str:
        return real(kind, item).replace("MUST do two.", "MUST do")

    monkeypatch.setattr(itemdocs, "render_item", lossy)
    with pytest.raises(SplitError, match="REQ-2"):
        split_single(REQ, single(), RISKS)


@pytest.mark.parametrize(
    ("cell", "value"),
    [("Yes", "yes"), ("No (recommended x)", "no"), ("Yes; case (h): y", "yes")],
)
def test_req757_blocks_release_cell_forms(cell: str, value: str) -> None:
    src = single(f"| **REQ-1** (t) | MUST. | (a) x | {cell} |\n")
    item = parse_item(REQ, split_single(REQ, src, RISKS)["REQ-1.md"])
    assert item.header("Blocks release") == value
    paragraphs = item.requirement.split("\n\n")
    assert paragraphs[-1] == cell


def test_req757_title_parentheses_kept() -> None:
    files = split_single(REQ, single(), RISKS)
    assert files["REQ-1.md"].startswith("# REQ-1: (title — cap, ADR-1)\n")


@pytest.mark.parametrize("cell", ["", "Maybe", "Yess"])
def test_req757_blocks_release_not_yes_or_no_is_an_error(cell: str) -> None:
    with pytest.raises(SplitError, match="REQ-1"):
        split_single(REQ, single(f"| **REQ-1** (t) | MUST. | (a) x | {cell} |\n"), RISKS)


def test_req757_adr_number_is_not_a_risk() -> None:
    row = "| **REQ-2** t | MUST per ADR-0044. | (a) x | Yes |\n"
    bare = split_single(REQ, single(row), RISKS.replace("REQ-2, ", ""))
    assert "- Risks:" not in bare["REQ-2.md"]
    files = split_single(REQ, single(row), "| **R-9** | threat | REQ-2 |\n")
    assert "- Risks: R-9\n" in files["REQ-2.md"]


def test_req757_sreq_mention_is_not_a_requirement_mention() -> None:
    row = "| **REQ-2** t | MUST. | (a) x | Yes |\n"
    files = split_single(REQ, single(row), "| **R-7** | threat | SREQ-2 |\n")
    assert "- Risks:" not in files["REQ-2.md"]


REPO = Path(__file__).resolve().parents[2]
INDEX_EMPTY = "| ID | class | where |\n|---|---|---|\n"


def test_req757_repo_file_splits_losslessly() -> None:
    # The frozen pre-split input of REQ-757 (beads-orch-npu8o.13), not the live stub.
    src = (REPO / "tests/unit/data/security-requirements-pre-split.md").read_text()
    risks = (REPO / "docs/security/risk-register.md").read_text()
    files = split_single(REQ, src, risks)
    lines = src.split("\n")
    rows = [ln for ln in lines if ln.startswith("| **REQ-")]
    index_rows = [ln for ln in lines if re.match(r"\| REQ-\d+ ", ln)]
    assert rows
    ids = {re.match(r"\| \*\*(REQ-\d+)", ln).group(1) for ln in rows}  # type: ignore[union-attr]
    assert {k for k in files if re.fullmatch(r"REQ-\d+\.md", k)} == {f"{i}.md" for i in ids}
    spans = re.compile(r"`[^`]*\|[^`]*`")
    piped = [ln for ln in rows if any(spans.search(c) for c in split_cells(ln))]
    assert len(piped) == 13
    for line in piped:
        item_id = re.match(r"\| \*\*(REQ-\d+)", line).group(1)  # type: ignore[union-attr]
        flat_file = " ".join(files[f"{item_id}.md"].split())
        for cell in split_cells(line):
            for span in spans.findall(cell):
                assert " ".join(span.split()) in flat_file
    flat = " ".join(files["notes/history.md"].split())
    paragraph: list[str] = []
    checked = 0
    for ln in [*lines, ""]:
        if ln.strip() and not ln.startswith("|"):
            paragraph.append(ln)
        elif paragraph:
            assert " ".join(" ".join(paragraph).split()) in flat
            checked += 1
            paragraph = []
    assert checked
    register = [ln for ln in files["README.md"].splitlines() if ln.startswith("| REQ-")]
    assert len(register) == len(rows) + len(index_rows)


def test_req757_empty_table_gives_empty_register_and_no_files() -> None:
    files = split_single(REQ, HEAD + INDEX_EMPTY + "\n" + TABLE_HEAD + "\nAfter.\n", RISKS)
    assert [k for k in files if k.startswith("REQ-")] == []
    assert [ln for ln in files["README.md"].splitlines() if ln.startswith("| REQ-")] == []


def test_req757_row_without_title_uses_fallback_and_passes_word_check() -> None:
    src = single("| **REQ-1** | MUST do 1. | (a) one | Yes |\n")
    item = parse_item(REQ, split_single(REQ, src, RISKS)["REQ-1.md"])
    assert item.title == "(untitled requirement)"
    assert item.requirement.split()[:3] == ["MUST", "do", "1."]


def test_req757_row_without_risk_gives_file_without_risks_line() -> None:
    src = single("| **REQ-1** (t) | MUST do 1. | (a) one | Yes |\n")
    text = split_single(REQ, src, "")["REQ-1.md"]
    assert "- Risks:" not in text
    item = parse_item(REQ, text)
    assert item.header("Risks") is None
    as_security = itemdocs.Item(
        item.id,
        item.title,
        tuple((k, "security" if k == "Class" else v) for k, v in item.headers),
        item.requirement,
        item.cases,
    )
    problems = itemdocs.check(REQ, {"REQ-1.md": as_security}, [], RISKS)
    assert any("REQ-1.md" in p and "risk" in p for p in problems)
