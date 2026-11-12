"""`ops.tree_sources` and `ops.tree_file` read git only (REQ-737, ADR-0170)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / "src/pkg").mkdir(parents=True)
    (r / "other").mkdir()
    (r / "src/pkg/a.py").write_text("x = 1\n")
    (r / "src/pkg/run.py").write_text("y = 2\n")
    (r / "src/pkg/notes.txt").write_text("no\n")
    (r / "src/pkg/bad.py").write_bytes(b"s = '\xff'\n")
    (r / "src/pkg/big.py").write_text("z = 3\n" * 100)
    (r / "other/b.py").write_text("o = 1\n")
    (r / "src/pkg/run.py").chmod(0o755)
    (r / "src/pkg/link.py").symlink_to("a.py")
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "init")
    return r


def test_req737_reads_committed_py_blobs_under_roots(repo: Path) -> None:
    texts, skipped = ops.tree_sources(repo, "HEAD", ["src"], max_bytes=300)
    assert texts["src/pkg/a.py"] == "x = 1\n"
    assert texts["src/pkg/run.py"] == "y = 2\n"  # 100755 is read
    assert texts["src/pkg/bad.py"] == "s = '�'\n"
    assert "other/b.py" not in texts and "src/pkg/notes.txt" not in texts
    assert "src/pkg/link.py" not in texts  # symlink
    assert "src/pkg/big.py" not in texts and skipped == ["src/pkg/big.py"]


def test_req737_ignores_working_tree(repo: Path) -> None:
    (repo / "src/pkg/a.py").write_text("changed\n")
    (repo / "src/pkg/new.py").write_text("n = 1\n")
    texts, _ = ops.tree_sources(repo, "HEAD", ["src"])
    assert texts["src/pkg/a.py"] == "x = 1\n"
    assert "src/pkg/new.py" not in texts


def test_req737_no_match_is_empty(repo: Path) -> None:
    assert ops.tree_sources(repo, "HEAD", ["nowhere"]) == ({}, [])


def test_req737_empty_roots_read_nothing(repo: Path) -> None:
    assert ops.tree_sources(repo, "HEAD", []) == ({}, [])


def test_req737_bad_rev_and_root(repo: Path) -> None:
    with pytest.raises(RuntimeError, match="ls-tree"):
        ops.tree_sources(repo, "no-such-rev", ["src"])
    with pytest.raises(ValueError):
        ops.tree_sources(repo, "-x", ["src"])
    with pytest.raises(ValueError):
        ops.tree_sources(repo, "HEAD", ["-x"])


def test_req737_tree_file_matches_private_reader(repo: Path) -> None:
    assert ops.tree_file(repo, "HEAD", "src/pkg/a.py") == ("text", "x = 1\n")
    assert ops.tree_file(repo, "HEAD", "src/pkg/nope.py") == ("absent", None)
