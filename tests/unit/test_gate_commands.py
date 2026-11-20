"""The gate commands of this repo's orch.toml run the tiers as ADR-0020 decides."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# Office hours (ADR-0045): the machine profile's gate_workers reaches the gates as ORCH_GATE_WORKERS.
WORKERS = '-n "${ORCH_GATE_WORKERS:-auto}"'


@pytest.fixture(scope="module")
def repo() -> dict:
    cfg = tomllib.loads((ROOT / "orch.toml").read_text(encoding="utf-8"))
    return cfg["repos"]["beads-orch"]


def _pytest_runs(cmd: str) -> list[str]:
    # skip the gate-phase marker calls (`p pytest`, `p pytest-serial`), keep the real runs
    parts = [p.strip() for p in cmd.split("&&")]
    return [p for p in parts if "pytest" in p and not re.fullmatch(r"p \S+", p)]


def test_test_command_runs_parallel_then_serial_without_tier_filter(repo):
    runs = _pytest_runs(repo["test_command"])
    assert len(runs) == 2
    assert WORKERS in runs[0] and '-m "not serial"' in runs[0]
    assert "-n" not in runs[1].split() and "-m serial" in runs[1]
    for r in runs:
        for tier in ("unit", "integration", "e2e"):
            assert tier not in r.replace("--junitxml", "")


def test_attempt_test_command_selects_unit_and_integration(repo):
    runs = _pytest_runs(repo["attempt_test_command"])
    assert len(runs) == 2
    assert f'{WORKERS} -m "(unit or integration) and not serial"' in runs[0]
    assert runs[1].endswith('-m "(unit or integration) and serial"')
    assert "-n" not in runs[1].split()
    assert "e2e" not in repo["attempt_test_command"]


def test_gate_rerun_reruns_only_failures_serially(repo):
    cmd = repo["gate_rerun"]
    assert "--lf" in cmd.split()
    assert "--lfnf=none" in cmd.split()
    assert "-n" not in cmd.split()
    assert "xdist" not in cmd


def test_integration_test_command_takes_the_gate_workers(repo):
    runs = _pytest_runs(repo["integration_test_command"])
    assert WORKERS in runs[0] and '-m "not serial"' in runs[0]
    assert "-n" not in runs[1].split()
    parts = [p.strip() for p in repo["integration_test_command"].split("&&")]
    assert "p pytest" in parts and "p pytest-serial" in parts


def test_attempt_check_command_runs_the_static_checks(repo):
    assert repo["attempt_check_command"] == "ruff check . && ruff format --check . && mypy"
    assert "ruff" not in repo["attempt_test_command"]


@pytest.mark.parametrize(
    "key", ["attempt_check_command", "test_command", "integration_test_command", "gate_rerun"]
)
def test_gate_commands_run_mypy(repo, key):
    assert "mypy" in [p.strip() for p in repo[key].split("&&")]


@pytest.mark.parametrize(
    ("repo_cfg", "scope", "want"),
    [
        ({"test_command": "pytest", "standalone_test_command": "pytest --orch-affected"},
         "standalone", "pytest --orch-affected"),
        ({"test_command": "pytest", "standalone_test_command": ""}, "standalone", "pytest"),
        ({"test_command": "pytest"}, "standalone", "pytest"),
        ({"test_command": "pytest", "standalone_test_command": "x"}, "full", "pytest"),
    ],
)  # fmt: skip
def test_req748_standalone_scope_command(monkeypatch, repo_cfg, scope, want):
    from beads_orch.app import gate as gates
    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "repos", {"r": repo_cfg}, raising=False)
    assert gates.selected_cmd({}, "r", True, scope=scope) == want


@pytest.mark.parametrize("blank", ["", " ", "\t\n"])
@pytest.mark.parametrize(
    ("scope", "key"),
    [("standalone", "standalone_test_command"), ("integration", "integration_test_command")],
)
def test_req748_blank_scope_command_is_unset(monkeypatch, blank, scope, key):
    from beads_orch.app import gate as gates
    from beads_orch.platform.config import C

    cfg = {"test_command": "pytest", key: blank}
    monkeypatch.setattr(C, "repos", {"r": cfg}, raising=False)
    assert gates.selected_cmd({}, "r", True, scope=scope) == "pytest"
    cfg[key] = "pytest -k fast"
    assert gates.selected_cmd({}, "r", True, scope=scope) == "pytest -k fast"


def test_req748_standalone_scope_env():
    from beads_orch.adapters import gate as gate_adapter

    files = gate_adapter.gate_files("/nonexistent", "standalone", changed=False,
                                    changed_base=None, report=False)  # fmt: skip
    assert files.env["ORCH_GATE_SCOPE"] == "standalone"
