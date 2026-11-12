"""The role-escalation and role-catalog doctor checks (ADR-0027 Decision 4)."""

from __future__ import annotations

import builtins
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import doctor, preflight
from beads_orch.app.cli import checks
from beads_orch.app.doctor import Context
from beads_orch.platform import config
from beads_orch.store import state


def _ctx(roles, repos=None, tools=None):
    cfg = SimpleNamespace(
        roles=roles,
        repos={"r": {}} if repos is None else repos,
        tools=tools or {"claude-sonnet": {"agent": "claude"}, "codex": {"agent": "codex"}},
        pipelines={},
    )
    return Context(cfg=cfg, config_error=None, repos=(), tools=())


def _role(**kw):
    return {"kind": "work", "tools": ["claude-sonnet"], "prompt": "worker.md", **kw}


def test_registered_after_programs():
    names = [c.name for c in doctor.checks()]
    assert names.index("role-escalation") == names.index("programs") + 1
    assert "role-catalog" in names
    for c in doctor.checks():
        if c.name in ("role-escalation", "role-catalog"):
            assert c.scope == "host" and c.needs_config and c.doc


def test_escalation_retry_warns():
    roles = {
        "impl-simple": _role(notes="implementer", escalate_to="impl-complex"),
        "impl-complex": _role(notes="implementer"),
    }
    (r,) = doctor._role_escalation(_ctx(roles))
    assert r.status == "warn"
    assert "impl-simple" in r.message and "impl-complex" in r.message
    assert "only a retry" in r.message and r.hint


def test_escalation_different_tools_ok():
    roles = {
        "a": _role(escalate_to="b"),
        "b": _role(tools=["codex"]),
    }
    (r,) = doctor._role_escalation(_ctx(roles))
    assert r.status == "ok"


def test_escalation_notes_unset_equals_empty():
    roles = {"a": _role(escalate_to="b"), "b": _role(notes="")}
    assert doctor._role_escalation(_ctx(roles))[0].status == "warn"


def test_escalation_tool_order_significant():
    roles = {
        "a": _role(tools=["claude-sonnet", "codex"], escalate_to="b"),
        "b": _role(tools=["codex", "claude-sonnet"]),
    }
    assert doctor._role_escalation(_ctx(roles))[0].status == "ok"


def test_escalation_bad_input_does_not_raise():
    roles = {
        "a": _role(escalate_to=3),
        "b": 5,
        "c": _role(escalate_to="missing"),
        "d": _role(escalate_to=""),
        "e": _role(escalate_to="b"),
    }
    (r,) = doctor._role_escalation(_ctx(roles))
    assert r.status == "ok"


def test_catalog_undescribed_work_role_warns():
    roles = {"impl-x": _role(), "impl-simple": _role()}
    res = doctor._role_catalog(_ctx(roles))
    assert [r.status for r in res] == ["warn"]
    assert "impl-x" in res[0].message and "plannable = false" in res[0].hint


def test_catalog_levels_and_dedup():
    roles = {"x": _role(), "y": _role(level="system")}
    repos = {"a": {}, "b": {"level": "system"}, "c": {}, "d": 1}
    res = doctor._role_catalog(_ctx(roles, repos))
    assert [r.message.split()[1] for r in res] == ["x", "y"]


def test_catalog_cross_family_single_family_warns():
    roles = {
        "review": {"kind": "review", "tools": ["claude-sonnet"], "cross_family": True},
        "ok": {"kind": "review", "tools": ["claude-sonnet", "codex"], "cross_family": True},
        "off": {"kind": "review", "tools": ["claude-sonnet"]},
        "bad": 5,
    }
    res = doctor._role_catalog(_ctx(roles))
    assert [r.status for r in res] == ["warn"]
    assert "review role review" in res[0].message and "family claude" in res[0].message


def test_catalog_ok():
    roles = {"impl-simple": _role()}
    (r,) = doctor._role_catalog(_ctx(roles))
    assert r.status == "ok"


# --- REQ-167 (a), (b), (d), (e) and REQ-168 (c) ------------------------------------------------

ESC = "\x1b[31m"


def _warning_roles():
    """One role-escalation warning and two role-catalog warnings (undescribed, single family)."""
    return {
        "a": _role(notes="n", escalate_to="b"),
        "b": _role(notes="n", description="d"),
        "review": {"kind": "review", "tools": ["claude-sonnet"], "cross_family": True},
    }


@pytest.fixture
def role_checks_only(monkeypatch):
    names = ("role-escalation", "role-catalog")
    monkeypatch.setattr(doctor, "_REGISTRY", [c for c in doctor.checks() if c.name in names])


@pytest.mark.req("REQ-167")
def test_req167_a_checks_are_host_scoped_and_return_only_ok_or_warn():
    for ctx in (_ctx(_warning_roles()), _ctx({"impl": _role(description="d")})):
        for fn in (doctor._role_escalation, doctor._role_catalog):
            results = fn(ctx)
            assert results
            assert {r.status for r in results} <= {"ok", "warn"}
    scopes = {c.name: c.scope for c in doctor.checks()}
    assert scopes["role-escalation"] == scopes["role-catalog"] == "host"


@pytest.mark.req("REQ-167")
def test_req167_a_three_warnings_exit_zero(role_checks_only, monkeypatch, capsys):
    ctx = _ctx(_warning_roles())
    monkeypatch.setattr(checks, "_load_for_doctor", lambda path: None)
    monkeypatch.setattr("beads_orch.app.cli.main.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.parser.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.checks.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.show.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.candidates.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.control.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.metrics.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.status.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.approve.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.questions.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.work.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.setup.C", ctx.cfg)
    monkeypatch.setattr("beads_orch.app.cli.agent.C", ctx.cfg)
    monkeypatch.setattr(doctor, "make_context", lambda cfg, error=None: ctx)
    args = SimpleNamespace(config=None, gate=False, live=False, list=False, only=None)
    checks.cmd_doctor(args)  # a SystemExit(1) would fail the test
    out = capsys.readouterr().out
    assert out.count("warn ") == 3
    assert "doctor: 0 ok, 3 warn, 0 fail" in out


@pytest.mark.req("REQ-167")
def test_req167_b_checks_read_only_cfg_and_start_nothing(monkeypatch, tmp_path):
    class Sentinel:
        def __getattr__(self, name):
            raise AssertionError(f"global C read: {name}")

    calls: list[str] = []

    def spy(label):
        def _spy(*a, **k):
            calls.append(label)
            raise AssertionError(f"{label} called")

        return _spy

    real_open = open

    def guarded_open(file, mode="r", *a, **k):
        if any(m in mode for m in "wax+"):
            calls.append("open-for-writing")
            raise AssertionError("open for writing")
        return real_open(file, mode, *a, **k)

    monkeypatch.setattr(subprocess, "run", spy("subprocess.run"))
    monkeypatch.setattr(subprocess, "Popen", spy("subprocess.Popen"))
    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(Path, "write_text", spy("write_text"))
    monkeypatch.setattr(Path, "write_bytes", spy("write_bytes"))
    monkeypatch.setattr(state, "save_state", spy("state.save_state"))
    monkeypatch.setattr(config, "C", Sentinel())
    monkeypatch.setattr(doctor, "git", spy("git"), raising=False)
    monkeypatch.setattr(doctor, "sh", spy("sh"), raising=False)
    monkeypatch.setattr(doctor, "all_dbs", spy("all_dbs"))
    cfg_ctx = _ctx(_warning_roles())
    lines = doctor.run(cfg_ctx, only=["role-escalation", "role-catalog"])
    assert [ln.status for ln in lines] == ["warn", "warn", "warn"]
    assert calls == []


@pytest.mark.req("REQ-167")
@pytest.mark.req("REQ-168")
def test_req167_c_pair_warns_once_naming_both_and_req168_c_single_family_warns():
    roles = _warning_roles()
    (esc,) = doctor._role_escalation(_ctx(roles))
    assert esc.status == "warn" and "a" in esc.message and "b" in esc.message
    res = doctor._role_catalog(_ctx(roles))
    # b and a are undescribed plannable roles; review has one family only
    assert sum("review role review" in r.message for r in res) == 1
    assert all(r.status == "warn" for r in res)


@pytest.mark.req("REQ-168")
def test_req168_c_single_family_cross_family_warns_even_with_description():
    roles = {
        "review": {
            "kind": "review",
            "tools": ["claude-sonnet", "claude-sonnet"],
            "cross_family": True,
            "description": "x",
        }
    }
    res = doctor._role_catalog(_ctx(roles))
    assert [r.status for r in res] == ["warn"]
    assert "cross_family" in res[0].message and "review" in res[0].message
    roles["review"]["tools"] = ["claude-sonnet", "codex"]
    assert doctor._role_catalog(_ctx(roles))[0].status == "ok"


@pytest.mark.req("REQ-167")
def test_req167_d_bad_types_and_esc_in_role_name_are_masked(role_checks_only):
    roles = {
        "a": _role(escalate_to=3),
        "x": 5,
        f"b{ESC}": _role(notes="n", escalate_to=f"c{ESC}"),
        f"c{ESC}": _role(notes="n"),
        f"r{ESC}": {"kind": "review", "tools": ["claude-sonnet"], "cross_family": True},
        "t": _role(tools=5),
    }
    lines = doctor.run(_ctx(roles))
    assert lines
    assert all(ln.status != "fail" for ln in lines)
    assert any("b?[31m" in ln.message and "c?[31m" in ln.message for ln in lines)
    assert any("review role r?[31m" in ln.message for ln in lines)
    for ln in lines:
        assert "\x1b" not in ln.message + ln.hint + ln.label


@pytest.mark.req("REQ-167")
def test_req167_e_warnings_never_fail_preflight(monkeypatch):
    ctx = _ctx(_warning_roles())
    seen: list[tuple[str, ...]] = []
    real_run = doctor.run

    def spy(c, only=None, **k):
        seen.append(tuple(only))
        return real_run(c, only=only, **k)

    ok = lambda ctx: [doctor.Result("ok", "stub")]  # noqa: E731
    stubs = [doctor.Check(n, "host", ok) for n in ("programs", "gate-shell")]
    roles = [c for c in doctor.checks() if c.name.startswith("role-")]
    monkeypatch.setattr(doctor, "_REGISTRY", [*stubs, *roles])
    monkeypatch.setattr(doctor, "run", spy)
    preflight.check(ctx.cfg)  # starts: no SystemExit
    assert seen == [("programs", "gate-shell")]
    # even if the role checks were in preflight's set, their warnings are no failure
    logged: list[str] = []
    monkeypatch.setattr(preflight, "log", logged.append)
    failures = preflight._run(
        ctx.cfg, ("programs", "gate-shell", "role-escalation", "role-catalog")
    )
    assert failures == []
    assert sum("warning" in m for m in logged) == 3


def _tier_cfg(roles, tools, general=None):
    return SimpleNamespace(
        roles=roles,
        repos={"r": {}},
        tools=tools,
        pipelines={},
        general=general or {"security_review_role": "security-review"},
    )


def _tiered_tools():
    return {
        "claude-haiku": {"cmd": ["claude"], "tier": "small", "family": "claude"},
        "qwen": {"cmd": ["qwen-prog"], "tier": "small", "family": "qwen"},
    }


@pytest.mark.req("REQ-458")
def test_req458_missing_local_model_doctor_line(monkeypatch):
    cfg = _tier_cfg({"impl-simple": {"kind": "work", "tier": "small"}}, _tiered_tools())
    monkeypatch.setattr(doctor, "resolve_program", lambda p: None if p == "qwen-prog" else p)
    out = doctor._programs(Context(cfg=cfg, config_error=None, repos=(), tools=()))
    warns = [r for r in out if r.status == "warn"]
    assert len(warns) == 1 and "qwen" in warns[0].message and "impl-simple" in warns[0].message
    assert all(r.status != "fail" for r in out)
    monkeypatch.setattr(doctor, "all_dbs", lambda: [])
    assert doctor.make_context(cfg).tools == ("claude-haiku",)


def test_missing_derived_tool_warns_for_each_role_sharing_it(monkeypatch):
    roles = {
        "impl-a": {"kind": "work", "tier": "small"},
        "impl-b": {"kind": "work", "tier": "small"},
    }
    cfg = _tier_cfg(roles, _tiered_tools())
    monkeypatch.setattr(doctor, "resolve_program", lambda p: None if p == "qwen-prog" else p)
    out = doctor._programs(Context(cfg=cfg, config_error=None, repos=(), tools=()))
    warns = [r.message for r in out if r.status == "warn"]
    assert any("impl-a" in m for m in warns) and any("impl-b" in m for m in warns)
    assert all(r.status != "fail" for r in out)


def test_listed_missing_tool_fails_and_nothing_resolving_fails_naming_role(monkeypatch):
    tools = _tiered_tools()
    cfg = _tier_cfg(
        {"impl-simple": {"kind": "work", "tier": "small"}, "plain": _role(tools=["listed"])},
        {**tools, "listed": {"cmd": ["listed-prog"]}},
    )
    monkeypatch.setattr(doctor, "resolve_program", lambda p: None if p == "listed-prog" else p)
    out = doctor._programs(Context(cfg=cfg, config_error=None, repos=(), tools=()))
    assert any(r.status == "fail" and "listed-prog" in r.message for r in out)
    assert not any(r.status == "fail" and "impl-simple" in r.message for r in out)
    monkeypatch.setattr(doctor, "resolve_program", lambda p: None)
    out = doctor._programs(Context(cfg=cfg, config_error=None, repos=(), tools=()))
    assert any(r.status == "fail" and "role impl-simple" in r.message for r in out)


@pytest.mark.req("REQ-458")
def test_req458_cross_family_tier_not_reachable():
    tools = {
        "codex": {"cmd": ["codex"], "tier": "frontier", "family": "gpt"},
        "claude-haiku": {"cmd": ["claude"], "tier": "small", "family": "claude"},
        "claude-sonnet": {"cmd": ["claude"], "tier": "standard", "family": "claude"},
    }
    roles = {
        "impl-codex": {"kind": "work", "tools": ["codex"], "review_role": "review"},
        "review": {"kind": "review", "cross_family": True, "tier": "standard"},
    }
    out = doctor._role_catalog(
        Context(cfg=_tier_cfg(roles, tools), config_error=None, repos=(), tools=())
    )
    warns = [r for r in out if r.status == "warn" and "impl-codex" in r.message]
    assert len(warns) == 1
    msg = warns[0].message
    assert "review" in msg and "gpt" in msg and "frontier" in msg
    tools["claude-opus"] = {"cmd": ["claude"], "tier": "frontier", "family": "claude"}
    out = doctor._role_catalog(
        Context(cfg=_tier_cfg(roles, tools), config_error=None, repos=(), tools=())
    )
    assert not [r for r in out if "impl-codex" in r.message]


@pytest.mark.req("REQ-705")
def test_req705_doctor_names_the_change_security_review():
    tools = {
        "codex": {"cmd": ["codex"], "tier": "frontier", "family": "gpt"},
        "claude-haiku": {"cmd": ["claude"], "tier": "small", "family": "claude"},
    }
    roles = {
        "impl-codex": {"kind": "work", "tools": ["codex"], "review_role": "review"},
        "review": {"kind": "review", "cross_family": True, "tier": "frontier"},
        "security-review": {"kind": "review", "cross_family": True, "tier": "frontier"},
    }
    out = doctor._role_catalog(
        Context(cfg=_tier_cfg(roles, tools), config_error=None, repos=(), tools=())
    )
    by_role = {r.message.split()[2]: r.message for r in out if "impl-codex" in r.message}
    assert "change security review" in by_role["security-review"]
    assert "change security review" not in by_role["review"]
