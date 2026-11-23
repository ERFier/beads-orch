"""REQ-533 and REQ-534: the phase file offered to every local gate run (ADR-0108)."""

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


@pytest.fixture(autouse=True)
def cfg(monkeypatch, tmp_path):
    system = tmp_path / "system-tmp"
    system.mkdir()
    monkeypatch.setattr(C, "tmp_root", tmp_path / "ws-tmp", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(system))
    monkeypatch.setenv("TMPDIR", str(system))
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"timeout_s": 60}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)


def _run(repo, command, *, setup="", check="", timeout=30):
    got = gate_adapter.stage_run("db", str(repo), setup, command, timeout, check=check)
    return got, gate_adapter.take_readings()[2]


def _brief(phases):
    return [(p["name"], p["rc"]) for p in phases or []]


def test_req533_gate_writes_phases(repo):
    cmd = "printf 'begin lint\\n' >> \"$ORCH_GATE_PHASES\"; sleep 1.5; "
    cmd += "printf 'begin unit\\n' >> \"$ORCH_GATE_PHASES\"; exit 0"
    (rc, *_), phases = _run(repo, cmd)
    assert rc == 0
    assert _brief(phases) == [("lint", None), ("unit", 0)]
    assert phases[0]["end"] == phases[1]["start"]
    assert phases[0]["duration_s"] > 0


def test_req533_gate_writes_nothing(repo):
    (rc, *_), phases = _run(repo, "true")
    assert rc == 0 and phases is None


def test_req533_setup_and_check_marked(repo):
    (rc, _out, setup_failed, check_failed), phases = _run(repo, "true", setup="true", check="true")
    assert (rc, setup_failed, check_failed) == (0, False, False)
    assert _brief(phases) == [("setup", 0), ("check", 0)]


def test_req533_failed_check_is_marked_with_its_code(repo):
    (rc, _out, setup_failed, check_failed), phases = _run(
        repo, "true", setup="true", check="(exit 3)"
    )
    assert (rc, setup_failed, check_failed) == (3, False, True)
    assert _brief(phases) == [("setup", 0), ("check", 3)]


@pytest.mark.parametrize("command", ["true", "exit 1", "sleep 30"])
def test_req533_file_removed(repo, tmp_path, command):
    seen = tmp_path / "seen.txt"
    timeout = 2 if "sleep" in command else 30
    cmd = f'echo "$ORCH_GATE_PHASES" > {seen}; {command}'
    (rc, *_), _phases = _run(repo, cmd, timeout=timeout)
    assert rc == (None if "sleep" in command else int(command != "true"))
    path = Path(seen.read_text().strip())
    assert path.name == "phases" and not path.is_relative_to(repo)
    assert not path.exists()


def test_req534_hostile_line(repo, tmp_path, capsys):
    hostile = "begin $(touch pwned)"
    cmd = f"printf '%s\\n' '{hostile}' 'begin ok' >> \"$ORCH_GATE_PHASES\""
    (rc, *_), phases = _run(repo, cmd)
    assert rc == 0 and _brief(phases) == [("ok", 0)]
    assert not list(repo.rglob("pwned")) and not Path("pwned").exists()
    assert not (tmp_path / "pwned").exists()
    assert "dropped 1 lines" in capsys.readouterr().out


def test_req534_fifo(repo):
    cmd = 'rm -f "$ORCH_GATE_PHASES"; mkfifo "$ORCH_GATE_PHASES"'
    (rc, *_), phases = _run(repo, cmd)
    assert rc == 0 and phases is None


def test_req534_same_fingerprint(repo, tmp_path):
    log = tmp_path / "runs.txt"
    i = _issue(f"echo run >> {log}; printf 'begin a\\n' >> \"$ORCH_GATE_PHASES\"")
    first: dict = {}
    second: dict = {}
    assert gates.run_gate("db", i, str(repo), st=first)[0]
    assert gates.run_gate("db", i, str(repo), st=second)[0]
    assert first["gate_ok"]["fingerprint"] == second["gate_ok"]["fingerprint"]
    assert gates.run_gate("db", i, str(repo), st=first)[0]
    assert len(log.read_text().splitlines()) == 2  # the third call was reused, not run
