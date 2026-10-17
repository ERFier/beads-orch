"""Smoke tests for the single-repo variant of the `workspace` fixture."""

from __future__ import annotations

from tests.conftest import ROLES, roles_toml


def test_roles_toml_without_level_has_all_roles():
    text = roles_toml()
    for name in ROLES:
        assert f"[roles.{name}]" in text
