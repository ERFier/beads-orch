"""`orch logs`: list a ticket's journaled runs and print one run's log (ADR-0022 Decision 6)."""

from __future__ import annotations

import json
import os
from datetime import datetime

import pytest

T = "csaf-toolkit-1"


def _agent(start, dur, **kw):
    e = {
        "v": 1,
        "type": "agent",
        "ticket": T,
        "repo": "csaf-toolkit",
        "kind": "work",
        "tool": "claude-sonnet",
        "rerun": False,
        "start": start,
        "duration_s": dur,
        "status": "done",
        "class": None,
        "log": None,
        "transcript": None,
    }
    return e | kw


def _gate(start, dur, stage, **kw):
    e = {
        "v": 1,
        "type": "gate",
        "ticket": T,
        "repo": "csaf-toolkit",
        "stage": stage,
        "start": start,
        "duration_s": dur,
        "outcome": "passed",
        "flaky": False,
    }
    return e | kw


def _write(ws, entries, tail=""):
    d = ws.sys / ".orchestra"
    d.mkdir(exist_ok=True)
    text = "".join(json.dumps(e) + "\n" for e in entries) + tail
    (d / "runs.jsonl").write_text(text, encoding="utf-8")
    return d


def _logs(ws, *args):
    import subprocess
    import sys

    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "logs", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r.returncode, r.stdout + r.stderr


def _local(iso):
    return f"{datetime.fromisoformat(iso).astimezone():%Y-%m-%d %H:%M:%S}"


A1 = "2026-10-17T12:02:11+00:00"
G1 = "2026-10-17T12:14:20+00:00"
A2 = "2026-10-17T12:15:02+00:00"
G2 = "2026-10-17T12:31:02+00:00"


def _scenario(ws, **a2):
    return [
        _gate(G2, 312, "merge"),
        _agent(A1, 724),
        _agent(A2, 220, kind="review", tool="claude-opus", status="approved", **a2),
        _gate(G1, 312, "attempt"),
    ]


def test_listing_sorted(workspace):
    ws = workspace()
    _write(ws, _scenario(ws), tail='{"v": 1, "type": "ag')
    rc, out = _logs(ws, T)
    assert rc == 0
    rows = [ln.split() for ln in out.splitlines()[1:]]
    assert [r[0] for r in rows] == ["1", "-", "2", "-"]
    assert [r[-2] for r in rows] == ["12m04s", "5m12s", "3m40s", "5m12s"]
    assert "work claude-sonnet" in out and "attempt gate" in out and "merge gate" in out
    assert _local(A1) in out
    assert out.splitlines()[0].split() == ["#", "start", "what", "duration", "outcome"]


def test_rerun_flaky_and_bad_fields(workspace):
    ws = workspace()
    _write(
        ws,
        [
            _agent(A1, "x", rerun=True, status=None, **{"class": "timeout"}),
            _gate(G1, None, "rerun", flaky=True),
            _agent(None, float("nan"), status=None),
            _gate(G2, 1, "merge", outcome=5),
            {"v": 1, "type": "agent", "ticket": 5},
            {"v": 1, "type": "gate", "ticket": T, "repo": "csaf-toolkit", "stage": 3},
        ],
    )
    rc, out = _logs(ws, T)
    assert rc == 0 and "Traceback" not in out
    assert "work claude-sonnet (rerun)" in out and "timeout" in out
    assert "rerun gate" in out and "passed flaky" in out
    assert "? gate" in out


def test_last_prints_log_and_transcript(workspace):
    ws = workspace()
    d = ws.sys / ".orchestra"
    (d / "logs").mkdir(parents=True)
    log = d / "logs" / "a.log"
    log.write_text("hello\n\x1b[31mred\x1b[0m\tx\n", encoding="utf-8")
    _write(ws, _scenario(ws, log=str(log), transcript="/t/x.jsonl"))
    rc, out = _logs(ws, T, "--last")
    assert rc == 0
    assert "review claude-opus" in out and "hello" in out
    assert "?[31mred?[0m\tx" in out and "\x1b" not in out
    assert out.rstrip().endswith("Transcript: /t/x.jsonl")
    rc, out = _logs(ws, T, "--run", "1")
    assert "work claude-sonnet" in out and "Transcript: none recorded" in out
    assert "Log not available (no log recorded)." in out


def test_run_not_found_and_no_agent_runs(workspace):
    ws = workspace()
    _write(ws, [_agent(A1, 1), _agent(G1, 1), _agent(A2, 1)])
    rc, out = _logs(ws, T, "--run", "9")
    assert rc == 1 and "Run 9 not found; csaf-toolkit-1 has runs 1–3." in out
    rc, out = _logs(ws, T, "--run", "0")
    assert rc == 1 and "Run 0 not found" in out
    _write(ws, [_gate(G1, 1, "attempt")])
    rc, out = _logs(ws, T, "--last")
    assert rc == 1 and f"{T} has no agent runs." in out
    rc, out = _logs(ws, T, "--last", "--run", "1")
    assert rc == 2


def test_unknown_ticket_and_repo(workspace):
    ws = workspace()
    _write(ws, _scenario(ws))
    rc, out = _logs(ws, "nope-9")
    assert rc == 1 and "No journaled runs for nope-9." in out
    rc, out = _logs(ws, T, "--repo", "nope")
    assert rc == 1 and "Unknown repo 'nope'." in out
    rc, out = _logs(ws, T, "--repo", "csaf-pipeline")
    assert rc == 1 and "No journaled runs" in out
    rc, out = _logs(ws, T, "--repo", "csaf-toolkit")
    assert rc == 0


def test_journal_off_and_missing(workspace):
    ws = workspace()
    rc, out = _logs(ws, T)
    assert rc == 0 and "No run journal yet (" in out and "runs.jsonl" in out
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace("[general]\n", "[general]\njournal = false\n", 1),
        encoding="utf-8",
    )
    rc, out = _logs(ws, T)
    assert rc == 0 and "The run journal is off ([general] journal = false)." in out


def test_log_outside_logs_dir(workspace, tmp_path):
    ws = workspace()
    other = tmp_path / "other.log"
    other.write_text("secret\n")
    d = ws.sys / ".orchestra"
    (d / "logs").mkdir(parents=True)
    link = d / "logs" / "link.log"
    link.symlink_to(other)
    for p in (str(other), str(link), str(d / "logs" / "missing.log"), str(d / "logs"), 7, ""):
        _write(ws, [_agent(A1, 1, log=p)])
        rc, out = _logs(ws, T, "--last")
        assert rc == 0 and "Log not available (" in out and "secret" not in out


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs fifos")
def test_log_fifo_not_opened(workspace):
    ws = workspace()
    d = ws.sys / ".orchestra"
    (d / "logs").mkdir(parents=True)
    fifo = d / "logs" / "f.log"
    os.mkfifo(fifo)
    _write(ws, [_agent(A1, 1, log=str(fifo))])
    rc, out = _logs(ws, T, "--last")
    assert rc == 0 and "Log not available (not a regular file)." in out


def test_big_log_truncated(workspace):
    ws = workspace()
    d = ws.sys / ".orchestra"
    (d / "logs").mkdir(parents=True)
    log = d / "logs" / "big.log"
    mib = 1024 * 1024
    log.write_bytes(b"HEAD" + b"a" * (6 * mib - 8) + b"TAIL")
    _write(ws, [_agent(A1, 1, log=str(log))])
    rc, out = _logs(ws, T, "--last")
    assert rc == 0 and "(log truncated to the last 5 MiB)" in out
    assert "TAIL" in out and "HEAD" not in out
    assert 5 * mib <= len(out) < 5 * mib + 2000


def test_long_names_are_cut(workspace):
    ws = workspace()
    _write(ws, [_agent(A1, 1, tool="t" * 500, transcript="x" * 5000)])
    rc, out = _logs(ws, T, "--last")
    assert rc == 0 and "t" * 201 not in out and "x" * 4097 not in out
