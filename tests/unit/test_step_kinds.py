from __future__ import annotations

import json

import pytest

from beads_orch import hooks
from beads_orch.config import C
from beads_orch.state import load_state, save_state


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch):
    monkeypatch.setattr(hooks, "STEP_KINDS", {})


def test_plain_and_prefix_kinds_register():
    @hooks.step_kind("deploy:")
    def prefix(ctx):
        return None

    @hooks.step_kind("deploy")
    def plain(ctx):
        return None

    assert hooks.STEP_KINDS["deploy:"] is prefix
    assert hooks.STEP_KINDS["deploy"] is plain


@pytest.mark.req("REQ-149")
def test_builtin_name_needs_builtin_flag():
    with pytest.raises(ValueError, match="step kind release is built in"):
        hooks.step_kind("release")

    @hooks.step_kind("release", builtin=True)
    def release(ctx):
        return None

    assert hooks.STEP_KINDS["release"] is release


@pytest.mark.req("REQ-149")
@pytest.mark.parametrize("name", ["command:", "human:", "plan"])
def test_other_builtin_names_refused(name):
    with pytest.raises(ValueError, match="is built in"):
        hooks.step_kind(name)


@pytest.mark.parametrize("name", ["Bad", "x" * 41, "a::", ""])
def test_bad_names_refused(name):
    with pytest.raises(ValueError, match="bad step kind name"):
        hooks.step_kind(name)


def test_second_registration_replaces_and_logs(capsys):
    @hooks.step_kind("deploy:")
    def first(ctx):
        return None

    @hooks.step_kind("deploy:")
    def second(ctx):
        return None

    assert hooks.STEP_KINDS["deploy:"] is second
    assert "pipeline: step kind deploy: replaced" in capsys.readouterr().out


def test_pipeline_requests_merges_per_key(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    s1 = load_state()
    s2 = load_state()
    s1["pipeline_requests"] = {"a": {"v": 1}}
    s2["pipeline_requests"] = {"b": {"v": 2}}
    save_state(s1)
    save_state(s2)
    result = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert result["pipeline_requests"] == {"a": {"v": 1}, "b": {"v": 2}}
