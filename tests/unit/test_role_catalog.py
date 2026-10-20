"""DEFAULT_DESCRIPTIONS and the catalog selection helpers (ADR-0027 Decisions 1 and 2)."""

from __future__ import annotations

from types import SimpleNamespace

from beads_orch.config import (
    DEFAULT_DESCRIPTIONS,
    _check_role_keys,
    catalog_roles,
    propose_roles,
    role_description,
)

RESERVED = ("## Spec Kit input", "## OpenSpec input", "## Changes since the last plan", "## Roles")


def _cfg(roles, pipelines=None):
    return SimpleNamespace(roles=roles, pipelines=pipelines or {})


def test_defaults_are_safe_and_valid():
    assert len(DEFAULT_DESCRIPTIONS) == 7
    for text in DEFAULT_DESCRIPTIONS.values():
        assert "local model" not in text
        assert not any(h in text for h in RESERVED)
    _check_role_keys({n: {"description": d} for n, d in DEFAULT_DESCRIPTIONS.items()})


def test_role_description():
    assert role_description("arch", {"description": "mine"}) == "mine"
    assert role_description("arch", {}) == DEFAULT_DESCRIPTIONS["arch"]
    assert role_description("custom", {}) is None


def test_propose_roles():
    cfg = _cfg({}, {"a": {"propose_role": "draft"}, "b": {"propose_role": "propose"}})
    assert propose_roles(cfg) == frozenset({"draft", "propose"})
    assert propose_roles(_cfg({})) == frozenset()


def test_catalog_roles_rules():
    roles = {
        "plan": {"kind": "plan"},
        "arch": {"kind": "work"},
        "impl-simple": {"kind": "work", "level": "repo"},
        "rev": {"kind": "review"},
        "replan": {"kind": "replan"},
        "ranker": {"kind": "rank"},
        "nokind": {},
        "sysrole": {"kind": "work", "level": "system"},
        "hidden": {"kind": "work", "plannable": False},
        "draft": {"kind": "work", "description": "Drafts."},
        "propose": {"kind": "work", "description": "Proposes."},
        "nodesc": {"kind": "work"},
        "custom": {"kind": "work", "description": "Custom.", "plannable": True},
        "bogus": "not a table",
    }
    cfg = _cfg(roles, {"r1": {"propose_role": "draft"}, "r2": {"propose_role": "propose"}})
    assert catalog_roles(cfg, "repo") == ["plan", "arch", "impl-simple", "custom"]
    assert catalog_roles(cfg, "system") == []
    assert catalog_roles(cfg, "repo", described=False) == [
        "plan",
        "arch",
        "impl-simple",
        "nodesc",
        "custom",
    ]
    roles["sysrole"]["description"] = "System."
    assert catalog_roles(cfg, "system") == ["sysrole"]


# ------------------------------------------------------------------ role_catalog / render

import pytest  # noqa: E402

from beads_orch import agents, config  # noqa: E402
from beads_orch.config import Config  # noqa: E402

CATALOG_TOML = """
[workspace]
system_repo = "s"
prompts_dir = "p"
[repos.s]
path = "s"
level = "system"
base_branch = "main"
[repos.r]
path = "r"
base_branch = "develop"
[tools.claude-sonnet]
agent = "claude"
family = "claude"
model = "sonnet"
cmd = ["claude"]
[tools.qwen]
cmd = ["qwen"]
[tools.nocmd]
[roles.impl-simple]
level = "repo"
kind = "work"
tools = ["claude-sonnet", "qwen"]
prompt = "worker.md"
description = "Small local changes"
[roles.plain]
level = "repo"
kind = "work"
tool = "nocmd"
prompt = "worker.md"
description = "No cmd"
[roles.gone]
level = "repo"
kind = "work"
tool = "qwen"
prompt = "worker.md"
description = "Only qwen"
"""


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(CATALOG_TOML)
    (tmp_path / "p").mkdir()
    c = Config().load(tmp_path / "orch.toml")
    monkeypatch.setattr(agents, "C", c)
    monkeypatch.setattr(config, "C", c)
    return c


def _programs(monkeypatch, present):
    calls = []

    def fake(prog):
        calls.append(prog)
        return f"/bin/{prog}" if prog in present else None

    monkeypatch.setattr(agents, "program_path", fake)
    return calls


def test_catalog_lines_and_order(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen"})
    out = agents.role_catalog("r")
    assert out.splitlines() == [
        "- `role:impl-simple` – Small local changes (tools: claude-sonnet (claude, sonnet), qwen)",
        "- `role:plain` – No cmd (tools: nocmd)",
        "- `role:gone` – Only qwen (tools: qwen)",
    ]
    assert not out.endswith("\n")


def test_missing_program_leaves_role_or_tool_out(cfg, monkeypatch):
    _programs(monkeypatch, {"claude"})
    out = agents.role_catalog("r")
    assert "role:gone" not in out
    assert "(tools: claude-sonnet (claude, sonnet))" in out


def test_family_only_and_model_only(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen"})
    cfg.tools["qwen"]["model"] = "q3"
    cfg.tools["claude-sonnet"].pop("model")
    out = agents.role_catalog("r")
    assert "claude-sonnet (claude), qwen (q3)" in out


def test_lookup_raising_counts_as_missing(cfg, monkeypatch):
    def boom(prog):
        raise ValueError("bad")

    monkeypatch.setattr(agents, "program_path", boom)
    assert agents.role_catalog("r").splitlines() == ["- `role:plain` – No cmd (tools: nocmd)"]
    out = agents.render({"prompt": "worker.md"}, "r", TICKET="r-1")
    assert out


def test_unknown_tool_not_available(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen"})
    cfg.roles["plain"]["tool"] = "ghost"
    assert "role:plain" not in agents.role_catalog("r")


def test_empty_catalog(cfg, monkeypatch):
    _programs(monkeypatch, set())
    for n in ("impl-simple", "gone"):
        cfg.roles[n]["plannable"] = False
    cfg.roles["plain"]["plannable"] = False
    assert agents.role_catalog("r") == "- (no plannable roles configured)"


def test_description_stays_literal(cfg, monkeypatch, tmp_path):
    _programs(monkeypatch, {"claude", "qwen"})
    cfg.roles["plain"]["description"] = "costs $HOME and ${RESULT_FILE} and $ROLES"
    (tmp_path / "p" / "x.md").write_text("Roles:\n$ROLES\n")
    out = agents.render({"prompt": "x.md"}, "r", TICKET="r-1")
    assert "costs $HOME and ${RESULT_FILE} and $ROLES" in out


def test_render_without_roles_makes_no_lookup(cfg, monkeypatch, tmp_path):
    calls = _programs(monkeypatch, {"claude"})
    (tmp_path / "p" / "x.md").write_text("no placeholder $REPO\n")
    agents.render({"prompt": "x.md"}, "r", TICKET="r-1")
    assert calls == []
    (tmp_path / "p" / "y.md").write_text("$ROLES\n")
    agents.render({"prompt": "y.md"}, "r", TICKET="r-1")
    assert calls
    assert agents.render({"prompt": "y.md"}, "r", ROLES="mine").startswith("mine")


def test_no_cache_after_reload(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen", "newtool"})
    before = agents.role_catalog("r")
    cfg.tools["newtool"] = {"cmd": ["newtool"]}
    cfg.roles["plain"]["tools"] = ["nocmd", "newtool"]
    after = agents.role_catalog("r")
    assert after != before and "nocmd, newtool" in after


@pytest.mark.req("REQ-161")
def test_req161_f_defaults_valid_and_free_of_reserved_text():
    _check_role_keys({n: {"description": d} for n, d in DEFAULT_DESCRIPTIONS.items()})
    for text in DEFAULT_DESCRIPTIONS.values():
        assert "local model" not in text
        assert not any(h in text for h in RESERVED)
