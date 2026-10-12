"""Extension points: plugin kinds and hooks, prompt overrides, config discovery."""

from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch.config import Config, find_config
from beads_orch.hooks import on

PLUGIN = """
from pathlib import Path
from beads_orch.beads import bd_close
from beads_orch.hooks import kind, on

@kind("echo")
def echo(db, issue, role, rc, state):
    Path(rc["marker"]).write_text(issue["title"])
    bd_close(db, issue["id"], "echoed")

@on("merged")
def merged(db, ticket, branch):
    with open(Path(__file__).with_name("merged.log"), "a") as f:
        f.write(f"{db} {ticket['id']} {branch}\\n")
"""


def test_plugin_adds_a_kind_and_a_merge_hook(workspace, tmp_path):
    marker = tmp_path / "echo.txt"
    ws = workspace(
        plugin_files=["plugins/demo.py"],
        # a TOML literal string, so backslashes in Windows paths are not escapes
        extra_roles=f'\n[roles.echo]\nlevel = "repo"\nkind = "echo"\nmarker = \'{marker}\'\n',
    )
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "demo.py").write_text(PLUGIN)
    tid = ws.bd(
        "csaf-toolkit", "create", "Say hello", "-t", "task", "-l", "role:echo", "-d", "x", "-p", "1"
    )["id"]
    ws.bd(
        "sys",
        "create",
        "Decide something",
        "-t",
        "task",
        "-l",
        "role:system-arch",
        "-d",
        "x",
        "-p",
        "1",
    )
    ws.orch("run", "--once")
    assert marker.read_text(encoding="utf-8") == "Say hello"
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    merged = (ws.sys / "plugins" / "merged.log").read_text(encoding="utf-8")
    assert merged.startswith("sys sys-001 feature/sys-001-decide-something")


def test_unknown_kind_goes_to_the_human(workspace):
    ws = workspace(extra_roles='\n[roles.mystery]\nlevel = "repo"\nkind = "nope"\n')
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Mystery",
        "-t",
        "task",
        "-l",
        "role:mystery",
        "-d",
        "x",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once")
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]


def test_unknown_event_is_rejected():
    with pytest.raises(ValueError):
        on("no-such-event")


def test_workspace_prompt_overrides_bundled_prompt(tmp_path):
    (tmp_path / "orch.toml").write_text(
        '[workspace]\nsystem_repo = "s"\nprompts_dir = "p"\n[repos.s]\npath = "s"\n[roles]\n'
    )
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "worker.md").write_text("custom $TICKET")
    c = Config().load(tmp_path / "orch.toml")
    assert c.prompt_text("worker.md") == "custom $TICKET"
    assert "You are the **tester**" in c.prompt_text("tester.md")


def test_config_is_found_by_upward_search(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text("")
    (tmp_path / "a" / "b").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "a" / "b")
    assert find_config() == tmp_path / "orch.toml"
    monkeypatch.setenv("ORCH_CONFIG", "/elsewhere/orch.toml")
    assert find_config() == Path("/elsewhere/orch.toml")
    assert find_config("/explicit.toml") == Path("/explicit.toml")


# ---------------------------------------------------------------- changelog fragment


def test_loop_safeguards_replans_fragment_listed_by_towncrier(tmp_path, monkeypatch):
    """The loop-safeguards-replans entry is pending in the draft or released in CHANGELOG.md."""
    import subprocess
    import sys

    root = Path(__file__).parent.parent
    result = subprocess.run(
        [sys.executable, "-m", "towncrier", "build", "--draft", "--version", "0.0.0"],
        capture_output=True,
        text=True,
        cwd=root,
    )
    assert result.returncode == 0, result.stderr
    # After a release the fragment lives in CHANGELOG.md instead of the draft.
    released = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "max_replans" in result.stdout + released


def test_loop_safeguards_env_failures_fragment_listed_by_towncrier(tmp_path, monkeypatch):
    """The loop-safeguards-env-failures entry is pending in the draft or released in CHANGELOG.md."""
    import subprocess
    import sys

    root = Path(__file__).parent.parent
    result = subprocess.run(
        [sys.executable, "-m", "towncrier", "build", "--draft", "--version", "0.0.0"],
        capture_output=True,
        text=True,
        cwd=root,
    )
    assert result.returncode == 0, result.stderr
    # After a release the fragment lives in CHANGELOG.md instead of the draft.
    released = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "needs-human" in result.stdout + released


@pytest.mark.parametrize("event", ["provider_paused", "provider_resumed"])
def test_provider_events_register(event):
    on(event)(lambda **kw: None)
