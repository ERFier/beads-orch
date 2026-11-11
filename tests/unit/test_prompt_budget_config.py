"""Prompt-budget configuration keys (REQ-524, REQ-526)."""

from __future__ import annotations

import os

import pytest

from beads_orch.platform.config import PROMPT_CAP_DEFAULTS, Config, ConfigError
from tests.unit.test_config import write


def load(tmp_path, general="", extra=""):
    path = write(tmp_path, general=general)
    path.write_text(path.read_text(encoding="utf-8") + extra, encoding="utf-8")
    return Config().load(path)


@pytest.mark.parametrize("value", ["1000", "10_000_001", "true", '"9000"'])
def test_req524_window_out_of_range(tmp_path, value):
    with pytest.raises(ConfigError, match=r"claude-haiku.*context_tokens"):
        load(tmp_path, extra=f"[tools.claude-haiku]\ncontext_tokens = {value}\n")


@pytest.mark.parametrize("value", [8000, 10_000_000])
def test_req524_window_bounds_accepted(tmp_path, value):
    cfg = load(tmp_path, extra=f"[tools.t1]\ncontext_tokens = {value}\n")
    assert cfg.tools["t1"]["context_tokens"] == value


@pytest.mark.parametrize("value", ["0", "51", "true", '"10"'])
def test_req524_share_out_of_range(tmp_path, value):
    with pytest.raises(ConfigError, match="prompt_share_pct"):
        load(tmp_path, general=f"[general]\nprompt_share_pct = {value}\n")


def test_req524_share_out_of_range_on_reload(tmp_path, capsys):
    p = write(tmp_path, general="[general]\nprompt_share_pct = 20\n")
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, general="[general]\nprompt_share_pct = 80\n")
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.general["prompt_share_pct"] == 20
    out = capsys.readouterr().out
    assert "config reload failed" in out and "prompt_share_pct" in out


def test_req524_defaults(tmp_path):
    from beads_orch.platform import config as c

    cfg = load(tmp_path, extra="[tools.t1]\nagent = 'x'\n")
    assert c.context_tokens("t1", cfg) == 128000
    assert c.context_tokens("unlisted", cfg) == 128000
    assert c.prompt_share_pct(cfg) == 10
    assert c.prompt_caps("sys", cfg) == PROMPT_CAP_DEFAULTS


def test_req526_unknown_cap_kind(tmp_path):
    with pytest.raises(ConfigError, match=r"prompt_caps.*'ticket'"):
        load(tmp_path, extra="[repos.sys.prompt_caps]\nticket = 500\n")


@pytest.mark.parametrize("value", ["99", "100_001", "true"])
def test_req526_cap_out_of_range(tmp_path, value):
    with pytest.raises(ConfigError, match=r"sys\.prompt_caps\.answers"):
        load(tmp_path, extra=f"[repos.sys.prompt_caps]\nanswers = {value}\n")


def test_req526_caps_merge_with_defaults(tmp_path):
    from beads_orch.platform import config as c

    cfg = load(tmp_path, extra="[repos.sys.prompt_caps]\nspec = 100\n")
    caps = c.prompt_caps("sys", cfg)
    assert caps["spec"] == 100
    assert caps["memory"] == PROMPT_CAP_DEFAULTS["memory"]
    assert list(caps) == list(PROMPT_CAP_DEFAULTS)
