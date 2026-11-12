"""`ops.tree_line_counts` reads line counts of committed blobs only (REQ-731, ADR-0169)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops


def count_lines(data: bytes) -> int:
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    return tmp_path


def _commit(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c")


def _counts(repo: Path, rev: str = "HEAD", match=lambda p: p.endswith(".py")):
    return ops.tree_line_counts(repo, rev, match, count_lines)


def test_req731_counts_matched_blobs_only(repo):
    (repo / "a.py").write_text("1\n2\n3\n")
    (repo / "b.txt").write_text("x\n")
    _commit(repo)
    assert _counts(repo) == {"a.py": 3}


def test_req731_ignores_working_tree(repo):
    (repo / "a.py").write_text("1\n2\n3\n")
    _commit(repo)
    (repo / "a.py").write_text("1\n")
    (repo / "new.py").write_text("1\n2\n")
    assert _counts(repo) == {"a.py": 3}


def test_req731_symlink_skipped_executable_counted(repo):
    (repo / "a.py").write_text("1\n2\n")
    (repo / "run.py").write_text("1\n")
    (repo / "run.py").chmod(0o755)
    (repo / "link.py").symlink_to("a.py")
    _commit(repo)
    assert _counts(repo) == {"a.py": 2, "run.py": 1}


def test_req731_nul_bytes_without_trailing_newline(repo):
    (repo / "a.py").write_bytes(b"a\0b\n\0c")
    (repo / "b.py").write_bytes(b"x\n")
    _commit(repo)
    assert _counts(repo) == {"a.py": 2, "b.py": 1}


def test_req731_no_match_returns_empty(repo):
    (repo / "a.txt").write_text("x\n")
    _commit(repo)
    assert _counts(repo) == {}


def test_req731_unknown_rev_raises(repo):
    (repo / "a.py").write_text("x\n")
    _commit(repo)
    with pytest.raises(RuntimeError, match="ls-tree"):
        _counts(repo, "nope")


def test_req731_option_like_rev_rejected(repo):
    with pytest.raises(ValueError):
        _counts(repo, "--all")


def test_req731_non_utf8_names_stay_distinct(repo):
    import os

    for name in (b"\xff.py", b"\xfe.py"):
        with open(os.path.join(os.fsencode(repo), name), "wb") as f:
            f.write(b"1\n2\n" if name[0] == 0xFF else b"1\n")
    _commit(repo)
    seen: list[str] = []

    def match(p: str) -> bool:
        seen.append(p)
        return p.endswith(".py")

    got = ops.tree_line_counts(repo, "HEAD", match, count_lines)
    assert got == {os.fsdecode(b"\xff.py"): 2, os.fsdecode(b"\xfe.py"): 1}
    assert sorted(seen) == sorted(got)


def _spy_run(monkeypatch):
    calls: list[list[str]] = []
    real = subprocess.run

    def run(cmd, *a, **kw):
        calls.append(list(cmd))
        return real(cmd, *a, **kw)

    monkeypatch.setattr(ops.subprocess, "run", run)
    return calls


def test_req731_exactly_two_git_processes(repo, monkeypatch):
    (repo / "a.py").write_text("1\n")
    (repo / "b.py").write_text("1\n2\n")
    _commit(repo)
    calls = _spy_run(monkeypatch)
    assert _counts(repo) == {"a.py": 1, "b.py": 2}
    assert [c[1] for c in calls] == ["ls-tree", "cat-file"]
    assert all(Path(c[0]).name == "git" for c in calls)
