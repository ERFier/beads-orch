"""REQ-533 and REQ-534: hostile phase files and gate-script markers (ADR-0108)."""

from __future__ import annotations

import subprocess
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


def test_req534_symlink_replaces_file(repo, tmp_path):
    target = tmp_path / "outside.txt"
    target.write_text("begin leaked\nend leaked 0\n")
    cmd = f'rm -f "$ORCH_GATE_PHASES"; ln -s {target} "$ORCH_GATE_PHASES"'
    (rc, *_), phases = _run(repo, cmd)
    assert rc == 0 and phases is None
    assert target.read_text() == "begin leaked\nend leaked 0\n"


def test_req534_file_grows_past_limit(repo):
    # ~1 MiB of valid lines while the gate runs: orch keeps at most 50 phases and never fails.
    cmd = (
        'i=0; while [ $i -lt 40000 ]; do echo "begin p$i"; i=$((i+1)); done >> "$ORCH_GATE_PHASES"'
    )
    (rc, *_), phases = _run(repo, cmd)
    assert rc == 0
    assert phases is not None and len(phases) == 50
    assert phases[0]["name"] == "p0"


def test_req534_names_only_pattern_decides(repo, tmp_path, capsys):
    lines = [
        "begin ;touch pwned",
        "begin a|b",
        "begin `touch pwned`",
        "begin $(touch pwned)",
        "begin a b",
        "begin ..",
        "begin ../x",
        "begin -rf",
        "begin TEST:x",
    ]
    body = "".join(line + "\\n" for line in lines)
    cmd = f"printf '{body}' | sed \"s/'/'/\" >> \"$ORCH_GATE_PHASES\""
    (rc, *_), phases = _run(repo, cmd)
    assert rc == 0
    assert [p["name"] for p in phases] == ["..", "../x", "-rf", "TEST:x"]
    assert not list(repo.rglob("pwned")) and not Path("pwned").exists()
    assert not (tmp_path / "pwned").exists()
    assert "dropped 5 lines" in capsys.readouterr().out


def test_req534_hostile_bytes_in_file(repo):
    cmd = (
        "printf 'begin nul\\000x\\nbegin cr\\r\\nbegin bad\\377\\nbegin ok\\nend ok 0\\n'"
        ' >> "$ORCH_GATE_PHASES"; head -c 300000 /dev/zero | tr "\\0" "x" >> "$ORCH_GATE_PHASES"'
    )
    (rc, *_), phases = _run(repo, cmd)
    assert rc == 0
    assert _brief(phases) == [("ok", 0)]


@pytest.mark.parametrize("target", ["file", "dir"])
@pytest.mark.parametrize("rc_want", [0, 3])
def test_req534_phase_file_or_dir_removed_mid_run(repo, target, rc_want):
    victim = '"$ORCH_GATE_PHASES"' if target == "file" else '"$(dirname "$ORCH_GATE_PHASES")"'
    check = '[ -d "$(dirname "$ORCH_GATE_PHASES")" ] || exit 99; ' if target == "file" else ""
    cmd = f'printf "begin a\\n" >> "$ORCH_GATE_PHASES"; rm -rf {victim}; {check}exit {rc_want}'
    (rc, *_), _phases = _run(repo, cmd)
    assert rc == rc_want


def test_req534_same_result_with_and_without_phases(repo, tmp_path, capsys):
    flag = tmp_path / "flag"
    cmd = f"[ ! -e {flag} ] || printf 'begin $(x)\\nbegin a\\nend a 0\\n' >> \"$ORCH_GATE_PHASES\""
    plain: dict = {}
    marked: dict = {}
    assert gates.run_gate("db", _issue(cmd), str(repo), st=plain)[0]
    assert "dropped" not in capsys.readouterr().out
    flag.write_text("x")
    assert gates.run_gate("db", _issue(cmd), str(repo), st=marked)[0]
    assert "dropped 1 lines" in capsys.readouterr().out
    assert plain["gate_ok"] == marked["gate_ok"]


def _script(tmp_path, setup, check, *, phases=True, pre=""):
    status = tmp_path / "status"
    ph = tmp_path / "phases"
    marker = tmp_path / "main-ran"
    env = {"PATH": "/usr/bin:/bin", "ORCH_GATE_STATUS": str(status)}
    if phases:
        env["ORCH_GATE_PHASES"] = str(ph)
    script = pre + gate_adapter.gate_script(setup, f"touch {marker}", check)
    done = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
    word = status.read_text() if status.exists() else ""
    raw = ph.read_text() if ph.exists() else ""
    return done, word, raw, marker.exists()


def test_req533_failing_setup_writes_end_and_status(tmp_path):
    touched = tmp_path / "check-ran"
    done, word, raw, main = _script(tmp_path, "(exit 4)", f"touch {touched}")
    assert done.returncode == 4, done.stderr
    assert word == "setup"
    assert raw == "begin setup\nend setup 4\n"
    assert not touched.exists() and not main


@pytest.mark.parametrize(
    "setup,check,rc,word",
    [
        ("(exit 4)", "true", 4, "setup"),
        ("true", "true", 0, ""),
        ("true", "(exit 5)", 5, "check"),
    ],
)
def test_req533_script_with_phases_unset(tmp_path, setup, check, rc, word):
    done, got, _raw, main = _script(tmp_path, setup, check, phases=False, pre="set -u\n")
    assert done.returncode == rc, done.stderr
    assert got == word
    assert main == (rc == 0)
