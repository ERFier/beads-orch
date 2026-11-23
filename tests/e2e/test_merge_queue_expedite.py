"""Merge queue order end to end: an expedited P2 unit merges before an older ready P1 unit.

Offline: the real `orch` runs against the fake `bd` and the fake agent in a temporary git repo.
"""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_flow import (
    _expedite_ticket,
    _mark,
    _orch_state_path,
    log,
)

pytestmark = pytest.mark.component("git")

DB = "csaf-toolkit"


def _add_mark(ws, mark):
    path = _orch_state_path(ws)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data["expedited"] = [*data.get("expedited", []), mark]
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("expedite", [True, False])
def test_expedited_p2_merges_before_older_p1(workspace, expedite):
    ws = workspace()
    older = _expedite_ticket(ws, "Update readme (Older)", 1)
    newer = _expedite_ticket(ws, "Update readme (Expedited)", 2)
    ws.orch("run", "--max", "2")
    for tid in (older, newer):
        assert "ready-to-merge" in ws.issues(DB)[tid]["labels"]

    if expedite:
        _add_mark(ws, _mark("ticket", newer))
    config = ws.sys / "orch.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "require_approval = true", "require_approval = false"
        ),
        encoding="utf-8",
    )
    ws.orch("run", "--once")
    for tid in (older, newer):
        assert ws.issues(DB)[tid]["status"] == "closed"

    merges = log(ws, DB, "log", "--merges", "--first-parent", "--format=%s", "develop")
    subjects = merges.splitlines()  # newest first
    pos = {tid: next(i for i, s in enumerate(subjects) if tid in s) for tid in (older, newer)}
    first, second = (newer, older) if expedite else (older, newer)
    assert pos[first] > pos[second], subjects  # the first merged sits deeper in the log
