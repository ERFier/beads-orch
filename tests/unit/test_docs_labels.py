"""The page check rejects missing entries and stale rows (ADR-0058)."""

from __future__ import annotations

from tests.docs_labels import LABEL_COLUMNS, Scan, check_page


def test_req308_stale_row() -> None:
    scan = Scan(labels={"kept": "standin:2"})
    row = "| `{}` | m | {} | none | yes | yes |\n"
    head = (
        "## Labels\n\n| " + " | ".join(LABEL_COLUMNS) + " |\n| " + " | ".join(["---"] * 6) + " |\n"
    )
    base = head + row.format("kept", "orch (standin)")
    assert check_page(scan, base) == []
    assert check_page(scan, base + row.format("parked", "human")) == []
    both = check_page(scan, head + row.format("kept`, `other", "orch (standin)"))
    assert both == ["label table row `other` is not found in the code"]
    pair = Scan(
        labels={"a": "standin:2", "b": "standin:2"},
        deps={"blocks": "standin:3", "related": "standin:4"},
    )
    deps = (
        "\n## Dependency types\n\n| Type | Meaning |\n| --- | --- |\n| `blocks`, `related` | m |\n"
    )
    assert check_page(pair, head + row.format("a`, `b", "orch") + deps) == []
    assert check_page(pair, head + row.format("a`, `b", "orch")) == [
        "standin:3: dependency type blocks has no row in the dependency table",
        "standin:4: dependency type related has no row in the dependency table",
    ]
    assert check_page(scan, base + row.format("config-only", "config (config), human")) == []
    stale = check_page(scan, base + row.format("retired", "orch (standin)"))
    assert stale == ["label table row `retired` is not found in the code"]
    for set_by in ("", "and", "human ORCH"):
        assert check_page(scan, base + row.format("retired", set_by)) == stale
    prefix_scan = Scan(labels={"role:": "standin:2"})
    concrete = head + row.format("role:implementer", "orch (standin)")
    assert check_page(prefix_scan, concrete) == [
        "standin:2: label role: has no row in the label table"
    ]
    assert check_page(prefix_scan, head + row.format("role:<name>", "orch (standin)")) == []
    known_scan = Scan(labels={"question": "cli:2", "probe": "cli:2", "role:": "cli:2"})
    known = check_page(known_scan, head + row.format("question", "orch (cli)"))
    assert "cli:2: label probe has no row in the label table" in known
    missing = check_page(scan, head)
    assert missing == ["standin:2: label kept has no row in the label table"]
