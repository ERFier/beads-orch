from __future__ import annotations

import pytest

from beads_orch.app.pipeline.human import fragment_dir, fragment_types, last_release, next_version

NO_CONFIG = "release needs a towncrier configuration (pyproject.toml or towncrier.toml)"


def test_next_version_bumps():
    assert next_version((0, 16, 0), ["added"]) == "0.17.0"
    assert next_version((0, 16, 3), ["fixed"]) == "0.16.4"
    assert next_version((1, 4, 2), ["removed"]) == "1.5.0"
    assert next_version((0, 16, 3), ["changed", "fixed"]) == "0.17.0"


def test_next_version_needs_a_fragment():
    with pytest.raises(ValueError, match="no changelog fragment"):
        next_version((0, 1, 0), [])


def test_last_release():
    tags = ["v0.8.0b1", "v1.10.0", "v1.9.9", "x1.0.0"]
    assert last_release(tags) == (1, 10, 0)
    assert last_release(["v0.8.0b1", "x1.0.0"]) is None
    assert last_release([]) is None


def test_fragment_types():
    names = [
        "+change-pipeline.added.md",
        "+beads-orch-x1.fixed.md",
        "123.changed.md",
        "+abc.fixed.2.md",
        ".gitignore",
        "README.md",
        ".hidden.added.md",
        "plain.rst",
    ]
    assert fragment_types(names) == ["added", "fixed", "changed", "fixed", "plain"]


def test_fragment_types_bare_number():
    assert fragment_types(["7.txt"]) == ["7"]


def test_fragment_dir_sources():
    py = '[tool.towncrier]\ndirectory = "news"\n'
    tc = '[tool.towncrier]\ndirectory = "other"\n'
    assert fragment_dir(py, tc) == "news"
    assert fragment_dir("[project]\nname='x'\n", tc) == "other"
    assert fragment_dir(None, tc) == "other"
    assert fragment_dir("[tool.towncrier]\n", None) == "changelog.d"
    assert fragment_dir("[tool]\ntowncrier = 3\n", tc) == "other"


@pytest.mark.req("REQ-153")
@pytest.mark.parametrize("bad", ["-x", "../x", "/abs", "a/../b", ""])
def test_req153_i_bad_directory(bad):
    with pytest.raises(ValueError, match="bad towncrier directory"):
        fragment_dir(f'[tool.towncrier]\ndirectory = "{bad}"\n', None)


@pytest.mark.req("REQ-153")
def test_req153_i_directory_not_a_string():
    with pytest.raises(ValueError, match="bad towncrier directory 3"):
        fragment_dir("[tool.towncrier]\ndirectory = 3\n", None)


def test_fragment_dir_without_configuration():
    for args in [(None, None), ("[project]\n", "[x]\n")]:
        with pytest.raises(ValueError) as e:
            fragment_dir(*args)
        assert str(e.value) == NO_CONFIG
