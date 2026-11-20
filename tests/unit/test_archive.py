"""A sent-back archive ticket drops its branch and worktree and archives again."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import archive
from beads_orch.app import shared as app_shared
from beads_orch.platform import config, util
from beads_orch.store.tickets import tickets as ticket_repo


def test_archive_failure_output_keeps_error_ahead_of_warnings(monkeypatch, tmp_path):
    error = "✗ change/container-engine: workspace-doctor/spec.md: MODIFIED omits scenario(s)"
    warnings = "⚠ [WARNING] unrelated warning\n" * 200
    monkeypatch.setattr(archive.C, "general", {}, raising=False)
    monkeypatch.setattr(
        archive,
        "sh",
        lambda *a, **k: SimpleNamespace(returncode=1, stdout=error + "\n" + warnings, stderr=""),
    )

    ok, output = archive._run(["openspec", "validate", "--all"], tmp_path)

    assert not ok
    assert error in output
    assert "[WARNING]" not in output


def setup(monkeypatch, tmp_path, fail):
    """Patch git; `fail` is the set of git subcommands that fail and leave their target behind."""
    wt = tmp_path / "wt"
    wt.mkdir()
    calls = []

    def fake_git(*a, **k):
        calls.append(a)
        if a[0] in fail:
            return SimpleNamespace(returncode=1, stderr="locked")
        if a[0] == "worktree" and a[1] == "remove":
            wt.rmdir()
        if a[0] == "rev-parse":  # the branch is gone unless its deletion failed
            return SimpleNamespace(returncode=0 if "branch" in fail else 1, stderr="")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(archive, "repo_path", lambda db: Path("/repo"))
    monkeypatch.setattr(archive, "wt_path", lambda db, tid: wt)
    monkeypatch.setattr(archive, "log", lambda *a: None)
    monkeypatch.setattr(archive, "git", fake_git)
    s = {"index": {}, "tickets": {}}
    repo = ticket_repo(s)
    repo.put(
        repo.ticket("r", "r-1").evolve(branch="feature/r-1", sent_back={"tree": "t", "base": "b"})
    )
    return s, repo, wt, calls


def test_sent_back_archive_ticket_drops_branch_and_worktree(monkeypatch, tmp_path):
    s, repo, wt, calls = setup(monkeypatch, tmp_path, set())
    assert archive._drop_sent_back("r", "r-1", s)
    assert ("worktree", "remove", "--force", str(wt)) in calls
    assert ("branch", "-D", "feature/r-1") in calls
    assert repo.ticket("r", "r-1").sent_back is None  # stored as a cleared field

    calls.clear()
    assert archive._drop_sent_back("r", "r-1", s)  # nothing sent back: leaves everything alone
    assert calls == []


@pytest.mark.parametrize("failing", ["worktree", "branch"])
def test_failed_cleanup_keeps_the_marker_and_stops_the_pass(monkeypatch, tmp_path, failing):
    s, repo, wt, calls = setup(monkeypatch, tmp_path, {failing})
    assert not archive._drop_sent_back("r", "r-1", s)
    assert repo.ticket("r", "r-1").sent_back

    reached = []
    monkeypatch.setattr(archive, "spec_ref", lambda i, db: SimpleNamespace(repo="r", path="p/x"))
    monkeypatch.setattr(archive.openspec, "change_name", lambda p: "x")
    monkeypatch.setattr(archive, "ticket_worktree", lambda *a: reached.append(1))
    archive.process_archive("r", {"id": "r-1"}, None, None, s)
    assert reached == [] and repo.ticket("r", "r-1").sent_back


def test_req101_i_adopted_foreign_branch_is_never_deleted_on_first_dispatch(monkeypatch, tmp_path):
    """An archive ticket without a local record, whose Beads record names another ticket's
    existing branch and holds sent_back, deletes no branch (REQ-101 (i), R-183)."""
    calls = []

    def fake_git(*a, **k):
        calls.append(a)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(util, "git", fake_git)
    monkeypatch.setattr(config, "repo_path", lambda db: Path("/repo"))
    monkeypatch.setattr(archive, "repo_path", lambda db: Path("/repo"))
    monkeypatch.setattr(archive, "wt_path", lambda db, tid: tmp_path / "absent")
    monkeypatch.setattr(archive, "log", lambda *a: None)
    monkeypatch.setattr(archive, "git", fake_git)
    s = {"index": {}, "tickets": {}}
    orch = {"v": 1, "branch": "feature/r-2-other", "sent_back": {"tree": "t", "base": "b"}}

    app_shared.adopt(s, "r", {"id": "r-1", "metadata": {"orch": orch}})
    assert archive._drop_sent_back("r", "r-1", s)

    assert s["tickets"]["r:r-1"]["branch"] is None
    assert not [c for c in calls if c[:2] == ("branch", "-D")]


def test_archived_how_page_links_point_at_the_living_spec(tmp_path):
    """A how page that links the delta spec of an archived change links the living spec."""
    (tmp_path / "openspec/changes/archive/2026-11-05-flaky-debt").mkdir(parents=True)
    page = tmp_path / "docs/guide/how/flaky-debt.md"
    page.parent.mkdir(parents=True)
    page.write_text(
        "See [the spec](../../../openspec/changes/flaky-debt/specs/flaky-debt/spec.md#req-1)\n"
        "and [again][s].\n\n"
        "[s]: ../../../openspec/changes/flaky-debt/specs/flaky-debt/spec.md\n"
        "[other]: ../../../openspec/changes/flaky-debt-other/specs/x/spec.md\n",
        encoding="utf-8",
    )

    assert archive.rewrite_links(tmp_path, "flaky-debt", ["docs/guide/how/flaky-debt.md"]) == [
        "docs/guide/how/flaky-debt.md"
    ]

    assert page.read_text(encoding="utf-8") == (
        "See [the spec](../../../openspec/specs/flaky-debt/spec.md#req-1)\n"
        "and [again][s].\n\n"
        "[s]: ../../../openspec/specs/flaky-debt/spec.md\n"
        "[other]: ../../../openspec/changes/flaky-debt-other/specs/x/spec.md\n"
    )


def test_archived_links_to_other_change_files_point_into_the_archive_folder(tmp_path):
    """Links to proposal, design or tasks of an archived change point at its archive folder."""
    (tmp_path / "openspec/changes/archive/2026-11-05-flaky-debt").mkdir(parents=True)
    page = tmp_path / "docs/guide/how/flaky-debt.md"
    page.parent.mkdir(parents=True)
    page.write_text("[p](../../../openspec/changes/flaky-debt/proposal.md)\n", encoding="utf-8")

    archive.rewrite_links(tmp_path, "flaky-debt", ["docs/guide/how/flaky-debt.md"])

    assert page.read_text(encoding="utf-8") == (
        "[p](../../../openspec/changes/archive/2026-11-05-flaky-debt/proposal.md)\n"
    )


def test_links_inside_code_are_examples_and_stay_as_written(tmp_path):
    """A real link is rewritten; the same text in inline code or a fence is an example, not one."""
    (tmp_path / "openspec/changes/archive/2026-11-05-flaky-debt").mkdir(parents=True)
    page = tmp_path / "docs/guide/how/flaky-debt.md"
    page.parent.mkdir(parents=True)
    literal = "[spec](../../../openspec/changes/flaky-debt/specs/flaky-debt/spec.md)"
    page.write_text(
        f"Real: {literal}\n\n"
        f"Inline: `{literal}` and ``{literal}``.\n\n"
        f"```markdown\n{literal}\n```\n\n"
        f"~~~\n{literal}\n~~~\n",
        encoding="utf-8",
    )

    assert archive.rewrite_links(tmp_path, "flaky-debt", ["docs/guide/how/flaky-debt.md"]) == [
        "docs/guide/how/flaky-debt.md"
    ]

    rewritten = "[spec](../../../openspec/specs/flaky-debt/spec.md)"
    assert page.read_text(encoding="utf-8") == (
        f"Real: {rewritten}\n\n"
        f"Inline: `{literal}` and ``{literal}``.\n\n"
        f"```markdown\n{literal}\n```\n\n"
        f"~~~\n{literal}\n~~~\n"
    )


@pytest.fixture
def synced(monkeypatch, tmp_path):
    """process_archive up to the archive command, with the base sync replaced by `state`."""
    order: list[str] = []
    st = {"state": "merged"}
    folder = tmp_path / "p" / "x"
    folder.mkdir(parents=True)
    (folder / archive.openspec.MARKER).write_text("")
    monkeypatch.setattr(archive, "spec_ref", lambda i, db: SimpleNamespace(repo="r", path="p/x"))
    monkeypatch.setattr(archive.openspec, "change_name", lambda p: "x")
    monkeypatch.setattr(archive.openspec, "capabilities", lambda f: [])
    monkeypatch.setattr(archive, "ticket_worktree", lambda *a: (tmp_path, "feature/r-1"))
    monkeypatch.setattr(archive, "change_of", lambda *a: SimpleNamespace(key="k"))
    monkeypatch.setattr(archive, "ticket_base", lambda *a: "feature/change")
    monkeypatch.setattr(archive, "base_of", lambda db: "develop")
    monkeypatch.setattr(archive, "log", lambda *a: None)
    monkeypatch.setattr(archive, "claimed", lambda db, tid: order.append("claim") or True)
    monkeypatch.setattr(
        archive, "sync_integration", lambda *a: order.append("sync") or (st["state"], [])
    )
    monkeypatch.setattr(
        archive, "merge_base_into", lambda *a, **k: order.append("pull") or ("merged", [])
    )
    monkeypatch.setattr(archive.C, "repos", {"r": {}}, raising=False)
    monkeypatch.setattr(
        archive, "_run", lambda cmd, cwd: order.append("archive") or (False, "stop")
    )
    monkeypatch.setattr(archive, "_go", lambda *a, **k: True)
    return order, st


def test_archive_syncs_the_base_before_archiving(synced):
    order, _ = synced
    archive.process_archive("r", {"id": "r-1"}, None, None, {"index": {}, "tickets": {}})
    assert order == ["sync", "pull", "claim", "archive"]


@pytest.mark.parametrize("state", ["conflict", "retry"])
def test_base_conflict_at_archive_waits_like_a_ticket_merge(synced, state):
    order, st = synced
    st["state"] = state
    archive.process_archive("r", {"id": "r-1"}, None, None, {"index": {}, "tickets": {}})
    assert order == ["sync"]
