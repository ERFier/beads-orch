from __future__ import annotations

import pytest

from beads_orch.app.kinds import review
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("dispatch")

RESULT = b'{"status": "done", "summary": "s", "new_mitigations": [{"id": "REQ-1", "measure": "m"}]}'
THREATS = {"new_threats": [{"threat": "x", "system": True}, {"threat": "y"}]}


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _threats(ws, repo):
    return [x for x in ws.issues(repo).values() if x["title"].startswith("Update threat model:")]


def test_single_repo_system_threat_stays_in_own_repo(workspace):
    ws = workspace(single=True)
    _load(ws)
    review._file_new_threats("app", "r1", "t1", {"priority": 2}, THREATS)
    found = _threats(ws, "app")
    assert len(found) == 2
    for x in found:
        assert "role:security-arch" in x["labels"]
        assert "role:system-security-arch" not in x["labels"]


def test_multi_repo_system_threat_goes_to_system(workspace):
    ws = workspace()
    _load(ws)
    review._file_new_threats("csaf-toolkit", "r1", "t1", {"priority": 2}, THREATS)
    in_sys = _threats(ws, "sys")
    in_repo = _threats(ws, "csaf-toolkit")
    assert len(in_sys) == 1 and "role:system-security-arch" in in_sys[0]["labels"]
    assert len(in_repo) == 1 and "role:security-arch" in in_repo[0]["labels"]
