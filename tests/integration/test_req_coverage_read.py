"""REQ-676: the coverage readers read regular files only, against real git (ADR-0150)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops
from beads_orch.app import dispatch as app_dispatch
from beads_orch.app import gitops

pytestmark = pytest.mark.component("runner")

FOLDER = "openspec/changes/c1"
FULL = "Coverage: a1 full\n"
PARTIAL = "Coverage: a1 partial: rest\n"
NOT_REGULAR = f"proposal coverage not readable: {FOLDER}/proposal.md is not a regular file"


def _git(repo: Path, *args: str, stdin: str | None = None) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    r = subprocess.run(
        ["git", *args], cwd=repo, input=stdin, capture_output=True, text=True, check=True, env=env
    )
    return r.stdout.strip()


def _write(repo: Path, rel: str, text: str, mode: int = 0o644) -> None:
    p = repo / FOLDER / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(mode)


def _build(repo: Path, kind: str) -> str:
    if kind == "dir":
        _write(repo, "proposal.md/Coverage: a1 full", "x\n")
    elif kind == "symlink":
        try:
            (repo / FOLDER).mkdir(parents=True, exist_ok=True)
            (repo / FOLDER / "proposal.md").symlink_to("Coverage: a1 full")
        except (OSError, NotImplementedError):
            pytest.skip("platform cannot create symbolic links")
    elif kind == "submodule":
        _write(repo, "spec.md", PARTIAL)
        _git(repo, "add", "-A")
        oid = _git(repo, "rev-parse", "HEAD")
        _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{oid},{FOLDER}/proposal.md")
        _git(repo, "commit", "-q", "-m", kind)
        return _git(repo, "rev-parse", "HEAD")
    elif kind == "regular":
        _write(repo, "proposal.md", FULL)
    elif kind == "executable":
        _write(repo, "proposal.md", FULL, 0o755)
    if kind in ("dir", "symlink", "specpartial"):
        _write(repo, "spec.md", PARTIAL)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", kind)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "core.symlinks", "true")
    _git(r, "commit", "-q", "--allow-empty", "-m", "base")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: r)
    monkeypatch.setattr("beads_orch.adapters.git.ops.ref_dir", lambda db: r)
    monkeypatch.setattr("beads_orch.app.gitops.ref_dir", lambda db: r)
    monkeypatch.setattr(
        app_dispatch,
        "active_proposal",
        lambda s, db: {"ticket": "t1", "candidates": ["a1"], "folder": FOLDER},
    )
    return r


@pytest.mark.parametrize(
    ("kind", "refused", "text"),
    [
        ("dir", True, None),
        ("symlink", True, None),
        ("submodule", True, None),
        ("regular", False, FULL),
        ("executable", False, FULL),
        ("specpartial", False, PARTIAL),
    ],
)
def test_req676_real_git_entry_kinds(repo, kind, refused, text):
    commit = _build(repo, kind)
    why = gitops._proposal_coverage("db", "t1", {}, commit)
    got = ops.change_proposal_text("db", {"commit": commit, "change": f"db:{FOLDER}"})
    if refused:
        assert why is not None
        assert why.startswith(NOT_REGULAR)
        assert got is None
    else:
        assert why is None
        assert got == text
