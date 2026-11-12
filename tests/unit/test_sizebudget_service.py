"""REQ-727: the pure size budget service, parsing, grouping and line counting (ADR-0169)."""

from __future__ import annotations

import pytest

from beads_orch.services import sizebudget as sb

BASE = '[[limit]]\ninclude = ["src/*.py"]\nlines = 1000\n'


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
