"""`ops.tree_line_counts` rejects malformed `git cat-file --batch` output (REQ-731, ADR-0169).

The git helper is replaced by a fake, so no process starts and no repository is needed."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops

OID = "0123456789012345678901234567890123456789"


def _count_lines(data: bytes) -> int:
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


@pytest.mark.parametrize(
    ("stdout", "msg"),
    [
        (f"{OID} missing\n".encode(), "missing"),
        (f"{OID} blob 10\nab\n".encode(), "short read"),
        (f"{OID} blob 2\nabX".encode(), "bad terminator"),
    ],
)
def test_req731_cat_file_missing_or_truncated_raises(monkeypatch, stdout, msg):
    calls: list[tuple[tuple[str, ...], bytes | None]] = []

    def fake_git(*args, cwd, check=True, binary=False, input=None, **_kw):
        calls.append((args, input))
        if args[0] == "ls-tree":
            return subprocess.CompletedProcess(
                ["git", *args], 0, f"100644 blob {OID}\ta.py\0".encode(), b""
            )
        assert args[0] == "cat-file"
        return subprocess.CompletedProcess(["git", *args], 0, stdout, b"")

    monkeypatch.setattr(ops, "git", fake_git)
    with pytest.raises(RuntimeError, match=msg):
        ops.tree_line_counts(Path("/nonexistent-repo"), "HEAD", lambda p: True, _count_lines)
    cat_calls = [inp for args, inp in calls if args[0] == "cat-file"]
    assert cat_calls == [f"{OID}\n".encode()]


@pytest.mark.parametrize("rev", ["--output=x", "-x", "--all"])
def test_req731_option_like_rev_starts_no_process(monkeypatch, tmp_path, rev):
    calls: list[object] = []

    def boom(cmd, *a, **kw):
        calls.append(cmd)
        raise AssertionError("no process may start")

    monkeypatch.setattr(ops.subprocess, "run", boom)
    with pytest.raises(ValueError):
        ops.tree_line_counts(tmp_path / "missing", rev, lambda p: True, _count_lines)
    assert calls == []
