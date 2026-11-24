"""The architecture review end to end with the fakes (REQ-702, ADR-0164 Decision 7)."""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_flow_change_integration import REPO, _configure

pytestmark = pytest.mark.component("change")

DEBT = [{"title": "Split cli.py", "details": "too big", "files": ["src/cli.py"]}]


@pytest.mark.req("REQ-702")
def test_req702_findings_filed_after_approval(workspace):
    ws = workspace()
    _configure(ws)
    tid = ws.bd(
        REPO,
        "create",
        "Architecture review of csaf-toolkit",
        "-t",
        "task",
        "-l",
        "role:impl-simple,architecture-review",
        "--metadata",
        '{"test": "true"}',
        "-d",
        "FAKE_ARCH: target\nFAKE_ARCH_DEBT: " + json.dumps(DEBT),
        "-p",
        "1",
    )["id"]
    ws.cycle(6)
    issues = ws.issues(REPO)
    assert issues[tid]["status"] == "closed"
    (cand,) = [x for x in issues.values() if "structural-debt" in x["labels"]]
    assert sorted(cand["labels"]) == ["openspec-candidate", "structural-debt"]
    assert cand["title"] == "Split cli.py" and cand["priority"] == 2
    assert tid in cand["description"]
    assert cand["id"] in (issues[tid].get("notes") or "")
