"""`[repos.<db>.bd_gc] every_h` is the only known key of the table (ADR-0115, REQ-563)."""

from __future__ import annotations

import os

import pytest

from beads_orch.platform.config import Config, ConfigError

TEXT = """[workspace]
system_repo = "app"
[repos.app]
path = "app"
{bd_gc}
[roles]
"""


def _write(tmp_path, bd_gc=""):
    path = tmp_path / "orch.toml"
    path.write_text(TEXT.format(bd_gc=bd_gc), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("bd_gc", "key"),
    [
        ("[repos.app.bd_gc]\nevery_h = 0\n", "bd_gc.every_h"),
        ("[repos.app.bd_gc]\nevery_h = 721\n", "bd_gc.every_h"),
        ('[repos.app.bd_gc]\nevery_h = "24"\n', "bd_gc.every_h"),
        ("[repos.app.bd_gc]\nevery_h = true\n", "bd_gc.every_h"),
        ("[repos.app.bd_gc]\nevery = 24\n", "bd_gc.every"),
    ],
)
@pytest.mark.req("REQ-563")
def test_req563_interval_out_of_range(tmp_path, bd_gc, key):
    with pytest.raises(ConfigError, match="app") as caught:
        Config().load(_write(tmp_path, bd_gc))
    assert key in str(caught.value)


@pytest.mark.parametrize(
    "bd_gc", ["", "[repos.app.bd_gc]\nevery_h = 1\n", "[repos.app.bd_gc]\nevery_h = 720\n"]
)
@pytest.mark.req("REQ-563")
def test_req563_valid_interval(tmp_path, bd_gc):
    Config().load(_write(tmp_path, bd_gc))


@pytest.mark.req("REQ-563")
def test_req563_unknown_key_on_reload(tmp_path, capsys):
    path = _write(tmp_path, "[repos.app.bd_gc]\nevery_h = 24\n")
    cfg = Config().load(path)
    old_repos = dict(cfg.repos)
    path.write_text(
        path.read_text(encoding="utf-8").replace("every_h = 24", "every = 24"),
        encoding="utf-8",
    )
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    cfg.reload_if_changed()
    out = capsys.readouterr().out
    assert out.count("config reload failed") == 1
    assert "app" in out and "bd_gc.every" in out
    assert "config reloaded" not in out
    assert cfg.repos == old_repos
    assert cfg.repos["app"]["bd_gc"] == {"every_h": 24}
