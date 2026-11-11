"""The retries, roles and model-tier mechanisms are registered as features (REQ-498)."""

from __future__ import annotations

from beads_orch.platform import hooks

PAGES = {
    "retries-and-replans": "docs/guide/how/retries.md",
    "roles-and-tools": "docs/guide/how/roles-and-tools.md",
    "model-tiers": "docs/guide/how/model-tiers.md",
}


def test_req498_roles_registered() -> None:
    found = {f.name: f for f in hooks.builtin_features()}
    for name, page in PAGES.items():
        assert found[name].docs.startswith(page)
    for name in ("retries-and-replans", "roles-and-tools"):
        assert found[name].default_on is True
        assert found[name].since == "0.48.0"
    tiers = found["model-tiers"]
    assert tiers.since == "0.47"
    assert tiers.keys == ("tools.*.tier", "roles.*.tier")
