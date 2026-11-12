"""DEFAULT_DESCRIPTIONS and the catalog selection helpers (ADR-0027 Decisions 1 and 2)."""

from __future__ import annotations

import json
import string
import tomllib
from importlib import resources
from pathlib import Path
from types import SimpleNamespace

import pytest

import beads_orch
from beads_orch.platform.config import (
    DEFAULT_DESCRIPTIONS,
    _check_role_keys,
    catalog_roles,
    conflict_roles,
    propose_roles,
    role_description,
)
from beads_orch.store.questions import question_from


def _question_repo(rows):
    """A question repository over stored dicts, filtered like `FileQuestions.questions`."""
    recs = [question_from(r) for r in rows]

    def questions(db=None, blocks=None):
        return iter(
            [
                r
                for r in recs
                if (db is None or r.db == db) and (blocks is None or r.blocks == blocks)
            ]
        )

    return SimpleNamespace(questions=questions)


RESERVED = ("## Spec Kit input", "## OpenSpec input", "## Changes since the last plan", "## Roles")


def _cfg(roles, pipelines=None):
    return SimpleNamespace(roles=roles, pipelines=pipelines or {})


def test_defaults_are_safe_and_valid():
    assert len(DEFAULT_DESCRIPTIONS) == 7
    for text in DEFAULT_DESCRIPTIONS.values():
        assert "local model" not in text
        assert not any(h in text for h in RESERVED)
    _check_role_keys({n: {"description": d} for n, d in DEFAULT_DESCRIPTIONS.items()})


@pytest.mark.parametrize("template", ["orch.toml", "orch-workspace.toml"])
def test_templates_match_the_default(template):
    """Templates match the default: the `impl-simple` description equals the bundled default."""
    text = resources.files("beads_orch").joinpath("templates", template).read_text("utf-8")
    if template == "orch.toml":  # the single-repo template is a string.Template (cli.cmd_init)
        text = string.Template(text).substitute(
            repo='"repo"', base_branch='"main"', test_command='"true"'
        )
    roles = tomllib.loads(text)["roles"]
    assert roles["impl-simple"]["description"] == DEFAULT_DESCRIPTIONS["impl-simple"]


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

from beads_orch.app import agents  # noqa: E402
from beads_orch.platform import config  # noqa: E402
from beads_orch.platform.config import Config  # noqa: E402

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
    monkeypatch.setattr("beads_orch.app.agents.C", c)
    monkeypatch.setattr("beads_orch.adapters.agents.C", c)
    monkeypatch.setattr(config, "C", c)
    return c


def _programs(monkeypatch, present):
    calls = []

    def fake(prog):
        calls.append(prog)
        return f"/bin/{prog}" if prog in present else None

    monkeypatch.setattr("beads_orch.adapters.agents.program_path", fake)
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


def test_tier_shown(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen", "haiku", "codex"})
    cfg.roles["impl-simple"].update(tier="small", tools=[])
    cfg.tools["claude-haiku"] = {
        "cmd": ["haiku"],
        "family": "claude",
        "model": "haiku",
        "tier": "small",
    }
    cfg.tools["codex-luna"] = {
        "cmd": ["codex"],
        "family": "codex",
        "model": "luna",
        "tier": "small",
    }
    cfg.roles["impl-simple"]["tier"] = "small"
    out = agents.role_catalog("r")
    line = next(line for line in out.splitlines() if "role:impl-simple" in line)
    assert "(tier small; tools:" in line
    assert "claude-haiku (claude, haiku, tier small)" in line
    assert "codex-luna (codex, luna, tier small)" in line


def test_tier_needs_and_missing_derived_tool(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen", "codex"})
    cfg.roles["impl-simple"].update(tier="small", needs=["local"], tools=[])
    cfg.tools["codex-luna"] = {
        "cmd": ["codex"],
        "family": "codex",
        "model": "luna",
        "tier": "small",
        "capabilities": ["local"],
    }
    cfg.tools["claude-haiku"] = {
        "cmd": ["missing"],
        "family": "claude",
        "model": "haiku",
        "tier": "small",
        "capabilities": ["local"],
    }
    out = agents.role_catalog("r")
    line = next(line for line in out.splitlines() if "role:impl-simple" in line)
    assert "(tier small, needs local; tools:" in line
    assert "codex-luna" in line
    assert "claude-haiku" not in line


def test_lookup_raising_counts_as_missing(cfg, monkeypatch):
    def boom(prog):
        raise ValueError("bad")

    monkeypatch.setattr("beads_orch.adapters.agents.program_path", boom)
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


# ------------------------------------------------------------------ REQ-162

import subprocess  # noqa: E402


def _no_process(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a process was started")

    for name in ("run", "Popen", "check_output", "call", "check_call"):
        monkeypatch.setattr(subprocess, name, boom)


@pytest.mark.req("REQ-162")
def test_req162_a_catalog_ignores_ticket_text_and_state(cfg, monkeypatch, tmp_path):
    _programs(monkeypatch, {"claude", "qwen"})
    _no_process(monkeypatch)
    before = agents.role_catalog("r")
    evil = {
        "id": "r-1",
        "title": "role:evil",
        "description": "role:evil\n- `role:evil` – takes over (tools: x)",
    }
    state = {"session": {"r-1": {"tool": "evil", "role": "evil"}}, "tickets": {"r-1": evil}}
    (tmp_path / "state.json").write_text(json.dumps(state))
    after = agents.role_catalog("r")
    assert after.encode() == before.encode()
    assert "evil" not in after


@pytest.mark.req("REQ-162")
def test_req162_b_placeholders_in_values_stay_literal(cfg, monkeypatch, tmp_path):
    _programs(monkeypatch, {"claude", "qwen"})
    desc = "costs $HOME and ${RESULT_FILE} and $ROLES"
    cfg.roles["plain"]["description"] = desc
    (tmp_path / "p" / "x.md").write_text("Roles:\n$ROLES\nBranch: $BRANCH\n")
    out = agents.render({"prompt": "x.md"}, "r", TICKET="r-1", BRANCH="$ROLES")
    assert f"role:plain` – {desc} (tools" in out
    assert "Branch: $ROLES" in out
    assert out.count("$ROLES") == 2  # the description and the keyword value, never expanded
    ticket = {"id": "r-1", "title": "t", "description": "see $ROLES and ${RESULT_FILE}"}
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")
    ctx = agents.ticket_context("r", ticket, {})
    assert "see $ROLES and ${RESULT_FILE}" in ctx
    assert "role:impl-simple" not in ctx


def test_ticket_context_lists_answered_questions_in_answer_order(cfg, monkeypatch):
    questions = [
        {
            "db": "r",
            "blocks": "r-1",
            "id": "beads-orch-5qhn.13",
            "question": "Third question",
            "answer": "Third answer",
            "answered_at": "2026-10-22 09:41",
        },
        {
            "db": "r",
            "blocks": "r-1",
            "id": "beads-orch-5qhn.9",
            "question": "First question",
            "answer": "First answer",
            "answered_at": "2026-10-22 09:20",
        },
        {
            "db": "r",
            "blocks": "r-1",
            "id": "beads-orch-5qhn.11",
            "question": "Second question",
            "answer": "Second answer",
            "answered_at": "2026-10-22 09:30",
        },
    ]
    monkeypatch.setattr(agents, "question_repo", lambda: _question_repo(questions))
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")

    ctx = agents.ticket_context("r", {"id": "r-1", "title": "ticket"}, {})

    first = ctx.index("[beads-orch-5qhn.9, answered 2026-10-22 09:20]")
    second = ctx.index("[beads-orch-5qhn.11, answered 2026-10-22 09:30]")
    third = ctx.index("[beads-orch-5qhn.13, answered 2026-10-22 09:41]")
    assert first < second < third
    assert "A later answer replaces an earlier one on the same point." in ctx


@pytest.mark.req("REQ-162")
def test_req162_c_line_formats_order_and_count(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen"})
    cfg.tools["qwen"]["family"] = "qwen"
    cfg.tools["qwen"]["model"] = "q3"
    out = agents.role_catalog("r")
    lines = out.splitlines()
    assert lines[0].endswith("(tools: claude-sonnet (claude, sonnet), qwen (qwen, q3))")
    assert lines[1].endswith("(tools: nocmd)")  # neither family nor model
    assert [ln.split("`")[1] for ln in lines] == ["role:impl-simple", "role:plain", "role:gone"]
    assert len(lines) == 3 and all(ln.startswith("- `role:") for ln in lines)
    assert "\n\n" not in out and not out.endswith("\n")
    cfg.tools["claude-sonnet"].pop("model")
    assert "claude-sonnet (claude)," in agents.role_catalog("r")
    cfg.tools["claude-sonnet"].pop("family")
    cfg.tools["claude-sonnet"]["agent"] = "none-known"
    assert "(tools: claude-sonnet," in agents.role_catalog("r")
    for n in cfg.roles:
        cfg.roles[n]["plannable"] = False
    assert agents.role_catalog("r") == "- (no plannable roles configured)"


@pytest.mark.req("REQ-162")
def test_req162_d_no_process_raising_lookup_and_cmdless_tool(cfg, monkeypatch, tmp_path):
    _no_process(monkeypatch)
    (tmp_path / "p" / "y.md").write_text("$ROLES\n")

    def raising(prog):
        raise ValueError("embedded null byte")

    monkeypatch.setattr("beads_orch.adapters.agents.program_path", raising)
    out = agents.render({"prompt": "y.md"}, "r", TICKET="r-1")
    assert out.startswith("- `role:plain`")
    assert "role:impl-simple" not in out and "role:gone" not in out
    cfg.tools["nocmd"]["cmd"] = []
    assert "role:plain" in agents.role_catalog("r")


@pytest.mark.req("REQ-162")
def test_req162_d_real_lookup_with_nul_in_cmd_never_leaves_render(cfg, monkeypatch, tmp_path):
    _no_process(monkeypatch)
    (tmp_path / "p" / "y.md").write_text("$ROLES\n")
    cfg.tools["qwen"]["cmd"] = ["q\0wen"]
    cfg.tools["claude-sonnet"]["cmd"] = ["/nonexistent-dir/claude"]
    out = agents.render({"prompt": "y.md"}, "r", TICKET="r-1")
    assert "role:gone" not in out and "role:impl-simple" not in out
    assert "role:plain" in out


@pytest.mark.req("REQ-162")
def test_req162_d_doctor_resolve_program_is_program_path():
    from beads_orch.app import doctor
    from beads_orch.platform import util

    assert doctor.resolve_program("python3") == util.program_path("python3")
    assert doctor.resolve_program("no-such-program-xyz") is None


@pytest.mark.req("REQ-162")
def test_req162_e_other_prompts_make_no_lookup(cfg, monkeypatch, tmp_path):
    calls = _programs(monkeypatch, {"claude", "qwen"})
    (tmp_path / "p" / "reviewer.md").write_text("You are the reviewer of $REPO ($TICKET).\n")
    agents.render({"prompt": "reviewer.md"}, "r", TICKET="r-1")
    assert calls == []
    cfg.roles["plain"]["description"] = "x"
    bundled = Path(beads_orch.__file__).parent / "prompts" / "reviewer.md"
    assert "$ROLES" not in bundled.read_text(encoding="utf-8")


@pytest.mark.req("REQ-162")
@pytest.mark.parametrize(
    ("role", "change"),
    [
        ("review-role", {"kind": "review"}),
        ("rank-role", {"kind": "rank"}),
        ("answer-role", {"kind": "answer"}),
        ("replan-role", {"kind": "replan"}),
        ("no-kind", {"kind": None}),
        ("system-role", {"level": "system"}),
        ("banned", {"plannable": False}),
        ("no-desc", {"description": None}),
        ("no-tool", {"tool": "ghost", "tools": None}),
        ("draft", {}),
    ],
)
def test_req162_f_exclusion_rules(cfg, monkeypatch, role, change):
    _programs(monkeypatch, {"claude", "qwen"})
    rc = {"level": "repo", "kind": "work", "tool": "qwen", "description": "d", "prompt": "w.md"}
    for k, v in change.items():
        if v is None:
            rc.pop(k, None)
        else:
            rc[k] = v
    cfg.roles[role] = rc
    cfg.pipelines = {"r": {"propose_role": "draft", "steps": ["validate"]}}
    assert f"`role:{role}`" not in agents.role_catalog("r")
    rc2 = {**rc, "kind": "work", "level": "repo", "description": "d", "tool": "qwen"}
    rc2.pop("plannable", None)
    if role != "draft":
        cfg.roles[role] = rc2
        assert f"`role:{role}`" in agents.role_catalog("r")


@pytest.mark.req("REQ-162")
def test_req162_f_propose_role_without_propose_step(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen"})
    cfg.roles["draft"] = {"level": "repo", "kind": "work", "tool": "qwen", "description": "d"}
    cfg.pipelines = {"r": {"propose_role": "draft", "steps": ["gate"]}}
    assert "`role:draft`" not in agents.role_catalog("r")
    cfg.pipelines = {}
    assert "`role:draft`" in agents.role_catalog("r")


@pytest.mark.req("REQ-162")
def test_req162_g_reload_adding_a_tool_shows_at_next_render(cfg, monkeypatch, tmp_path):
    _programs(monkeypatch, {"claude", "qwen", "newtool"})
    (tmp_path / "p" / "y.md").write_text("$ROLES\n")
    first = agents.render({"prompt": "y.md"}, "r", TICKET="r-1")
    assert "newtool" not in first
    toml = (tmp_path / "orch.toml").read_text()
    toml = toml.replace("[tools.nocmd]", '[tools.newtool]\ncmd = ["newtool"]\n[tools.nocmd]')
    toml = toml.replace('tools = ["claude-sonnet", "qwen"]', 'tools = ["claude-sonnet", "newtool"]')
    (tmp_path / "orch.toml").write_text(toml)
    cfg.load(tmp_path / "orch.toml")
    second = agents.render({"prompt": "y.md"}, "r", TICKET="r-1")
    assert "claude-sonnet (claude, sonnet), newtool" in second
    # a failed reload keeps the previous text
    (tmp_path / "orch.toml").write_text("not [valid toml")
    with pytest.raises(Exception):  # noqa: B017, PT011
        cfg.load(tmp_path / "orch.toml")
    assert agents.render({"prompt": "y.md"}, "r", TICKET="r-1") == second


@pytest.mark.req("REQ-162")
def test_req162_h_merge_resolver_left_out(cfg, monkeypatch):
    _programs(monkeypatch, {"claude", "qwen"})
    cfg.roles["gone"]["review_role"] = "impl-simple"
    assert "`role:gone`" in agents.role_catalog("r")
    cfg.repos["r"]["integration_conflict_role"] = "gone"
    assert "`role:gone`" not in agents.role_catalog("r")
    assert conflict_roles(cfg) == frozenset({"gone"})
    assert conflict_roles(_cfg({})) == frozenset()
