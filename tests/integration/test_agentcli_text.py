"""The text of `orch-agent` outside a run and for an unknown subcommand (ADR-0007, REQ-14).

Split from test_agentcli.py and test_req_agentcli.py: these tests compare with the constants of
`beads_orch.app.cli.agent`, a module of `ops`.
"""

from __future__ import annotations

import pytest

from beads_orch.app.cli import agent as agentcli
from tests.integration.test_agentcli import run_agentcli
from tests.integration.test_req_agentcli import run_agent

pytestmark = pytest.mark.component("ops")


@pytest.mark.parametrize("config", [None, ""])
@pytest.mark.parametrize(
    "args",
    [
        ("ask", "--blocks", "task", "--question", "Question"),
        ("backlog", "--title", "Finding"),
        ("ids", "ADR-"),
        ("result", "--status", "done"),
    ],
)
def test_outside_run_has_no_effects(workspace, tmp_path, config, args):
    ws = workspace()
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    r = run_agentcli(cwd, *args, config=config)
    assert r.returncode == 2
    assert r.stderr.decode().strip() == agentcli.OUTSIDE_RUN
    assert all(ws.issues(repo) == {} for repo in ("sys", "csaf-toolkit", "csaf-pipeline"))
    assert not (cwd / ".orch-result.json").exists()
    assert r.stdout == b""
    assert not (ws.sys / ".orchestra" / "state.json").exists()
    assert not (ws.sys / ".orchestra" / "state.lock").exists()
    assert list(cwd.iterdir()) == []


@pytest.mark.parametrize("config", [None, "unused"])
def test_unknown_subcommand(tmp_path, config):
    r = run_agentcli(tmp_path, "run", config=config)
    assert r.returncode == 2
    assert "invalid choice" in r.stderr.decode()
    assert all(sub in r.stderr.decode() for sub in agentcli.SUBCOMMANDS)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("config", [None, ""])
@pytest.mark.parametrize(
    "args",
    [
        ("ask", "--blocks", "X", "--question", "q"),
        ("result", "--status", "done"),
    ],
)
def test_req14_a_unset_variable_changes_nothing(workspace, tmp_path, config, args):
    ws = workspace()
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    log = tmp_path / "bd.log"
    r = run_agent(cwd, *args, config=config, log=log)
    err = r.stderr.decode()
    assert r.returncode != 0
    assert err.strip() == agentcli.OUTSIDE_RUN
    assert "orch ask" in err and "orch backlog" in err
    assert not log.exists() or log.read_text() == ""
    assert list(cwd.iterdir()) == []
    assert all(ws.issues(repo) == {} for repo in ("sys", "csaf-toolkit", "csaf-pipeline"))
