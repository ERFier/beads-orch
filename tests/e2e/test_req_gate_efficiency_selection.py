"""REQ-45 (a)-(c): attempt gate selection, merge gate never narrowed, new gate keys validated.

Selection cases call `gates.test_cmd` with a patched config; the config cases run the real
`orch status` against the fake `bd` and `Config.reload_if_changed` on a temporary orch.toml.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.platform.config import Config

pytestmark = pytest.mark.component("gate")

OLD = 'require_approval = true\ntest_command = "true"'

BAD_VALUES = [
    pytest.param('attempt_test_command = ["pytest"]', "attempt_test_command", id="attempt-list"),
    pytest.param("gate_rerun = 1", "gate_rerun", id="rerun-int"),
    pytest.param('reuse_gate_results = "yes"', "reuse_gate_results", id="reuse-string"),
]


def _set_toolkit_keys(ws, keys):
    """Replace csaf-toolkit's `test_command = "true"` line with the given config lines."""
    config_path = ws.root / "sys" / "orch.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(OLD, "require_approval = true\n" + keys),
        encoding="utf-8",
    )


def _repo(monkeypatch, **keys):
    monkeypatch.setattr(gitops.C, "repos", {"r": keys}, raising=False)


def _issue(test_line):
    return {"metadata": {"test": test_line}} if test_line else {"description": "no test line"}


def _cfg(tmp_path, repo=""):
    p = tmp_path / "orch.toml"
    p.write_text(
        f'[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n{repo}\n[roles]\n',
        encoding="utf-8",
    )
    return p


# ---------------------------------------------------------------- (a)


def test_req45_a_test_line_wins_at_attempt(monkeypatch):
    _repo(monkeypatch, attempt_test_command="pytest -m 'not e2e'", test_command="pytest")
    assert gates.test_cmd(_issue("pytest tests/x.py"), "r") == "pytest tests/x.py"


def test_req45_a_attempt_command_without_test_line(monkeypatch):
    _repo(monkeypatch, attempt_test_command="pytest -m 'not e2e'", test_command="pytest")
    assert gates.test_cmd(_issue(""), "r") == "pytest -m 'not e2e'"


def test_req45_a_neither_falls_back_to_test_command(monkeypatch):
    _repo(monkeypatch, test_command="pytest")
    assert gates.test_cmd(_issue(""), "r") == "pytest"


# ---------------------------------------------------------------- (b)


@pytest.mark.parametrize("test_line", ["", "pytest tests/x.py"])
def test_req45_b_merge_ignores_attempt_command(monkeypatch, test_line):
    _repo(monkeypatch, attempt_test_command="pytest -m 'not e2e'", test_command="pytest")
    assert gates.test_cmd(_issue(test_line), "r", merge=True) == "pytest"


def test_req45_b_empty_test_command_gives_empty_merge_gate(monkeypatch):
    _repo(monkeypatch, attempt_test_command="pytest -m 'not e2e'", test_command="")
    assert gates.test_cmd(_issue(""), "r", merge=True) == ""


def test_req45_b_empty_test_command_still_uses_test_line(monkeypatch):
    _repo(monkeypatch, attempt_test_command="pytest -m 'not e2e'", test_command="")
    assert gates.test_cmd(_issue("make check"), "r", merge=True) == "make check"


# ---------------------------------------------------------------- (c)


@pytest.mark.parametrize(("snippet", "key"), BAD_VALUES)
def test_req45_c_status_exits_nonzero_naming_key(workspace, snippet, key):
    ws = workspace()
    _set_toolkit_keys(ws, 'test_command = "true"\n' + snippet)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "status"], cwd=ws.sys, capture_output=True, text=True
    )
    assert r.returncode != 0
    assert key in r.stderr + r.stdout


@pytest.mark.parametrize(("snippet", "key"), BAD_VALUES)
def test_req45_c_reload_invalid_logs_and_keeps_old_config(tmp_path, capfd, snippet, key):
    p = _cfg(tmp_path, 'attempt_test_command = "pytest -q"')
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    _cfg(tmp_path, snippet)
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    out = capfd.readouterr().out
    assert "config reload failed" in out
    assert key in out
    assert cfg.repos["sys"] == {"path": "sys", "attempt_test_command": "pytest -q"}


def test_req45_c_valid_values_load(tmp_path):
    p = _cfg(
        tmp_path,
        'attempt_test_command = "pytest -q"\ngate_rerun = "pytest --lf"\nreuse_gate_results = false',
    )
    assert Config().load(p).repos["sys"]["reuse_gate_results"] is False


# ---------------------------------------------------------------- edge


def test_req45_edge_empty_attempt_command_falls_through_to_test_command(monkeypatch):
    _repo(monkeypatch, attempt_test_command="", test_command="pytest")
    assert gates.test_cmd(_issue(""), "r") == "pytest"
