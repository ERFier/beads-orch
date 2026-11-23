"""REQ-274: the summary and pipeline jobs of the loop write and remove their run entry.

Split from test_req_status_text.py: it calls `jobs`, a module of `dispatch`, directly.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

import pytest

from beads_orch.app import pool
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import jobs
from beads_orch.store import state
from tests.integration.test_req_status_text import REPO, ws  # noqa: F401  (ws is a fixture)

pytestmark = pytest.mark.component("dispatch")


@pytest.mark.parametrize(
    "kind,raises",
    [("summary", False), ("summary", True), ("pipeline", False), ("pipeline", True)],
)
def test_req274_loop_summary_and_pipeline_jobs_write_and_remove_run(
    ws,  # noqa: F811
    monkeypatch,
    kind,
    raises,
):
    runs = {}
    snapshots = []
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: {"runs": runs})
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: None)

    def inspect(s, *args, **kwargs):
        snapshots.append(dict(state.runs(s)))
        if raises:
            raise RuntimeError("stub failure")

    job = pool.Job("job-1", kind, frozenset(), None, None, None)
    if kind == "summary":
        monkeypatch.setattr("beads_orch.app.loop.housekeeping._summarize_waiting", inspect)
        monkeypatch.setattr("beads_orch.app.loop.jobs._summarize_waiting", inspect)
        run = lambda: jobs._run_summary_job(lambda: False, lambda: None, False, job)
    else:
        monkeypatch.setattr(loop.pipeline, "tick_repo", inspect)
        run = lambda: jobs._run_pipeline_job(
            REPO, datetime.now(UTC), datetime.now(UTC), lambda: None, lambda: False, job
        )

    if raises:
        with pytest.raises(RuntimeError, match="stub failure"):
            run()
    else:
        run()
    assert snapshots and snapshots[0]["job-1"]["kind"] == kind
    entry = snapshots[0]["job-1"]
    assert entry.get("db") == (REPO if kind == "pipeline" else None)
    assert entry["pid"] == os.getpid()
    assert entry["started"]
    assert entry["merging"] is None
    assert "job-1" not in state.runs({"runs": runs})
