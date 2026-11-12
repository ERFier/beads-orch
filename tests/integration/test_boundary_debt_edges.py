"""Edge cases of the boundary-debt config keys and `ops.tree_sources` (REQ-736, REQ-737, ADR-0170)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops
from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write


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


# --- config -----------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ['["a.toml"]', "[]", "1.5"], ids=["list", "empty-list", "float"])
def test_req736_budget_non_string_fails_naming_key_and_repo(tmp_path: Path, value: str) -> None:
    with pytest.raises(ConfigError) as e:
        Config().load(write(tmp_path, repo=f"boundary_budget = {value}\n"))
    assert "[repos.sys] boundary_budget" in str(e.value)


def test_req736_target_huge_int_accepted_float_rejected(tmp_path: Path) -> None:
    huge = 2**62
    loaded = Config().load(write(tmp_path, repo=f"boundary_debt_target = {huge}\n"))
    assert loaded.repos["sys"]["boundary_debt_target"] == huge
    with pytest.raises(ConfigError) as e:
        Config().load(write(tmp_path, repo="boundary_debt_target = 1.0\n"))
    assert "[repos.sys] boundary_debt_target" in str(e.value)


# --- tree_sources -----------------------------------------------------------------------------


@pytest.mark.parametrize("root", [":(glob)**", ":!src", ":(exclude)src", "*", "s*"])
def test_req737_pathspec_magic_stays_a_git_pathspec(repo: Path, root: str) -> None:
    """Roots are pathspecs after `--`, never options or code. Observed: git applies its
    pathspec magic and globbing to them; the result is only ever committed `.py` blobs."""
    _put(repo, "src/a.py")
    _put(repo, "other/b.py")
    _commit_all(repo)
    try:
        texts, skipped = ops.tree_sources(repo, "HEAD", [root])
    except RuntimeError as e:  # git rejects the magic: a named failure, nothing read
        assert "ls-tree" in str(e)
        return
    assert skipped == []
    assert set(texts) <= {"src/a.py", "other/b.py"}
    assert all(v == "x = 1\n" for v in texts.values())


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


def test_req737_missing_root_is_empty_not_an_error(repo: Path) -> None:
    _put(repo, "src/a.py")
    _commit_all(repo)
    assert ops.tree_sources(repo, "HEAD", ["gone/deeper", "src/nope"]) == ({}, [])
    assert ops.tree_file(repo, "HEAD", "gone/x.py") == ("absent", None)
