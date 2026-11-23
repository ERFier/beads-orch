"""REQ-57 (b), REQ-58 (a)-(b) and REQ-60 (a)-(c): follow-ups and decisions by repo level.

REQ-58 runs in-process (`kinds._file_new_threats` with a fake `bd`), the review path being
heavier than the routing it proves; REQ-57 and REQ-60 drive `orch` end to end with the fakes.
"""

from __future__ import annotations

import pytest

from beads_orch.app.kinds import review
from beads_orch.platform.config import C
from tests.e2e.test_req_single_repo_followups import THREATS, _threat_tickets

pytestmark = pytest.mark.component("dispatch")


def test_req58_a_single_repo_threats_stay_in_app(workspace):
    ws = workspace(single=True)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    review._file_new_threats("app", "r1", "t1", {"priority": 2}, THREATS)
    found = _threat_tickets(ws, "app")
    assert len(found) == 2
    for x in found:
        assert "role:security-arch" in x["labels"]
        assert not any(label.startswith("role:system-") for label in x["labels"])


def test_req58_b_multi_repo_system_threat_goes_to_sys(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    review._file_new_threats("csaf-toolkit", "r1", "t1", {"priority": 2}, THREATS)
    in_sys = _threat_tickets(ws, "sys")
    in_repo = _threat_tickets(ws, "csaf-toolkit")
    assert len(in_sys) == 1
    assert "role:system-security-arch" in in_sys[0]["labels"]
    assert len(in_repo) == 1
    assert "role:security-arch" in in_repo[0]["labels"]
    assert "role:system-security-arch" not in in_repo[0]["labels"]
