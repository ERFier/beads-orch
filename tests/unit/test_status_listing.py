"""`orch status` lists a ticket that carries both needs-human and human-task once (beads-orch-kt6r)."""

from __future__ import annotations

from pathlib import Path

from beads_orch import cli, schedule
from beads_orch import loop as loop_mod
from beads_orch.config import C


def test_ticket_with_both_labels_is_listed_once(monkeypatch, capsys):
    db = "csaf-toolkit"
    hold = {
        "id": "hold-1",
        "title": "Pipeline held at release",
        "labels": {"needs-human", "human-task"},
    }
    other = {"id": "task-2", "title": "Write docs", "labels": {"human-task"}}

    monkeypatch.setattr(cli, "all_dbs", lambda: [db])
    monkeypatch.setattr(cli, "open_issues", lambda d: [hold, other])
    monkeypatch.setattr(cli, "has_label", lambda d, x, lb: lb in x["labels"])
    monkeypatch.setattr(cli, "closed_with_labels", lambda d: [])
    monkeypatch.setattr(cli, "load_state", lambda: {})
    monkeypatch.setattr(cli, "q_all", lambda: [])
    monkeypatch.setattr(cli, "_inflight_lines", lambda *a: [])
    monkeypatch.setattr(cli, "_pipeline_lines", lambda *a: [])
    monkeypatch.setattr(cli, "_job_lines", lambda s: ([], set()))
    monkeypatch.setattr(loop_mod, "read_ready", lambda: {})
    monkeypatch.setattr(loop_mod, "_orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr(loop_mod, "_claimed_in_progress", lambda o: [])
    monkeypatch.setattr(cli, "_activity_lines", lambda now: [])
    monkeypatch.setattr(cli, "_refusal_line", lambda: None)
    monkeypatch.setattr(cli, "_changes_lines", lambda s, o: [])
    monkeypatch.setattr(schedule, "settings_path", lambda: Path("/nonexistent/schedule.json"))
    monkeypatch.setattr(schedule, "load", lambda path: None)
    monkeypatch.setattr(C, "tools", {}, raising=False)

    cli.cmd_status(None)
    out = capsys.readouterr().out

    assert "1 need you, 2 human tasks" in out
    assert out.count("   hold-1: ") == 1
    assert out.count("   task-2: ") == 1
