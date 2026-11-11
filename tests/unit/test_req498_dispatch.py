"""The dispatch, order and pause mechanisms are registered as default-on features (REQ-498)."""

from __future__ import annotations

from beads_orch.platform import hooks

PAGES = {
    "parallel-dispatch": "docs/guide/how/dispatch.md",
    "schedule-profiles": "docs/guide/how/dispatch.md",
    "expedite": "docs/guide/how/dispatch-order.md",
    "provider-pause": "docs/guide/how/pauses.md",
}


def test_req498_dispatch_registered() -> None:
    found = {f.name: f for f in hooks.builtin_features()}
    for name, page in PAGES.items():
        feature = found[name]
        assert feature.default_on is True
        assert feature.docs.startswith(page)
        assert feature.since == "0.48.0"
