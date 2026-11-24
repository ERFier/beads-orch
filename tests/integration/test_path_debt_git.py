"""`ops.tree_sources` at an older revision for the path-debt detector (REQ-743, ADR-0173).

The rest of the helper's behaviour is covered by test_boundary_debt.py and
test_boundary_debt_edges.py (REQ-737); only the rev-selection case is added here.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops

pytestmark = pytest.mark.component("git")


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return p.stdout.strip()


def test_req743_reads_the_named_revision_not_head(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "src" / "a.py").write_text("a = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "one")
    first = _git(repo, "rev-parse", "HEAD")
    (repo / "src" / "a.py").write_text("a = 2\n")
    (repo / "src" / "b.py").write_text("b = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "two")
    assert ops.tree_sources(repo, first, ["src"]) == ({"src/a.py": "a = 1\n"}, [])
    assert set(ops.tree_sources(repo, "HEAD", ["src"])[0]) == {"src/a.py", "src/b.py"}
