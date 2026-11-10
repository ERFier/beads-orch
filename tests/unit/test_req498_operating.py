"""The state, flow, doctor and journal mechanisms are registered as features (REQ-498)."""

from __future__ import annotations

from beads_orch.platform import hooks

PAGES = {
    "state-in-beads": "docs/guide/how/state-in-beads.md",
    "flow-graph": "docs/guide/how/flow-graph.md",
    "doctor": "docs/guide/how/doctor.md",
    "run-journal": "docs/guide/how/run-journal.md",
}


def test_req498_operating_registered() -> None:
    found = {f.name: f for f in hooks.builtin_features()}
    for name, page in PAGES.items():
        assert found[name].docs.startswith(page)
        assert found[name].default_on is True
        assert found[name].since == "0.49.0"
