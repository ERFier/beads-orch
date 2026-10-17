"""Prompt rendering: $ORCH is the orch-agent wrapper name, nothing of orch's Python (ADR-0007)."""

from __future__ import annotations

from beads_orch import agents

# --- result_path and $RESULT_PATH (ADR-0017) -------------------------------------------------


# --- worktree_changed (REQ-73) -------------------------------------------------------------


def test_worktree_changed_untracked_and_clean(tmp_path):
    repo = _repo(tmp_path / "repo")
    assert agents.worktree_changed(repo) is False
    (repo / "f.txt").write_text("x")
    assert agents.worktree_changed(repo) is True


def test_worktree_changed_subdir_and_plain_dir_are_not_changed(tmp_path):
    repo = _repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    (repo / "sub" / "f.txt").write_text("x")
    assert agents.worktree_changed(repo / "sub") is False
    plain = tmp_path / "plain"
    plain.mkdir()
    assert agents.worktree_changed(plain) is False


def _repo(path):
    import subprocess

    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path
