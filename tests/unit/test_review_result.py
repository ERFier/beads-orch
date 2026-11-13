"""Review result fields `checklist` and `late`, journaled finding counts, metrics table."""

from __future__ import annotations

import json
from argparse import Namespace
from datetime import UTC, datetime

from beads_orch.app.cli import metrics
from beads_orch.core import reviewresult
from beads_orch.platform import journal
from beads_orch.platform.config import C


def test_review_result_checklist_and_late_flags_are_parsed():
    res = {
        "status": "changes_requested",
        "checklist": [
            {"item": "REQ-1", "verdict": "ok"},
            {"item": "a.py", "verdict": "F1"},
            {"item": 3, "verdict": "ok"},
            "junk",
            {"item": "unknown keys", "verdict": "ok", "extra": 1},
        ],
        "findings": [{"id": "F1", "issue": "x", "late": True}, "text", {"late": "yes"}],
    }
    assert reviewresult.checklist(res) == [
        ("REQ-1", "ok"),
        ("a.py", "F1"),
        ("unknown keys", "ok"),
    ]
    assert reviewresult.finding_counts(res) == (3, 1)
    plain = {"status": "changes_requested", "findings": ["a"]}
    assert reviewresult.checklist(plain) == []
    assert reviewresult.finding_counts(plain) == (1, 0)
    assert reviewresult.finding_counts({"status": "approved"}) == (0, 0)  # no list: zero
    assert reviewresult.finding_counts({"summary": "no status"}) is None
    assert reviewresult.finding_counts(None) is None


def test_journal_counts_findings_and_metrics_rows_group_late_by_tool():
    lines = [
        {"type": "agent", "tool": "codex-terra", "findings": 3, "late_findings": 2},
        {"type": "agent", "tool": "codex-terra", "findings": 1, "late_findings": 0},
        {"type": "agent", "tool": "claude", "findings": 0, "late_findings": 0},
        {"type": "agent", "tool": "claude"},
        {"type": "agent", "tool": "claude", "findings": "x", "late_findings": 1},
    ]
    assert reviewresult.review_rows(lines) == [
        {"tool": "claude", "runs": 1, "findings": 0, "late": 0},
        {"tool": "codex-terra", "runs": 2, "findings": 4, "late": 2},
    ]


def _append(findings):
    t = datetime(2026, 10, 17, 12, tzinfo=UTC)
    return journal.append_agent(
        ticket="a.1", repo="r", role="rev", kind="review", tool="t", provider="p", model=None,
        attempt=1, rerun=False, session=None, start=t, end=t, duration_s=1.0, exit=0, cls=None,
        status="done", log=None, transcript=None, usage=None, findings=findings,
    )  # fmt: skip


def test_append_agent_writes_finding_counts_only_when_given(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    assert _append((3, 1)) and _append(None)
    first, second = journal.read()
    assert (first["findings"], first["late_findings"]) == (3, 1)
    assert "findings" not in second and "late_findings" not in second


def test_metrics_prints_review_findings_table_per_tool(tmp_path, monkeypatch, capsys):
    p = tmp_path / "runs.jsonl"
    monkeypatch.setattr(journal, "path", lambda: p)
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: {})
    monkeypatch.setattr(C, "repos", {"r": {}}, raising=False)
    base = {"v": 1, "type": "agent", "ticket": "a.1", "repo": "r", "kind": "review",
            "start": "2026-10-17T12:00:00+00:00", "duration_s": 1.0, "outcome": "done"}  # fmt: skip
    rows = [
        {**base, "tool": "codex", "findings": 3, "late_findings": 2},
        {**base, "tool": "claude", "findings": 1, "late_findings": 0},
    ]
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    metrics.cmd_metrics(Namespace(since=None, csv=None, tests=False))
    out = capsys.readouterr().out
    assert "review findings" in out and "late" in out
    lines = [ln.split() for ln in out.splitlines()]
    assert ["codex", "1", "3", "2"] in lines and ["claude", "1", "1", "0"] in lines


def test_checklist_is_logged_for_approvals_too(capsys):
    from beads_orch.app.kinds import review

    res = {"status": "approved", "checklist": [{"item": "a.py", "verdict": "ok"}]}
    review._log_checklist("r-1", res)
    assert "r-1: checklist of 1 items, 0 not ok" in capsys.readouterr().out
    review._log_checklist("r-1", {"status": "approved"})
    assert capsys.readouterr().out == ""
