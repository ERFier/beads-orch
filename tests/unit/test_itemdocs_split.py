"""Locating the requirement tables of the single file (ADR-0177 Decision 6, REQ-757)."""

from __future__ import annotations

import pytest

from beads_orch.core.itemdocs import REQ, SplitError, locate_tables, split_cases, split_cells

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
