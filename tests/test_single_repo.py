"""Smoke tests for the single-repo variant of the `workspace` fixture."""

from __future__ import annotations

import subprocess
import tomllib

from tests.conftest import ROLES, roles_toml

SYSTEM_ROLES = {
    "system-plan",
    "system-arch",
    "system-security-arch",
    "delegate",
    "answer-system",
    "system-spec-archive",
}


def _load(ws):
    return tomllib.loads((ws.sys / "orch.toml").read_text(encoding="utf-8"))


def test_single_workspace_runs_in_app(workspace):
    ws = workspace(single=True)
    assert ws.sys == ws.root / "app"
    ws.orch("status")


def test_single_config_has_one_repo_and_no_system_roles(workspace):
    cfg = _load(workspace(single=True))
    assert cfg["workspace"]["system_repo"] == "app"
    assert list(cfg["repos"]) == ["app"]
    assert cfg["repos"]["app"]["level"] == "repo"
    assert cfg["repos"]["app"]["base_branch"] == "develop"
    assert not SYSTEM_ROLES & set(cfg["roles"])
    assert all(r["level"] == "repo" for r in cfg["roles"].values())


def test_single_extra_roles_are_appended(workspace):
    extra = '\n[roles.x]\nlevel = "repo"\nkind = "work"\ntool = "fake"\n'
    cfg = _load(workspace(single=True, extra_roles=extra))
    assert cfg["roles"]["x"]["kind"] == "work"


def test_single_config_is_committed_on_develop(workspace):
    ws = workspace(single=True)
    out = subprocess.run(
        ["git", "show", "develop:orch.toml"], cwd=ws.sys, check=True, capture_output=True, text=True
    )
    assert 'system_repo = "app"' in out.stdout


def test_roles_toml_without_level_has_all_roles():
    text = roles_toml()
    for name in ROLES:
        assert f"[roles.{name}]" in text
