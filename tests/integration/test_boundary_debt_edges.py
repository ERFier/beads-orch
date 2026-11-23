"""Edge cases of the boundary-debt config keys and `ops.tree_sources` (REQ-736, REQ-737, ADR-0170)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops

pytestmark = pytest.mark.component("change")


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return p.stdout.strip()


def _commit_all(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    return r


def _put(repo: Path, rel: str, text: str = "x = 1\n") -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


# --- tree_sources -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("root", "outcome"),
    [
        (":(glob)**", "unsupported"),
        (":!src", "unsupported"),
        (":(exclude)src", "unsupported"),
        ("*", "empty"),
        ("s*", "empty"),
    ],
)
def test_req737_pathspec_magic_stays_a_literal_pathspec(
    repo: Path, monkeypatch: pytest.MonkeyPatch, root: str, outcome: str
) -> None:
    """Roots are pathspecs after `--`, never options or code. Observed: `git ls-tree` rejects
    the `:` magic (a RuntimeError naming ls-tree, nothing read) and takes `*` and `s*` as
    literal names that match no file here, so the result is empty, never the whole tree."""
    _put(repo, "src/a.py")
    _put(repo, "other/b.py")
    _commit_all(repo)
    ls_calls: list[tuple[str, ...]] = []
    real = ops.git

    def spy(*args, **kw):
        if args[0] == "ls-tree":
            ls_calls.append(tuple(args))
        return real(*args, **kw)

    monkeypatch.setattr(ops, "git", spy)
    if outcome == "unsupported":
        with pytest.raises(RuntimeError, match="ls-tree"):
            ops.tree_sources(repo, "HEAD", [root])
    else:
        assert ops.tree_sources(repo, "HEAD", [root]) == ({}, [])
    assert len(ls_calls) == 1
    assert ls_calls[0][-2:] == ("--", root)


def test_req737_literal_root_does_not_glob_siblings(repo: Path) -> None:
    _put(repo, "src/a.py")
    _put(repo, "srcx/b.py")
    _commit_all(repo)
    texts, _ = ops.tree_sources(repo, "HEAD", ["src"])
    assert set(texts) == {"src/a.py"}


def test_req737_submodule_entry_is_not_read(repo: Path) -> None:
    _put(repo, "src/a.py")
    _commit_all(repo)
    head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},src/mod.py")
    _git(repo, "commit", "-q", "-m", "gitlink")
    assert "160000 commit" in _git(repo, "ls-tree", "HEAD", "src/mod.py")
    texts, skipped = ops.tree_sources(repo, "HEAD", ["src"])
    assert set(texts) == {"src/a.py"} and skipped == []


@pytest.mark.parametrize(
    "name",
    ["src/with space.py", "src/new\nline.py", "src/ünï/ключ.py", "src/-rf.py", "src/--help.py"],
    ids=["space", "newline", "non-ascii", "dash-rf", "dash-dash-help"],
)
def test_req737_odd_names_round_trip(repo: Path, name: str) -> None:
    _put(repo, name, "v = 'ok'\n")
    _commit_all(repo)
    texts, skipped = ops.tree_sources(repo, "HEAD", ["src"])
    assert texts == {name: "v = 'ok'\n"} and skipped == []


def test_req737_size_limit_is_inclusive(repo: Path) -> None:
    _put(repo, "src/exact.py", "a" * 100)
    _put(repo, "src/over.py", "a" * 101)
    _commit_all(repo)
    texts, skipped = ops.tree_sources(repo, "HEAD", ["src"], max_bytes=100)
    assert set(texts) == {"src/exact.py"}
    assert skipped == ["src/over.py"]


def test_req737_many_files_use_one_cat_file(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(300):
        _put(repo, f"src/m{i}.py", f"n = {i}\n")
    _commit_all(repo)
    calls: list[tuple[str, ...]] = []
    real = ops.git

    def spy(*args, **kw):
        calls.append(tuple(args))
        return real(*args, **kw)

    monkeypatch.setattr(ops, "git", spy)
    texts, _ = ops.tree_sources(repo, "HEAD", ["src"])
    assert len(texts) == 300 and texts["src/m299.py"] == "n = 299\n"
    assert [c[0] for c in calls].count("cat-file") == 1
    assert [c[0] for c in calls].count("ls-tree") == 1
    assert len(calls) == 2
