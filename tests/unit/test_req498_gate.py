"""The gate mechanisms are registered as default-on features with guide pages (REQ-498, REQ-494)."""

from __future__ import annotations

from pathlib import Path

from beads_orch import hooks

ROOT = Path(__file__).resolve().parents[2]
NEW = {
    "acceptance-gate": "docs/guide/how/gate.md",
    "flaky-tests": "docs/guide/how/flaky-tests.md",
    "test-budget": "docs/guide/how/test-budget.md",
    "integration-branches": "docs/guide/how/integration-branches.md",
}


def test_req498_gate_debt_registered() -> None:
    features = hooks.builtin_features()
    feature = {f.name: f for f in features}["gate-debt"]
    assert feature.default_on is True
    assert feature.docs.startswith("docs/guide/how/gate-debt.md")
    assert feature in hooks.features_of_key("repos.db.gate_target_s", features)


def test_req498_gate_registered() -> None:
    found = {f.name: f for f in hooks.builtin_features()}
    for name, page in NEW.items():
        assert found[name].default_on is True
        assert found[name].docs.startswith(page)
        assert found[name].since == "0.48.0"
    backends, scope = found["gate-backends"], found["gate-scope"]
    assert backends.since == "0.46"
    assert backends.keys == ("repos.*.gate_backends", "repos.*.gate_backend_options")
    assert backends.docs.startswith("docs/guide/how/gate.md")
    assert scope.since == "0.19.0"
    assert scope.keys == ("repos.*.integration_test_command",)
    assert scope.docs.startswith("docs/guide/how/integration-branches.md")


def test_req494_gate_debt_page() -> None:
    text = (ROOT / "docs/guide/how/gate-debt.md").read_text(encoding="utf-8")
    assert "Features: `gate-debt`" in text
    assert "docs/reference/configuration.md" in text.replace("../../", "docs/")
    assert "gate_target_s" in text
    assert "adr/0028" in text or "openspec/specs/gate-debt/spec.md" in text
