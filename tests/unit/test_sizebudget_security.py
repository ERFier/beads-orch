"""REQ-727, REQ-728: a hostile size budget cannot grow the input or slip unknown data past parse."""

from __future__ import annotations

import pytest

from beads_orch.services import sizebudget as sb

GROUP = '[[limit]]\ninclude = ["*.py"]\nlines = 100\n'


def _groups(n: int) -> str:
    return "".join(f'[[limit]]\ninclude = ["p{i}"]\nlines = 5\n' for i in range(n))


def _patterns(n: int) -> str:
    items = ", ".join(f'"p{i}"' for i in range(n))
    return f"[[limit]]\ninclude = [{items}]\nlines = 5\n"


def _entries(n: int) -> str:
    return "".join(f'[files."p{i}"]\nlines = 5\nreason = "r"\n' for i in range(n))


def _entry(path: str = "a.py", lines: str = "200", reason: str = "ok") -> str:
    return f'[files."{path}"]\nlines = {lines}\nreason = "{reason}"\n'


IN_BOUND = [
    _groups(50),
    _patterns(20),
    _entries(2000),
    f'[[limit]]\ninclude = ["{"a" * 300}"]\nlines = 5\n',
    _entry(path="a" * 300),
    _entry(reason="r" * 300),
    "[[limit]]\ninclude = ['a']\nlines = 1\n",
    "[[limit]]\ninclude = ['a']\nlines = 1000000\n",
    _entry(lines="1"),
    _entry(lines="1000000"),
    "slack = 0\n",
    "slack = 10000\n",
]

OUT_OF_BOUND = [
    (_groups(51), r"limit: more than 50"),
    (_patterns(21), r"limit\[0\]\.include: more than 20"),
    (_entries(2001), r"files: more than 2000"),
    (f'[[limit]]\ninclude = ["{"a" * 301}"]\nlines = 5\n', r"limit\[0\]\.include: longer"),
    (_entry(path="a" * 301), r"files: path longer than 300"),
    (_entry(reason="r" * 301), r'files\."a\.py"\.reason: longer than 300'),
    ("[[limit]]\ninclude = ['a']\nlines = 0\n", r"limit\[0\]\.lines"),
    ("[[limit]]\ninclude = ['a']\nlines = 1000001\n", r"limit\[0\]\.lines"),
    (_entry(lines="0"), r'files\."a\.py"\.lines'),
    (_entry(lines="1000001"), r'files\."a\.py"\.lines'),
    ("slack = -1\n", r"slack"),
    ("slack = 10001\n", r"slack"),
]


@pytest.mark.parametrize("text", IN_BOUND)
def test_req727_in_bound_values_are_accepted(text: str) -> None:
    sb.parse(text)


@pytest.mark.parametrize(("text", "key"), OUT_OF_BOUND)
def test_req727_out_of_bound_values_name_the_key(text: str, key: str) -> None:
    with pytest.raises(ValueError, match=key):
        sb.parse(text)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        (GROUP + _entry(reason="a\\nb"), r'files\."a\.py"\.reason: must be one line'),
        (GROUP + _entry(reason="a\\rb"), r'files\."a\.py"\.reason: must be one line'),
        ("[[limit]]\ninclude = [5]\nlines = 5\n", r"limit\[0\]\.include: must be a string"),
        ("[[limit]]\ninclude = []\nlines = 5\n", r"limit\[0\]\.include: must be a non-empty"),
        ('[[limit]]\ninclude = "a"\nlines = 5\n', r"limit\[0\]\.include: must be a non-empty"),
        ("files = 3\n", r"files: must be a table"),
        ("limit = 3\n", r"limit: must be an array"),
        ("owner = 1\n", r"budget\.owner: unknown key"),
        ('[[limit]]\ninclude = ["a"]\nlines = 5\nx = 1\n', r"limit\[0\]\.x: unknown key"),
    ],
)
def test_req727_malformed_data_is_rejected_naming_the_key(text: str, key: str) -> None:
    with pytest.raises(ValueError, match=key):
        sb.parse(text)


@pytest.mark.parametrize("path", ["../x.py", "/abs/x.py", "a/../b.py"])
def test_req728_path_with_dotdot_or_root_is_stale_and_never_measured(path: str) -> None:
    budget = sb.parse(GROUP + _entry(path=path))
    found = sb.check({"x.py": 50}, budget)
    assert [(v.kind, v.path, v.lines) for v in found] == [("stale", path, None)]


def test_req728_backslash_path_is_matched_literally() -> None:
    budget = sb.parse(GROUP + _entry(path="src\\\\a.py", lines="150"))
    assert "src\\a.py" in budget.files
    assert [v.kind for v in sb.check({"src/a.py": 50}, budget)] == ["stale"]
    assert sb.check({"src\\a.py": 150}, budget) == []


def test_req728_empty_budget_and_sizes_give_no_findings() -> None:
    empty = sb.parse("")
    assert sb.check({}, empty) == []
    assert sb.excess({}, empty) == []
    assert sb.check({"a.py": 10_000}, empty) == []
    assert sb.excess({"a.py": 10_000}, empty) == []


def test_req728_file_no_group_matches_is_not_measured() -> None:
    budget = sb.parse(GROUP)
    assert sb.check({"README.md": 10_000}, budget) == []
    assert sb.excess({"README.md": 10_000}, budget) == []
