"""Id scans over local branches of temporary offline git repositories."""

from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.config import C
from beads_orch.state import IdNumber
from beads_orch.util import git


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git("init", "-q", "-b", "develop", cwd=tmp_path)
    git("config", "user.email", "t@example.com", cwd=tmp_path)
    git("config", "user.name", "T", cwd=tmp_path)
    git("config", "commit.gpgsign", "false", cwd=tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "initial", cwd=tmp_path)
    for branch in ("feature/one", "docs/two"):
        git("branch", branch, cwd=tmp_path)
    monkeypatch.setattr(
        C,
        "repos",
        {
            "db": {
                "adr_dir": "docs/adr",
                "security_dir": "docs/security",
                "decisions_file": "docs/decisions.md",
                "base_branch": "develop",
            }
        },
        raising=False,
    )
    monkeypatch.setattr(gitops, "repo_path", lambda db: tmp_path)
    return tmp_path


def commit(repo, branch, path, text):
    git("checkout", "-q", branch, cwd=repo)
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    git("add", path, cwd=repo)
    git("commit", "-q", "-m", "ids", cwd=repo)


def test_req288_id_on_another_branch(repo):
    commit(repo, "develop", "docs/decisions.md", "REQ-12 REQ-40\n")
    commit(repo, "feature/one", "docs/security/model.md", "REQ-50 REQ-0052\n")
    commit(repo, "docs/two", "docs/adr/0001-x.md", "REQ-42\n")
    assert gitops.id_scan("db", "REQ-") == (
        {
            "refs/heads/develop": IdNumber(40, 2),
            "refs/heads/feature/one": IdNumber(52, 4),
            "refs/heads/docs/two": IdNumber(42, 2),
        },
        IdNumber(52, 4),
    )


def test_req288_adr_file_name_without_id_text(repo):
    commit(repo, "feature/one", "docs/adr/0007-x.md", "A decision without an id.\n")
    assert gitops.id_scan("db", "ADR-") == (
        {"refs/heads/feature/one": IdNumber(7, 4)},
        IdNumber(7, 4),
    )


def test_req288_ids_outside_configured_paths_are_ignored(repo):
    commit(repo, "feature/one", "openspec/changes/example.md", "REQ-999\n")
    commit(repo, "develop", "docs/decisions.md", "REQ-40\n")
    assert gitops.id_scan("db", "REQ-") == (
        {"refs/heads/develop": IdNumber(40, 2)},
        IdNumber(40, 2),
    )


def test_scan_no_match_anywhere(repo):
    assert gitops.id_scan("db", "REQ-") == ({}, None)


def test_req290_unreadable_branches(repo, monkeypatch):
    non_repo = repo.with_name(repo.name + "-not-a-repo")
    non_repo.mkdir()
    monkeypatch.setattr(gitops, "repo_path", lambda db: non_repo)
    with pytest.raises(RuntimeError) as error:
        gitops.id_scan("db", "REQ-")
    message = str(error.value)
    assert message.startswith("ids: cannot read the branches of db: ")
    assert len(message.splitlines()) == 1
