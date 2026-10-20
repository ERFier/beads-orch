"""The role-escalation and role-catalog doctor checks (ADR-0027 Decision 4)."""

from __future__ import annotations

from types import SimpleNamespace

from beads_orch import doctor
from beads_orch.doctor import Context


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
