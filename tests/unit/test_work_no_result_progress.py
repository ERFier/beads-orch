"""A run that ends without a result commits its edits, so update_checkout accepts the worktree."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app.kinds import work


@pytest.mark.parametrize(
    ("review", "merging", "unmerged", "committed"),
    [
        (False, False, [], True),
        (True, False, [], False),
        (False, True, [], False),
        (False, False, ["a.py"], False),
    ],
)
def test_no_result_run_commits_work_in_progress_on_the_ticket_branch(
    monkeypatch, review, merging, unmerged, committed
):
    calls = []
    monkeypatch.setattr(
        work, "git", lambda *a, **k: SimpleNamespace(returncode=0 if merging else 1)
    )
    monkeypatch.setattr(work, "unmerged_paths", lambda p: unmerged)
    monkeypatch.setattr(work, "commit_all", lambda *a, **k: calls.append((a, k)))
    work._save_progress("/wt", "t-1", "question asked", review)
    assert bool(calls) is committed
    if committed:
        assert calls[0][0][1] == (
            "Work in progress on t-1 (run ended without a result: question asked)"
        )
        assert calls[0][1] == {"allow_empty": True}  # an unchanged worktree is marked too
