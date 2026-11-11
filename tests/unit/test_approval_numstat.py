from __future__ import annotations

import fnmatch

import pytest

from beads_orch.core.approval import FileStat, InputsError, _numstat


def test_req128_b_records_with_tab_newline_and_binary():
    text = "3\t1\ta\tb.py\0" + "1\t0\tx\ny.md\0" + "-\t-\tlogo.png\0"
    assert _numstat(text) == (
        FileStat("a\tb.py", 4, False),
        FileStat("logo.png", 0, True),
        FileStat("x\ny.md", 1, False),
    )


def test_req128_b_empty_text_is_no_files():
    assert _numstat("") == ()


@pytest.mark.parametrize(
    "text",
    [
        "x\t1\tf\0",
        "1\t2\0",
        "1\t2\tf",
        "-\t3\tf\0",
        "3\t-\tf\0",
        "1\t2\t\0",
        "\t2\tf\0",
        "1\t\tf\0",
        "١\t2\tf\0",
        "1\t2\tf\0partial",
        "9" * 5000 + "\t0\tf\0",
        "0\t" + "9" * 5000 + "\tf\0",
    ],
)
def test_req128_b_malformed_raises_inputs_error(text):
    with pytest.raises(InputsError, match="git diff output not understood"):
        _numstat(text)


def test_req128_c_replacement_char_path_still_matches_prefix():
    (stat,) = _numstat("1\t1\tsrc/beads_orch/�.py\0")
    assert stat.path == "src/beads_orch/�.py"
    assert fnmatch.fnmatchcase(stat.path, "src/beads_orch/*")
