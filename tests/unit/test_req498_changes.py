"""The change pipeline, candidate, decision and id guide pages are registered (REQ-498)."""

from __future__ import annotations

from beads_orch.platform import hooks
from tests.unit.test_doctor_config_coverage import coverage, load_context

PAGES = {
    "change-pipeline": "change-pipeline.md",
    "follow-up": "change-pipeline.md",
    "candidate-ranking": "candidates.md",
    "decision-records": "decision-records.md",
    "id-allocation": "id-allocation.md",
}


def test_req498_changes_registered():
    got = {f.name: f for f in hooks.builtin_features()}
    for name in ("decision-records", "id-allocation"):
        assert got[name].default_on is True
        assert got[name].since == "0.48.0"
    assert got["change-pipeline"].keys == ("repos.*.pipeline",)
    assert got["change-pipeline"].since == "0.17.0"
    assert got["follow-up"].keys == ("repos.*.pipeline.steps",)
    assert got["follow-up"].since == "0.39.0"
    assert got["candidate-ranking"].keys == ("roles.rank", "candidates.role")
    assert got["candidate-ranking"].since == "0.16.0"
    for name, page in PAGES.items():
        assert got[name].docs.startswith(f"docs/guide/how/{page}")


def test_req498_doctor_hint_names_guide_page(tmp_path):
    ctx = load_context(tmp_path)
    lines = [x for x in coverage(ctx) if "candidate-ranking" in x.message]
    assert lines and "docs/guide/how/candidates.md" in lines[0].hint
