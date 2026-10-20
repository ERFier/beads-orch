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
