"""Config.load of `[repos.<db>.release]` and the release deprecation (ADR-0103 Decisions 2, 7)."""

from __future__ import annotations

import pytest

from beads_orch.app.pipeline import propose
from beads_orch.platform import config
from beads_orch.platform.config import Config, ConfigError

PIPE = '[repos.app.pipeline]\nsteps = {steps}\n[repos.app.pipeline.commands]\nx = "true"\n'
REL = "[repos.app.release]\nsteps = {steps}\n{extra}\n[repos.app.release.commands]\n{cmds}\n"
CMDS = 'install = "pipx install {tag}"'


def load(
    tmp_path, pipe="", steps='["release"]', extra="", cmds=CMDS, base='base_branch = "develop"'
):
    body = REL.format(steps=steps, extra=extra, cmds=cmds) if steps is not None else ""
    p = tmp_path / "orch.toml"
    p.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\nlevel = "system"\n'
        f'[repos.app]\npath = "app"\n{base}\n{pipe}\n{body}\n[roles]\n',
        encoding="utf-8",
    )
    return Config().load(p)


@pytest.fixture(autouse=True)
def _fresh_warnings():
    config._DEPRECATION_WARNED.clear()


def test_req510_valid_table(tmp_path):
    steps = '["release", "command:install", "restart-self", "follow-up"]'
    cfg = load(tmp_path, steps=steps)
    assert cfg.releases["app"]["steps"] == [
        "release",
        "command:install",
        "restart-self",
        "follow-up",
    ]
    assert cfg.releases["app"]["commands"] == {"install": "pipx install {tag}"}
    assert cfg.releases["app"]["release_branch"] == "main"


@pytest.mark.parametrize(
    "step", ["propose", "trigger-release", "plan", "approve-proposal", "close-candidates"]
)
def test_req510_change_step_refused(tmp_path, step):
    with pytest.raises(ConfigError, match=f"`{step}` is not allowed in the release pipeline"):
        load(tmp_path, steps=f'["release", "{step}"]')


def test_req510_no_release_step(tmp_path):
    with pytest.raises(ConfigError, match="needs a `release` step"):
        load(tmp_path, steps='["command:install", "restart-self"]')


def test_req510_change_placeholder(tmp_path):
    with pytest.raises(ConfigError, match=r"commands\.install.*\{change\}"):
        load(tmp_path, cmds='install = "run {change}"')


def test_req510_release_branch_equals_base(tmp_path):
    with pytest.raises(ConfigError, match="must differ from base_branch"):
        load(tmp_path, extra='release_branch = "develop"', base='base_branch = "develop"')


def test_req510_install_needs_restart(tmp_path):
    with pytest.raises(ConfigError, match="directly followed by 'restart-self'"):
        load(tmp_path, steps='["release", "command:install"]')


def test_req518_no_release_pipeline(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, pipe=PIPE.format(steps='["trigger-release"]'), steps=None)
    assert "trigger-release" in str(e.value)
    assert "[repos.app.release]" in str(e.value)


def test_req519_old_configuration(tmp_path, capsys):
    pipe = PIPE.format(steps='["release"]')
    cfg = load(tmp_path, pipe=pipe, steps=None)
    load(tmp_path, pipe=pipe, steps=None)
    text = config.deprecated_release_text("app")
    assert capsys.readouterr().err.count(text) == 1
    assert propose._release_check(cfg) == [text]
    assert "use trigger-release (ADR-0103)" in text


def test_req519_both_places(tmp_path):
    with pytest.raises(ConfigError, match="release belongs in only one of"):
        load(tmp_path, pipe=PIPE.format(steps='["release"]'))


def test_req519_no_release_no_feature_line(tmp_path):
    cfg = load(tmp_path, pipe=PIPE.format(steps='["follow-up"]'), steps=None)
    assert not propose._release_applies(cfg)
    assert propose._release_check(cfg) == []
