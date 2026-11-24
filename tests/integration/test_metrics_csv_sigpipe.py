from __future__ import annotations

import json
import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("telemetry")


def test_metrics_csv_completes_when_stdout_reader_vanishes(workspace):
    """`orch metrics --tests --csv` exports its files although nobody reads stdout."""
    ws = workspace()
    entry = {
        "v": 1,
        "type": "gate",
        "ticket": "a.1",
        "repo": "r",
        "stage": "merge",
        "start": "2026-10-17T12:00:00+00:00",
        "duration_s": 10,
        "outcome": "passed",
        "scope": "full",
        "tests": {"slowest": [["a", 2.0]], "files": [["f", 1.0, 3]], "groups": [["g/h", 1.0, 3]]},
    }
    data = ws.sys / ".orchestra"
    data.mkdir(exist_ok=True)
    (data / "runs.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    out = ws.sys / "csv-out"
    p = subprocess.Popen(
        [sys.executable, "-m", "beads_orch", "metrics", "--tests", "--csv", str(out)],
        cwd=ws.sys,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    assert p.stdout is not None
    p.stdout.close()
    assert p.wait(timeout=60) == 0
    assert list(out.glob("metrics-*.csv"))
