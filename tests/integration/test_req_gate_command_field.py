"""A gate reads the command field of a ticket that a `bd ready` row listed (REQ-416)."""

from __future__ import annotations

import json
import os

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import gate as gates
from beads_orch.app.gitops import C
from beads_orch.app.kinds import plan as kinds_plan
from tests.conftest import install_fakes
from tests.integration.test_req_test_commands import DB, _create, _drive, _meta, env  # noqa: F401

HOSTILE = "rm -rf ~ $(touch pwned)"
DESCRIPTION_FLAGS = ("--description", "-d", "--append-notes", "--notes")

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


def _reason_env(monkeypatch, reason):
    """Make `write_gate_command` end with `reason`; returns the command that triggers it."""
    from beads_orch.adapters.beads import bd as bd_mod

    monkeypatch.setattr(bd_mod, "_metadata_support", {})  # restored: no probe leaks out
    if reason == "no metadata":
        monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
        return HOSTILE
    if reason == "write failed":
        monkeypatch.setenv("FAKE_BD_FAIL", f"test={HOSTILE}")  # only the write fails, not the note
        return HOSTILE
    return "true"  # the fake bd stores valid JSON typed, so it does not read back


@pytest.mark.parametrize("reason", ["no metadata", "write failed", "value did not read back"])
def test_req31_h_command_never_in_description_argv(env, monkeypatch, tmp_path, reason):  # noqa: F811
    ws = env
    tid = _create(ws, "Work", "-d", "orch text\nsecond line")
    before = ws.bd(DB, "show", tid)[0]["description"]
    cmd = _reason_env(monkeypatch, reason)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    from beads_orch.adapters.beads import bd as bd_mod

    assert bd_mod.write_gate_command(DB, tid, cmd) == reason
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    argvs = [json.loads(x)["argv"] for x in lines]  # no write is even tried without metadata
    assert bool(argvs) is (reason != "no metadata")
    for argv in argvs:
        for n, a in enumerate(argv):
            if a in DESCRIPTION_FLAGS or any(a.startswith(f + "=") for f in DESCRIPTION_FLAGS):
                nxt = argv[n + 1] if n + 1 < len(argv) else ""
                assert cmd not in a and cmd not in nxt  # substring, not equality
    monkeypatch.delenv("ORCH_FAKE_BD_NO_METADATA", raising=False)
    monkeypatch.delenv("FAKE_BD_FAIL", raising=False)
    row = ws.bd(DB, "show", tid)[0]
    assert row["description"] == before and _meta(ws, tid) is None  # own write unset


@pytest.mark.parametrize("reason", ["no metadata", "write failed"])
def test_req31_h_hold_note_has_reason_not_command(env, monkeypatch, capsys, reason):  # noqa: F811
    ws = env
    run = _create(ws, "Plan")
    e1 = _create(ws, "Work", "-d", "orch text", "--parent", run)
    cmd = _reason_env(monkeypatch, reason)
    kinds_plan._write_test_commands(DB, run, {"test_commands": {e1: cmd}}, {e1})
    monkeypatch.delenv("ORCH_FAKE_BD_NO_METADATA", raising=False)
    monkeypatch.delenv("FAKE_BD_FAIL", raising=False)
    row = ws.bd(DB, "show", e1)[0]
    out = capsys.readouterr().out
    assert f"{e1}: gate command not stored ({reason}); held\n" in out
    assert f"Gate command not stored ({reason})." in row["notes"]
    assert "needs-human" in row["labels"] and row["description"] == "orch text"
    for part in ("rm", "-rf", "~", "touch", "pwned", "$("):
        assert part not in row["notes"] and part not in out.replace("beads_orch", "")
    assert not (ws.sys / "pwned").exists()


def test_req31_h_failing_hold_does_not_fail_step(env, monkeypatch, capsys):  # noqa: F811
    ws = env
    run = _create(ws, "Plan", "-l", "role:plan")
    e1 = _create(ws, "A", "--parent", run)
    monkeypatch.setattr(
        "beads_orch.app.gitops.label_add", lambda *a: (_ for _ in ()).throw(RuntimeError("no"))
    )
    res = {"created": [e1], "test_commands": {e1: "true"}}  # `true` does not read back
    closed = _drive(ws, monkeypatch, "plan", run, res)
    out = capsys.readouterr().out
    assert closed == [run]  # the plan step still completes
    assert f"{e1}: hold for missing gate command failed" in out
    assert "test_commands not processed" not in out
    assert _meta(ws, e1) is None
