"""Gate phases in `orch metrics` and the gate-debt ticket (ADR-0108 Decision 6, REQ-536/537)."""

from __future__ import annotations

import csv
import json
from argparse import Namespace

import pytest

from beads_orch.app import debt as app_debt
from beads_orch.app import gate as gates
from beads_orch.app.cli import metrics as cli_metrics
from beads_orch.platform import journal
from beads_orch.platform.config import C


def gate(dur, phases=None, start="2026-10-17T12:00:00+00:00", **kw):
    e = {"v": 1, "type": "gate", "ticket": "a.1", "repo": "r", "stage": "merge", "start": start}
    e |= {"duration_s": dur, "outcome": "passed", "scope": "full"}
    if phases is not None:
        e["phases"] = [{"name": n, "duration_s": d, "rc": 0} for n, d in phases]
    return e | kw


@pytest.fixture
def metrics(tmp_path, monkeypatch, capsys):
    p = tmp_path / "runs.jsonl"
    monkeypatch.setattr(journal, "path", lambda: p)
    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: {})
    monkeypatch.setattr(C, "repos", {"r": {}}, raising=False)

    def go(lines, **kw):
        p.write_text("".join(json.dumps(e) + "\n" for e in lines), encoding="utf-8")
        cli_metrics.cmd_metrics(Namespace(since=None, csv=kw.get("csv"), tests=False))
        return capsys.readouterr().out

    return go


def by_phase(rows):
    return {r["phase"]: r for r in rows}


def test_req536_phase_medians(metrics):
    lines = [
        gate(700, [("pytest", 400), ("docs", 100)]),
        gate(800, [("pytest", 500), ("docs", 100)]),
    ]
    rows = by_phase(journal.phase_rows(lines))
    assert (rows["pytest"]["gates"], rows["pytest"]["median_s"]) == (2, 450)
    assert rows["pytest"]["total_s"] == 900
    assert rows["docs"]["median_s"] == 100
    assert rows["(unmarked)"]["median_s"] == 200  # 700-500 and 800-600
    assert [r["phase"] for r in journal.phase_rows(lines)][0] == "pytest"
    out = metrics(lines)
    assert "gate phases" in out and "(unmarked)" in out


def test_req536_csv(metrics, tmp_path):
    out = tmp_path / "out"
    metrics([gate(700, [("pytest", 400)])], csv=out)
    with open(out / "metrics-phases.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["repo", "stage", "scope", "phase", "gates", "median_s", "total_s"]
    assert rows[1] == ["r", "merge", "full", "pytest", "1", "400", "400"] or rows[1][:5] == [
        "r",
        "merge",
        "full",
        "pytest",
        "1",
    ]
    assert all(len(r) == 7 for r in rows)


def test_req536_no_phases(metrics, tmp_path):
    out = tmp_path / "out"
    text = metrics([gate(700)], csv=out)
    assert "gate phases" not in text
    assert "scope" in text
    assert not (out / "metrics-phases.csv").exists()
    assert journal.phase_rows([gate(700)]) == []
    over = journal.phase_rows([gate(100, [("a", 80), ("b", 80)])])
    assert by_phase(over)["(unmarked)"]["median_s"] == 0


def window(with_phases=True):
    lines = []
    for i in range(3):
        ph = [("mypy", 50 + i), ("pytest", 300 + i)] if with_phases else None
        lines.append(gate(400 + 10 * i, ph, start=f"2026-10-17T12:0{i}:00+00:00"))
    return lines


LAST = {"ticket": "t2", "start": "2026-01-01T00:02:00+00:00", "tests": {"slowest": [], "files": []}}


def block(text):
    return json.loads(text.split("```json\n", 1)[1].rsplit("\n```", 1)[0])


def test_req537_window_with_phases():
    text = app_debt.gate_debt_text("r", 410, 100, 3, LAST, window_lines=window())
    phases = block(text)["phases"]
    assert set(phases) == {"mypy", "pytest", "(unmarked)"}
    assert phases["mypy"] == {"gates": 3, "median_s": 51}
    assert phases["pytest"] == {"gates": 3, "median_s": 301}
    assert phases["(unmarked)"] == {"gates": 3, "median_s": 58}
    assert "show how much of the gate the tests take" in text
    assert text.endswith("\n```")


def test_req537_window_without_phases():
    plain = app_debt.gate_debt_text("r", 410, 100, 3, LAST)
    assert app_debt.gate_debt_text("r", 410, 100, 3, LAST, window_lines=window(False)) == plain
    assert "phases" not in block(plain)  # the diagnosis names the key; the data has none
    assert journal.debt_phases(window(False)) is None


def test_req537_test_prefix_name():
    lines = [gate(100, [("TEST:rm -rf x", 40)])]
    text = app_debt.gate_debt_text("r", 100, 10, 1, LAST, window_lines=lines)
    assert "TEST:rm -rf x" in block(text)["phases"]
    assert all(not ln.strip().upper().startswith("TEST:") for ln in text.splitlines())
    assert gates.gate_command({"id": "x", "description": text}) is None
