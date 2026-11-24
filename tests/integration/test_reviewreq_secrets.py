"""REQ-460, REQ-461 and REQ-462 at load and in child processes (ADR-0090); offline."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from beads_orch.platform.config import C

pytestmark = pytest.mark.component("review-requests")

RR = '\n[repos.csaf-toolkit.review_requests]\nprovider = "{provider}"\nproject = "acme/app"\n{token}\n'
TOKEN_LINE = 'token = { secret = "gh", env = "GH_TOKEN" }'  # noqa: S105
CANARY = "ghp_s3cr3tcanary"  # noqa: S105


def configure(ws, provider="github", token=TOKEN_LINE):
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + RR.format(provider=provider, token=token),
        encoding="utf-8",
    )


def run_orch(ws, *args, env=None):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ | (env or {}),
    )


def test_req462_gate_command_reads_the_environment(workspace, tmp_path):
    ws = workspace()
    configure(ws)
    gate = tmp_path / "gate-env.txt"
    ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": f"env > {gate}"}),
        "-p",
        "1",
    )
    r = run_orch(ws, "run", "--once", env={"GH_TOKEN": CANARY})
    assert r.returncode == 0, r.stderr
    out = gate.read_text(encoding="utf-8")
    assert out  # the gate ran and dumped an environment
    assert "GH_TOKEN" not in out and CANARY not in out
    assert CANARY not in r.stdout + r.stderr


def test_req460_unknown_provider_exits_2_before_any_bd_write(workspace, tmp_path):
    ws = workspace()
    configure(ws, provider="gitea")
    log = tmp_path / "bd.log"
    r = run_orch(ws, "run", "--once", env={"FAKE_BD_LOG": str(log)})
    text = r.stdout + r.stderr
    assert r.returncode == 2, text
    assert "[repos.csaf-toolkit.review_requests] provider" in text
    assert "github" in text and "gitlab" in text
    assert not log.exists() or log.read_text(encoding="utf-8") == ""


def test_req462_literal_token_fails_at_load_naming_the_key(workspace, tmp_path):
    ws = workspace()
    configure(ws, token=f'token = "{CANARY}"')
    log = tmp_path / "bd.log"
    r = run_orch(ws, "run", "--once", env={"FAKE_BD_LOG": str(log)})
    text = r.stdout + r.stderr
    assert r.returncode == 2, text
    assert "[repos.csaf-toolkit.review_requests] token" in text
    assert CANARY not in text
    assert not log.exists() or log.read_text(encoding="utf-8") == ""


def test_req461_plugin_file_registers_a_provider(workspace):
    ws = workspace(plugin_files=["plugins/forgejo.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "forgejo.py").write_text(
        "from beads_orch.adapters import reviewreq\nfrom beads_orch.platform import hooks\n\n\n"
        '@hooks.review_provider("forgejo")\n'
        "class Forgejo(reviewreq.Provider):\n"
        '    default_api_url = "https://codeberg.org/api/v1"\n',
        encoding="utf-8",
    )
    configure(ws, provider="forgejo")
    r = run_orch(ws, "run", "--once")
    assert r.returncode == 0, r.stdout + r.stderr


def test_req460_reload_with_invalid_table_keeps_the_old_config(workspace, capsys):
    ws = workspace()
    configure(ws)
    path = ws.sys / "orch.toml"
    C.__init__()
    C.load(path)
    old_repos = dict(C.repos)
    assert "review_requests" in old_repos["csaf-toolkit"]
    path.write_text(
        path.read_text(encoding="utf-8").replace('provider = "github"', 'provider = "gitea"'),
        encoding="utf-8",
    )
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    C.reload_if_changed()
    out = capsys.readouterr().out
    assert "config reload failed" in out and "review_requests] provider" in out
    assert C.repos == old_repos


def test_req462_secret_list_and_check_never_print_the_value(workspace):
    ws = workspace()
    configure(ws)
    env = {"GH_TOKEN": CANARY}
    for action in ("list", "check"):
        r = run_orch(ws, "secret", action, env=env)
        text = r.stdout + r.stderr
        assert r.returncode == 0, text
        assert "gh" in text
        assert CANARY not in text
