from __future__ import annotations

import pytest

from tests.conftest import TEMPLATE_BUILDS

pytestmark = pytest.mark.component("ops")


def _texts(root):
    return [p.read_bytes() for p in root.rglob("*") if p.is_file()]


@pytest.mark.parametrize("n", range(3))
def test_template_built_once_per_variant(workspace, n):
    workspace()
    assert TEMPLATE_BUILDS[("", False)] == 1


@pytest.mark.parametrize("n", range(2))
def test_second_variant_builds_once_more(workspace, n):
    variant = ("# second-variant-marker\n", True)
    ws = workspace(extra_roles=variant[0], single=True)
    assert ws.sys == ws.root / "app"
    assert (ws.sys / "orch.toml").exists()
    assert TEMPLATE_BUILDS[variant] == 1
    assert TEMPLATE_BUILDS[("", False)] <= 1


@pytest.mark.req("REQ-175")
def test_req175_f_copy_holds_no_template_path_and_is_isolated(
    workspace, workspace_template, tmp_path
):
    template = workspace_template("", False)
    first = workspace()
    needle = str(template.parent).encode()
    assert all(needle not in data for data in _texts(first.root))
    first.bd("csaf-toolkit", "create", "leaked ticket", "-t", "task")
    (first.root / "csaf-toolkit" / "marker").write_text("x")
    assert first.issues("csaf-toolkit")

    # a later test's copy comes from the same template and sees none of it
    import shutil

    second = tmp_path / "second"
    shutil.copytree(template, second, symlinks=True)
    assert not (second / "csaf-toolkit" / "marker").exists()
    assert not (second / "csaf-toolkit" / ".beads" / "db.json").exists()
    assert not (template / "csaf-toolkit" / "marker").exists()


def test_plugin_files_build_per_test(workspace):
    before = dict(TEMPLATE_BUILDS)
    ws = workspace(plugin_files=("plug.py",))
    assert "plug.py" in (ws.sys / "orch.toml").read_text()
    assert dict(TEMPLATE_BUILDS) == before


@pytest.mark.req("REQ-220")
def test_req220_e_templates_show_conflict_role_key_and_parse(workspace):
    import tomllib
    from importlib import resources

    for name in ("orch.toml", "orch-workspace.toml"):
        text = resources.files("beads_orch").joinpath(f"templates/{name}").read_text("utf-8")
        assert '# integration_conflict_role = ""' in text
    ws = workspace()
    assert tomllib.loads((ws.sys / "orch.toml").read_text(encoding="utf-8"))["repos"]


@pytest.mark.req("REQ-366")
@pytest.mark.parametrize("workspace_mode", [False, True])
def test_req366_init_sets_no_decisions_file(tmp_path, monkeypatch, workspace_mode):
    import types

    from beads_orch.app.cli.setup import cmd_init
    from beads_orch.platform.config import Config

    monkeypatch.chdir(tmp_path)
    cmd_init(types.SimpleNamespace(workspace=workspace_mode, force=False))
    cfg = Config().load(tmp_path / "orch.toml")
    assert cfg.repos
    assert all("decisions_file" not in repo for repo in cfg.repos.values())
