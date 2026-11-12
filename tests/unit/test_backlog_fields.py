"""REQ-504: `cli.backlog_fields` refuses hostile paths and unknown words."""

from __future__ import annotations

import pytest

from beads_orch.app.cli.questions import backlog_fields


@pytest.mark.parametrize(
    "path",
    [
        "/etc/x",
        "\\win\\x",
        "C:x",
        "a/../b",
        "a\\..\\b",
        "..",
        "-rf",
        "a\nb",
        "a\x00b",
        "a b",
        "\t",
        "",
    ],
)
def test_req504_hostile_path_refused(path):
    with pytest.raises(ValueError, match="^files:"):
        backlog_fields([path], None)


def test_req504_twenty_paths_accepted_twenty_one_refused():
    ok = [f"f{i}.py" for i in range(20)]
    assert backlog_fields(ok, None) == (ok, [])
    with pytest.raises(ValueError, match="^files: at most 20"):
        backlog_fields([*ok, "f20.py"], None)


def test_req504_duplicate_paths_kept_as_given():
    assert backlog_fields(["a.py", "a.py"], None) == (["a.py", "a.py"], [])


def test_req504_dotted_names_are_not_traversal():
    assert backlog_fields(["a..b", ".hidden", "x/..y"], None)[0] == ["a..b", ".hidden", "x/..y"]


@pytest.mark.parametrize("words", [["ADR"], ["secret"], [""], ["adr", "secret"]])
def test_req504_unknown_affects_word_refused(words):
    with pytest.raises(ValueError, match="^affects:"):
        backlog_fields(None, words)


def test_req504_affects_duplicates_kept_once():
    assert backlog_fields(None, ["adr", "adr", "setting"]) == ([], ["adr", "setting"])
