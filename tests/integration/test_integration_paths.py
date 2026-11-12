"""kinds._integration_paths reads the paths an integration branch changed, with real git."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

from beads_orch.app.kinds import plan


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@x", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def test_integration_paths_lists_files_changed_against_the_base(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q", "-b", "develop")
    (tmp_path / "a.txt").write_text("a")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "checkout", "-q", "-b", "feature/x")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "x.py").write_text("x")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "change")
    monkeypatch.setattr("beads_orch.adapters.git.ops.ref_dir", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.gitops.ref_dir", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    rec = SimpleNamespace(key="db:openspec/changes/x", integration_branch="feature/x")
    assert plan._integration_paths("db", rec) == {"src/x.py"}
    rec.integration_branch = "feature/missing"
    assert plan._integration_paths("db", rec) == set()
