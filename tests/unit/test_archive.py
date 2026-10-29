"""A sent-back archive ticket drops its branch and worktree and archives again."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from beads_orch import archive


def test_sent_back_archive_ticket_drops_branch_and_worktree(monkeypatch, tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    calls = []
    monkeypatch.setattr(archive, "repo_path", lambda db: Path("/repo"))
    monkeypatch.setattr(archive, "wt_path", lambda db, tid: wt)
    monkeypatch.setattr(archive, "log", lambda *a: None)
    monkeypatch.setattr(
        archive, "git", lambda *a, **k: calls.append(a) or SimpleNamespace(returncode=0)
    )
    s = {"index": {}, "tickets": {}}
    st = archive.tstate(s, "r", "r-1")
    st.update(branch="feature/r-1", sent_back={"tree": "t", "base": "b"})

    archive._drop_sent_back("r", "r-1", s)
    assert ("worktree", "remove", "--force", str(wt)) in calls
    assert ("branch", "-D", "feature/r-1") in calls
    assert "sent_back" not in st

    calls.clear()
    archive._drop_sent_back("r", "r-1", s)  # nothing sent back: leaves everything alone
    assert calls == []
