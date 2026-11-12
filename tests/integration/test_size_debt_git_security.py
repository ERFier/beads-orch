"""Edge and security cases of `ops.tree_line_counts` (REQ-730, REQ-731, ADR-0169).

Nothing read from a tree becomes a command or an argument other than the fixed git
invocations, which take blob ids that `ls-tree` returned."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops
from tests.integration.test_size_debt import _commit, _git, count_lines, repo  # noqa: F401, F811


def _write(root: Path, name: str, data: bytes) -> None:
    with open(os.path.join(os.fsencode(root), os.fsencode(name)), "wb") as f:
        f.write(data)


def _spy(monkeypatch) -> list[tuple[list, dict]]:
    calls: list[tuple[list, dict]] = []
    real = subprocess.run

    def run(cmd, *a, **kw):
        calls.append((cmd, kw))
        return real(cmd, *a, **kw)

    monkeypatch.setattr(ops.subprocess, "run", run)
    return calls


def _all_py(p: str) -> bool:
    return p.endswith(".py")


NAMES = [
    "new\nline.py",
    "tab\tname.py",
    "-leading.py",
    "--output=pwn.py",
    "with space.py",
    "dir with space/ü-ß-日本.py",
    "x;touch pwned;.py",
    "$(touch pwned).py",
]


@pytest.mark.parametrize("name", NAMES, ids=range(len(NAMES)))
def test_req731_odd_file_names_counted_under_exact_path(repo, name):  # noqa: F811
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    _write(repo, name, b"1\n2\n3\n")
    _write(repo, "plain.py", b"1\n")
    _commit(repo)
    assert ops.tree_line_counts(repo, "HEAD", _all_py, count_lines) == {name: 3, "plain.py": 1}
    assert not (repo / "pwned").exists() and not (repo / "pwn.py.out").exists()


def test_req731_submodule_gitlink_skipped(repo):  # noqa: F811
    _write(repo, "a.py", b"1\n")
    _git(repo, "add", "a.py")
    oid = "1" * 40
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{oid},sub.py")
    _git(repo, "commit", "-q", "-m", "c")
    ls = subprocess.run(
        ["git", "ls-tree", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    assert "160000 commit" in ls  # the fixture really holds a gitlink
    assert ops.tree_line_counts(repo, "HEAD", _all_py, count_lines) == {"a.py": 1}


def test_req731_blob_over_one_mib_counted(repo):  # noqa: F811
    _write(repo, "big.py", (b"y" * 63 + b"\n") * 20000)
    assert (repo / "big.py").stat().st_size > 1024 * 1024
    _write(repo, "after.py", b"1\n2\n")
    _commit(repo)
    assert ops.tree_line_counts(repo, "HEAD", _all_py, count_lines) == {
        "big.py": 20000,
        "after.py": 2,
    }


@pytest.mark.parametrize("rev", ["--output=x", "-x", "--all"])
def test_req731_option_like_rev_starts_no_process(repo, monkeypatch, rev):  # noqa: F811
    _write(repo, "a.py", b"1\n")
    _commit(repo)
    calls = _spy(monkeypatch)
    with pytest.raises(ValueError):
        ops.tree_line_counts(repo, rev, _all_py, count_lines)
    assert calls == []
    assert not (repo / "x").exists()


def test_req731_each_path_matched_and_counted_once(repo):  # noqa: F811
    for n in ("a.py", "b/c.py", "b/d.txt"):
        (repo / n).parent.mkdir(exist_ok=True)
        _write(repo, n, b"1\n")
    _commit(repo)
    seen: list[str] = []

    def match(p: str) -> bool:
        seen.append(p)
        return p.endswith(".py")

    got = ops.tree_line_counts(repo, "HEAD", match, count_lines)
    assert sorted(seen) == ["a.py", "b/c.py", "b/d.txt"]
    assert sorted(got) == ["a.py", "b/c.py"]


def test_req731_deleted_checkout_does_not_change_counts(repo):  # noqa: F811
    (repo / "d").mkdir()
    _write(repo, "d/a.py", b"1\n2\n")
    _write(repo, "b.py", b"1\n")
    _commit(repo)
    before = ops.tree_line_counts(repo, "HEAD", _all_py, count_lines)
    shutil.rmtree(repo / "d")
    (repo / "b.py").unlink()
    assert not (repo / "b.py").exists()
    assert (
        ops.tree_line_counts(repo, "HEAD", _all_py, count_lines)
        == before
        == {
            "d/a.py": 2,
            "b.py": 1,
        }
    )


def test_req731_git_calls_are_argument_lists_without_shell(repo, monkeypatch):  # noqa: F811
    _write(repo, "--output=evil.py", b"1\n")
    _write(repo, "a b.py", b"1\n2\n")
    _commit(repo)
    calls = _spy(monkeypatch)
    ops.tree_line_counts(repo, "HEAD", _all_py, count_lines)
    assert [c[0][1] for c in calls] == ["ls-tree", "cat-file"]
    for cmd, kw in calls:
        assert isinstance(cmd, list) and all(isinstance(x, str) for x in cmd)
        assert Path(cmd[0]).name == "git"
        assert not kw.get("shell")
        # no path from the tree is ever an argument
        assert not any("evil" in x or "a b" in x for x in cmd)
    assert calls[0][0][-1] == "HEAD"
    assert calls[1][0][-2:] == ["cat-file", "--batch"] or calls[1][0][-1] == "--batch"
