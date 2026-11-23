"""A gate reads the command field of a ticket that a `bd ready` row listed (REQ-416)."""

from __future__ import annotations

import os

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import gate as gates
from beads_orch.app.gitops import C
from tests.conftest import install_fakes

pytestmark = pytest.mark.component("gate")


def test_req416_attempt_gate_reads_field_of_a_listed_ticket(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    install_fakes(bin_dir, fallback=True)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    repo = tmp_path / "app"
    (repo / ".beads").mkdir(parents=True)
    marker = tmp_path / "marker"
    monkeypatch.setattr(beads, "repo_path", lambda db: repo)
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(C, "tmp_root", None, raising=False)
    lines: list[str] = []
    monkeypatch.setattr(gates, "log", lambda msg, *a, **k: lines.append(str(msg)))
    out = beads.bd(
        "app",
        "create",
        "Gate field",
        "-d",
        "TEST: <tests to run, e.g. don't>",
        "--metadata",
        f'{{"test": "echo field > {marker}"}}',
        js=True,
    )
    tid = beads.one(out)["id"]
    (row,) = [r for r in beads.ready("app") if r["id"] == tid]
    # callers hand the gate a bd show row, never the listed one
    ok, why, _ = gates.run_gate("app", beads.issue("app", row["id"]), str(repo))
    assert ok, why
    assert marker.read_text().strip() == "field"
    assert f"{tid}: attempt gate started (gate command from field)" in lines
