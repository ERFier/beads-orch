"""REQ-727, REQ-728: the pure size budget service (ADR-0169)."""

from __future__ import annotations

import pytest

from beads_orch.services import sizebudget as sb

BASE = '[[limit]]\ninclude = ["src/*.py"]\nlines = 1000\n'
ENTRY = '\n[files."src/a.py"]\nlines = 1200\nreason = "big"\n'


def _findings(sizes: dict[str, int], text: str) -> list[sb.Violation]:
    return sb.check(sizes, sb.parse(text))


def test_req727_first_group_wins() -> None:
    budget = sb.parse(
        '[[limit]]\ninclude = ["src/*.py"]\nlines = 1000\n'
        '[[limit]]\ninclude = ["*.py"]\nlines = 500\n'
    )
    group = sb.group_of("src/a/b.py", budget)
    assert group is not None and group.lines == 1000
    group = sb.group_of("tools/x.py", budget)
    assert group is not None and group.lines == 500
    assert sb.group_of("README.md", budget) is None
    assert budget.slack == 50


def test_req727_unknown_key_names_the_key() -> None:
    with pytest.raises(ValueError, match=r'files\."src/a\.py"\.owner'):
        sb.parse(BASE + '[files."src/a.py"]\nlines = 1200\nreason = "x"\nowner = "me"\n')


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('[[limit]]\ninclude = ["a"]\nlines = "many"\n', r"limit\[0\]\.lines"),
        ('[[limit]]\ninclude = ["a"]\nlines = 0\n', r"limit\[0\]\.lines"),
        ('[[limit]]\ninclude = ["a"]\nlines = true\n', r"limit\[0\]\.lines"),
        ("slack = 10001\n", "slack"),
        ("slack = [", "TOML"),
    ],
)
def test_req727_wrong_values_name_the_key(text: str, key: str) -> None:
    with pytest.raises(ValueError, match=key):
        sb.parse(text)


@pytest.mark.parametrize(("data", "n"), [(b"a\nb\nc\nd", 4), (b"", 0), (b"x\n", 1)])
def test_req727_line_count(data: bytes, n: int) -> None:
    assert sb.count_lines(data) == n


def test_req728_file_grew_over_its_budget() -> None:
    (v,) = _findings({"src/a.py": 1210}, BASE + ENTRY)
    assert (v.kind, v.lines, v.budget) == ("over", 1210, 1200)
    assert "src/a.py" in v.message and "1210" in v.message and "1200" in v.message


def test_req728_file_shrank_is_loose() -> None:
    (v,) = _findings({"src/a.py": 1100}, BASE + ENTRY)
    assert v.kind == "loose"
    assert "lower the entry to 1100" in v.message


def test_req728_back_under_limit_or_unmeasured_is_stale() -> None:
    kinds = [v.kind for v in _findings({"src/a.py": 990}, BASE + ENTRY)]
    assert "stale" in kinds
    (v,) = _findings({}, BASE + ENTRY)
    assert v.kind == "stale"


def test_req728_no_entry_above_limit_is_over() -> None:
    (v,) = _findings({"src/a.py": 1001}, BASE)
    assert (v.kind, v.lines, v.budget) == ("over", 1001, 1000)


def test_req728_empty_reason() -> None:
    text = BASE + '\n[files."src/a.py"]\nlines = 1200\nreason = "  "\n'
    (v,) = _findings({"src/a.py": 1200}, text)
    assert v.kind == "reason"


@pytest.mark.parametrize(
    ("size", "entry", "kinds"),
    [
        (1100, 900, ["over", "stale"]),
        (1210, 1200, ["over"]),
        (1100, 1200, ["loose"]),
        (990, 1200, ["loose", "stale"]),
        (1200, 1200, []),
    ],
)
def test_req728_findings_are_independent(size: int, entry: int, kinds: list[str]) -> None:
    text = BASE + f'\n[files."src/a.py"]\nlines = {entry}\nreason = "x"\n'
    assert [v.kind for v in _findings({"src/a.py": size}, text)] == kinds


@pytest.mark.parametrize(
    ("sizes", "text", "kind", "fragments"),
    [
        (
            {"src/a.py": 1210},
            BASE + ENTRY,
            "over",
            ["src/a.py has 1210 lines", "above its entry of 1200", "shrink the file or raise"],
        ),
        (
            {"src/a.py": 1500},
            BASE,
            "over",
            [
                "src/a.py has 1500 lines",
                "above the limit of 1000",
                "shrink the file or add a files entry with a reason",
            ],
        ),
        (
            {"src/a.py": 1100},
            BASE + ENTRY,
            "loose",
            ["src/a.py has 1100 lines", "100 below its entry of 1200", "lower the entry to 1100"],
        ),
        (
            {"src/a.py": 990},
            BASE + ENTRY,
            "stale",
            [
                "src/a.py has 990 lines",
                "not above its limit of 1000",
                "but has an entry of 1200: remove the entry",
            ],
        ),
        (
            {"src/a.py": 1100},
            BASE + '\n[files."src/a.py"]\nlines = 900\nreason = "x"\n',
            "stale",
            [
                "src/a.py has 1100 lines",
                "its entry of 900 is not above its limit of 1000",
                "remove the entry",
            ],
        ),
        (
            {},
            BASE + ENTRY,
            "stale",
            ["src/a.py is not measured", "but has an entry of 1200: remove the entry"],
        ),
        (
            {"src/a.py": 1200},
            BASE + '\n[files."src/a.py"]\nlines = 1200\nreason = ""\n',
            "reason",
            [
                "src/a.py has 1200 lines and an entry of 1200 without a reason",
                "add a one-line reason",
            ],
        ),
        (
            {},
            BASE + '\n[files."src/a.py"]\nlines = 1200\nreason = ""\n',
            "reason",
            [
                "src/a.py is not measured and has an entry of 1200 without a reason",
                "add a one-line reason",
            ],
        ),
    ],
)
def test_req728_every_message_names_file_lines_budget_fix(
    sizes: dict[str, int], text: str, kind: str, fragments: list[str]
) -> None:
    matching = [v for v in _findings(sizes, text) if v.kind == kind]
    assert len(matching) == 1
    for fragment in fragments:
        assert fragment in matching[0].message


def test_req728_excess_ignores_entries() -> None:
    sizes = {"src/a.py": 1200, "src/b.py": 1100, "src/c.py": 900}
    for text in (BASE, BASE + ENTRY):
        found = sb.excess(sizes, sb.parse(text))
        assert [f.path for f in found] == ["src/a.py", "src/b.py"]
        assert sum(f.excess for f in found) == 300
