"""REQ-251 and REQ-252: every gate run has its own temp dir, and gate reuse keeps working.

The gate gets TMPDIR, TEMP and TMP pointing into a fresh directory under `[workspace]
temp_root`, only through the environment; the directory and orch's own gate files in it are
gone after the run, also when the gate is killed at its deadline (ADR-0042, beads-orch-12f6).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.platform.config import C
from tests.integration.test_req_gate_reuse import _git, _issue

pytestmark = pytest.mark.component("gate")


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "r"
    p.mkdir()
    _git(p, "init", "-q")
    (p / "a.txt").write_text("a\n")
    _git(p, "add", "a.txt")
    _git(p, "commit", "-qm", "init")
    return p


@pytest.fixture
def roots(monkeypatch, tmp_path):
    """(temp_root, system temp dir): both fresh and empty; the system one is orch's own."""
    root, system = tmp_path / "ws-tmp", tmp_path / "system-tmp"
    system.mkdir()
    monkeypatch.setattr(C, "tmp_root", root, raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(system))
    monkeypatch.setenv("TMPDIR", str(system))
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"timeout_s": 1}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return root, system


def _seen(log: Path) -> list[list[str]]:
    return [line.split() for line in log.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("setup", ["", "true"])
def test_req251_killed_gate_leaves_no_temp_entry(roots, repo, tmp_path, setup):
    root, system = roots
    C.repos["db"]["gate_setup"] = setup
    log = tmp_path / "seen.txt"
    cmd = (
        f'echo "$TMPDIR" "$TEMP" "$TMP" "${{ORCH_GATE_STATUS:-none}}" > {log}; '
        'mkdir -p "$TMPDIR/pytest-of-x/pytest-0" && touch "$TMPDIR/pytest-of-x/pytest-0/f"; '
        "sleep 30"
    )
    ok, why, _kind = gates.run_gate("db", _issue(cmd), str(repo))
    assert not ok and "timed out" in why
    [[tmpdir, temp, tmp, status]] = _seen(log)
    assert tmpdir == temp == tmp
    run_dir = Path(tmpdir).parent
    assert run_dir.parent == root and run_dir.name.startswith("gate-")
    if setup:
        assert Path(status).parent == run_dir
    assert not run_dir.exists()
    assert list(root.iterdir()) == []
    assert list(system.iterdir()) == []
    assert not any(repo.glob("**/pytest-of-x"))


def test_req251_merge_gate_files_live_in_the_run_dir(roots, repo, tmp_path):
    root, system = roots
    C.general["timeout_s"] = 60
    log = tmp_path / "seen.txt"
    cmd = f'echo "$TMPDIR" "$ORCH_GATE_CHANGED" "$ORCH_GATE_REPORT" > {log}'
    C.repos["db"]["test_command"] = cmd
    ok, _why, _kind = gates.run_gate("db", {"id": "t-1"}, str(repo), merge=True)
    assert ok
    [[tmpdir, changed, report]] = _seen(log)
    files_dir = Path(changed).parent
    assert files_dir == Path(report).parent
    assert files_dir.parent == root and files_dir.name.startswith("files-")
    assert Path(changed).name.startswith("orch-gate-changed-")
    assert Path(report).name.startswith("orch-gate-report-")
    assert Path(tmpdir).parent.parent == root and Path(tmpdir).parent != files_dir
    assert list(root.iterdir()) == []
    assert list(system.iterdir()) == []


def test_req252_reuse_survives_a_new_temp_dir_per_run(roots, repo, tmp_path):
    root, _system = roots
    C.general["timeout_s"] = 60
    log = tmp_path / "seen.txt"
    i = _issue(f'echo "$TMPDIR" >> {log}')
    tree = gate_adapter.gate_tree(str(repo))
    first: dict = {}
    second: dict = {}
    assert gates.run_gate("db", i, str(repo), st=first)[0]
    assert gates.run_gate("db", i, str(repo), st=second)[0]
    runs = _seen(log)
    assert len(runs) == 2 and runs[0] != runs[1]
    assert all(Path(r[0]).parent.parent == root for r in runs)
    # Same tree, same fingerprint: the path reaches neither the command text nor gate_setup.
    assert first["gate_ok"]["tree"] == second["gate_ok"]["tree"] == tree
    assert first["gate_ok"]["fingerprint"] == second["gate_ok"]["fingerprint"]
    assert gates.run_gate("db", i, str(repo), st=first)[0]
    assert len(_seen(log)) == 2  # reused, not run
    assert gate_adapter.gate_tree(str(repo)) == tree
    assert _git(repo, "status", "--porcelain") == ""
    assert list(root.iterdir()) == []
