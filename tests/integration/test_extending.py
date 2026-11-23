"""Extension points: plugin kinds and hooks, prompt overrides, config discovery."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.test_extending import PLUGIN

pytestmark = pytest.mark.component("foundation")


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


# ---------------------------------------------------------------- changelog fragment


def test_loop_safeguards_replans_fragment_listed_by_towncrier(tmp_path, monkeypatch):
    """The loop-safeguards-replans entry is pending in the draft or released in CHANGELOG.md."""
    import subprocess
    import sys

    root = Path(__file__).parents[2]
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

    root = Path(__file__).parents[2]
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
