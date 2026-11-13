"""`ops.tree_sources` and `ops.tree_file` for the path-debt detector (REQ-743, ADR-0173)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return p.stdout.strip()


def _put(repo: Path, rel: str, data: str | bytes = "x = 1\n") -> Path:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        p.write_text(data)
    else:
        p.write_bytes(data)
    return p


def _commit(repo: Path) -> None:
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


def test_req743_reads_py_blobs_under_roots_only(repo: Path) -> None:
    _put(repo, "src/pkg/a.py", "a = 1\n")
    _put(repo, "src/pkg/notes.txt", "not python\n")
    _put(repo, "other/b.py", "b = 2\n")
    _commit(repo)
    assert ops.tree_sources(repo, "HEAD", ["src"]) == ({"src/pkg/a.py": "a = 1\n"}, [])


def test_req743_working_tree_is_never_read(repo: Path) -> None:
    a = _put(repo, "src/pkg/a.py", "a = 1\n")
    _commit(repo)
    a.write_text("a = 'changed'\n")
    _put(repo, "src/pkg/new.py", "untracked = 1\n")
    texts, skipped = ops.tree_sources(repo, "HEAD", ["src"])
    assert texts == {"src/pkg/a.py": "a = 1\n"}
    assert skipped == []


def test_req743_symlink_not_read_and_executable_read(repo: Path) -> None:
    _put(repo, "src/real.py", "r = 1\n")
    (repo / "src" / "link.py").symlink_to("real.py")
    run = _put(repo, "src/run.py", "#!/usr/bin/env python\n")
    run.chmod(0o755)
    _commit(repo)
    assert "100755" in _git(repo, "ls-tree", "HEAD", "src/run.py")
    texts, _ = ops.tree_sources(repo, "HEAD", ["src"])
    assert set(texts) == {"src/real.py", "src/run.py"}


def test_req743_oversize_blob_is_skipped_and_named(repo: Path) -> None:
    _put(repo, "src/small.py", "s = 1\n")
    _put(repo, "src/big.py", "x = 1\n" * 50)
    _commit(repo)
    texts, skipped = ops.tree_sources(repo, "HEAD", ["src"], max_bytes=100)
    assert texts == {"src/small.py": "s = 1\n"}
    assert skipped == ["src/big.py"]


def test_req743_invalid_utf8_is_decoded_with_replacement(repo: Path) -> None:
    _put(repo, "src/bad.py", b"s = '\xff'\n")
    _commit(repo)
    texts, _ = ops.tree_sources(repo, "HEAD", ["src"])
    assert texts == {"src/bad.py": "s = '�'\n"}


def test_req743_unknown_rev_raises_runtime_error(repo: Path) -> None:
    _put(repo, "src/a.py")
    _commit(repo)
    with pytest.raises(RuntimeError, match="git ls-tree"):
        ops.tree_sources(repo, "no-such-rev", ["src"])


@pytest.mark.parametrize("rev, roots", [("-x", ["src"]), ("HEAD", ["-x"])])
def test_req743_option_like_rev_or_root_raises_value_error(
    repo: Path, rev: str, roots: list[str]
) -> None:
    with pytest.raises(ValueError):
        ops.tree_sources(repo, rev, roots)


def test_req743_tree_file_returns_text_or_absent(repo: Path) -> None:
    _put(repo, "reg.txt", "text")
    _commit(repo)
    assert ops.tree_file(repo, "HEAD", "reg.txt") == ("text", "text")
    assert ops.tree_file(repo, "HEAD", "nope.txt") == ("absent", None)
