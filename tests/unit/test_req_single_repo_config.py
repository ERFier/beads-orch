"""REQ-55 and REQ-56: a mixed single-repo config is refused; a reload is all-or-nothing."""

from __future__ import annotations

import pytest

from beads_orch.platform.config import C
from tests.e2e.test_req_single_repo_config import multi_text, rewrite, single_text

# ---- REQ-56: reload is all-or-nothing on the freshly parsed table ------------------------------


@pytest.fixture
def cfg(tmp_path):
    yield tmp_path / "orch.toml"
    C.__init__()


def test_req56_a_single_repo_reload_with_extra_repo_fails(cfg, capsys):
    rewrite(cfg, single_text(), 0)
    C.__init__()
    C.load(cfg)
    roles = dict(C.roles)
    capsys.readouterr()
    rewrite(cfg, single_text('[repos.b]\npath = "b"\n\n'), 1)
    C.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert list(C.repos) == ["app"]
    assert C.roles == roles


def test_req56_b_system_repo_turned_repo_level_fails(cfg, capsys):
    rewrite(cfg, multi_text(), 0)
    C.__init__()
    C.load(cfg)
    capsys.readouterr()
    rewrite(cfg, multi_text("repo"), 1)
    C.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert C.repos["sys"]["level"] == "system"


def test_req56_c_valid_single_repo_reload_succeeds(cfg, capsys):
    rewrite(cfg, multi_text(), 0)
    C.__init__()
    C.load(cfg)
    rewrite(cfg, multi_text("repo"), 1)
    C.reload_if_changed()
    rewrite(cfg, single_text(), 2)
    capsys.readouterr()
    C.reload_if_changed()
    assert "config reloaded" in capsys.readouterr().out
    assert list(C.repos) == ["app"]
    assert C.system == "app"


def test_req56_d_invalid_toml_reload_fails(cfg, capsys):
    text = single_text()
    rewrite(cfg, text, 0)
    C.__init__()
    C.load(cfg)
    before = (dict(C.repos), dict(C.roles), C.system)
    capsys.readouterr()
    rewrite(cfg, text[: text.index("[repos.app]") + 8], 1)
    C.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert (dict(C.repos), dict(C.roles), C.system) == before
