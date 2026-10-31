"""`orch config show` selects by repo, role and ticket and writes nothing (REQ-450, REQ-452)."""

from __future__ import annotations

import subprocess
import sys

from beads_orch.config import C
from beads_orch.loop import _acquire_lock
from tests.conftest import git, run_with_deadline

RULES = """
[[repos.csaf-toolkit.gate_rules]]
name = "docs"
paths = ["docs/**"]
command = "make docs"
"""
TOOLKIT = "csaf-toolkit"


def setup(ws, label="role:impl-simple"):
    """A ticket of csaf-toolkit with a branch that changed docs/a.md, and a `docs` gate rule."""
    toml = ws.sys / "orch.toml"
    text = (
        toml.read_text(encoding="utf-8")
        .replace("[general]\n", '[general]\ngate_shell = ["bash", "-lc"]\n', 1)
        .replace("max_attempts = 2", "max_attempts = 5", 1)
    )
    toml.write_text(text + RULES, encoding="utf-8")
    tid = ws.bd(TOOLKIT, "create", "Docs change", "-l", label)["id"]
    repo = ws.root / TOOLKIT
    git("switch", "-qc", f"feature/{tid}-docs-change", "develop", cwd=repo)
    (repo / "docs").mkdir()
    (repo / "docs" / "a.md").write_text("a\n", encoding="utf-8")
    git("add", "docs", cwd=repo)
    git("commit", "-qm", "Change docs", cwd=repo)
    git("switch", "-q", "develop", cwd=repo)
    return tid


def show(ws, *args):
    return run_with_deadline(
        [sys.executable, "-m", "beads_orch", "config", "show", *args],
        timeout=60,
        what=f"orch config show {args}",
        cwd=ws.sys,
    )


def test_req450_ticket_selection(workspace):
    ws = workspace()
    tid = setup(ws)
    r = show(ws, "--ticket", tid)
    assert r.returncode == 0, r.stderr
    keys = [line.split(" = ")[0] for line in r.stdout.splitlines() if " = " in line]
    assert any(k.startswith("repos.csaf-toolkit.") for k in keys)
    assert not any(k.startswith("repos.csaf-pipeline.") for k in keys)
    assert any(k.startswith("roles.impl-simple.") for k in keys)
    assert not any(k.startswith("roles.review.") for k in keys)
    gate = next(x for x in r.stdout.splitlines() if x.startswith("component gate attempt:"))
    assert "rules docs" in gate and "make docs" in gate


def test_req450_conflicting_selector(workspace):
    ws = workspace()
    tid = setup(ws)
    r = show(ws, "--ticket", tid, "--role", "review")
    assert r.returncode == 2
    assert "impl-simple" in r.stderr and "review" in r.stderr


def test_req450_unknown_repo(workspace):
    ws = workspace()
    r = show(ws, "--repo", "nope")
    assert r.returncode == 2
    assert "csaf-toolkit" in r.stderr and "csaf-pipeline" in r.stderr


def test_req450_only_differences(workspace):
    ws = workspace()
    setup(ws)
    r = show(ws, "--diff")
    assert r.returncode == 0, r.stderr
    assert "general.max_attempts = 5" in r.stdout
    assert "general.gate_shell" not in r.stdout


def test_req450_hostile_role_label(workspace):
    ws = workspace()
    tid = setup(ws, "role:$(touch x)")
    r = show(ws, "--ticket", tid)
    assert r.returncode == 2
    assert "no configured role" in r.stderr
    assert not (ws.sys / "x").exists() and not (ws.root / TOOLKIT / "x").exists()


def snapshot(ws):
    state = ws.sys / ".orchestra" / "state.json"
    refs = subprocess.run(
        ["git", "for-each-ref"],
        cwd=ws.root / TOOLKIT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    db = (ws.root / TOOLKIT / ".beads" / "db.json").read_bytes()
    return (state.read_bytes() if state.exists() else None, db, refs)


def test_req452_beside_the_dispatcher(workspace):
    ws = workspace()
    tid = setup(ws)
    (ws.sys / ".orchestra").mkdir(exist_ok=True)
    (ws.sys / ".orchestra" / "state.json").write_text("{}", encoding="utf-8")
    before = snapshot(ws)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    release = _acquire_lock(C.data / "orch.lock")
    try:
        r = show(ws, "--ticket", tid)
    finally:
        release()
    assert r.returncode == 0, r.stderr
    assert snapshot(ws) == before
