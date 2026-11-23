"""Security tests for `orch logs` (REQ-115, REQ-116 a/b, REQ-112 b) and its spec scenarios."""

from __future__ import annotations

import os
import threading
import time

import pytest

from tests.integration.test_logs_metrics import (
    A1,
    A2,
    G1,
    G2,
    T,
    _agent,
    _gate,
    _local,
    _logs,
    _write,
)

pytestmark = pytest.mark.component("foundation")

MIB = 1024 * 1024
needs_fifo = pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs fifos")


def _logs_dir(ws):
    d = ws.sys / ".orchestra" / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _timed_logs(ws, *args, limit=30):
    """Run `orch logs` in a thread; fail when it does not return within `limit` seconds."""
    res = {}

    def go():
        res["r"] = _logs(ws, *args)

    th = threading.Thread(target=go, daemon=True)
    t0 = time.monotonic()
    th.start()
    th.join(limit)
    assert not th.is_alive(), "orch logs hung"
    return res["r"], time.monotonic() - t0


# ---- REQ-115 -------------------------------------------------------------------------------


def test_req115_a_paths_outside_logs_or_not_regular_files(workspace, tmp_path):
    ws = workspace()
    d = _logs_dir(ws)
    outside = tmp_path / "outside.txt"
    outside.write_text("SECRET-MARK\n")
    link = d / "link.log"
    link.symlink_to(outside)
    sub = d / "adir"
    sub.mkdir()
    for p in (
        "/etc/passwd",
        str(d / ".." / "state.json"),
        str(link),
        5,
        None,
        str(sub),
        str(outside),
    ):
        _write(ws, [_agent(A1, 1, log=p)])
        rc, out = _logs(ws, T, "--run", "1")
        assert rc == 0, p
        assert "Log not available" in out, p
        assert "SECRET-MARK" not in out and "root:" not in out, p


@needs_fifo
def test_req115_b_fifo_log_is_not_opened(workspace):
    ws = workspace()
    fifo = _logs_dir(ws) / "f.log"
    os.mkfifo(fifo)
    _write(ws, [_agent(A1, 1, log=str(fifo))])
    (rc, out), _ = _timed_logs(ws, T, "--run", "1")
    assert rc == 0 and "Log not available" in out


def test_req115_c_big_log_prints_only_the_tail(workspace):
    ws = workspace()
    log = _logs_dir(ws) / "big.log"
    log.write_bytes(b"HEAD-MARK" + b"a" * (6 * MIB - 18) + b"TAIL-MARK")
    _write(ws, [_agent(A1, 1, log=str(log))])
    rc, out = _logs(ws, T, "--run", "1")
    assert rc == 0
    assert "(log truncated to the last 5 MiB)" in out
    assert "TAIL-MARK" in out and "HEAD-MARK" not in out


@needs_fifo
def test_req115_d_transcript_fifo_is_printed_not_opened(workspace):
    ws = workspace()
    fifo = ws.root / "transcript.jsonl"
    os.mkfifo(fifo)
    _write(ws, [_agent(A1, 1, transcript=str(fifo))])
    (rc, out), _ = _timed_logs(ws, T, "--run", "1")
    assert rc == 0 and f"Transcript: {fifo}" in out


def test_req115_e_no_bd_call_and_unknown_repo(workspace, monkeypatch):
    ws = workspace()
    calls = ws.root / "bd-calls.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
    _write(ws, [_agent(A1, 1), _gate(G1, 1, "attempt")])
    for args in ((T,), (T, "--last"), (T, "--run", "1")):
        rc, _ = _logs(ws, *args)
        assert rc == 0
    rc, out = _logs(ws, T, "--repo", "nope")
    assert rc == 1 and "Unknown repo" in out
    assert not calls.exists() or calls.read_text() == ""


# ---- REQ-116 (a), (b) ---------------------------------------------------------------------


def test_req116_listing_and_log_output_is_plain_printable(workspace):
    ws = workspace()
    log = _logs_dir(ws) / "esc.log"
    log.write_bytes(
        b"ok\n\x1b[31mred\x1b[0m\nline\roverwrite\n\x9b2Jc1\tTAB\nbell\x07 del\x7f end\n"
        + "‮ rtl".encode()
        + b"\n"
    )
    evil = "x\x1b[2J"
    _write(
        ws,
        [
            _agent(
                A1,
                1,
                tool=evil,
                status="\x1b]52;c;cm0gLXJm\x07",
                transcript="/t/\x1b]0;pwned\x07.jsonl",
                log=str(log),
            ),
            _agent(A2, 1, kind="re\nview", status="a\r\nb"),
            _gate(G1, 1, "att\x1b[1mempt", outcome="p‮assed"),
        ],
    )
    for args in ((T,), (T, "--last"), (T, "--run", "1"), (T, "--run", "2")):
        rc, out = _logs(ws, *args)
        assert rc == 0, args
        for ch in out:
            o = ord(ch)
            assert ch in "\n\t" or (o >= 0x20 and not 0x7F <= o <= 0x9F), (args, hex(o))
            assert ch != "‮"
        table = out.split("\n\n")[0].splitlines()
        assert len(table) == (4 if len(args) == 1 else 2)
    rc, out = _logs(ws, T, "--run", "1")
    assert "TAB" in out and "\tTAB" in out


def test_req116_ticket_with_bidi_override_is_one_line(workspace):
    ws = workspace()
    t = "bad‮id\x1b[2J"
    _write(ws, [_agent(A1, 1, ticket=t)])
    for args in ((t,), (t, "--last"), ("nope‮\x9b-1",)):
        rc, out = _logs(ws, *args)
        assert "‮" not in out and "\x1b" not in out and "\x9b" not in out, args


# ---- REQ-112 (b) -------------------------------------------------------------------------


def test_req112_logs_survives_wrongly_typed_fields(workspace):
    ws = workspace()
    _write(
        ws,
        [
            _agent(A1, "x"),
            _agent(A2, 1, usage=[]),
            _agent(G1, 2, ticket=5),
            _gate(A2, "x", "attempt"),
            _gate(G1, [], {}),
            _agent(A1, 1, usage="x", log=[], transcript=7),
        ],
    )
    for args in ((T,), (T, "--last"), (T, "--run", "1")):
        rc, out = _logs(ws, *args)
        assert rc == 0 and "Traceback" not in out, args


# ---- spec scenarios ----------------------------------------------------------------------


def test_listing_runs_scenario(workspace):
    ws = workspace()
    _write(
        ws,
        [
            _gate(G2, 312, "merge"),
            _gate(G1, 312, "attempt"),
            _agent(A1, 724),
            _agent(A2, 220, kind="review", tool="claude-opus", status="approved"),
        ],
    )
    rc, out = _logs(ws, T)
    lines = out.splitlines()
    assert rc == 0 and lines[0].split() == ["#", "start", "what", "duration", "outcome"]
    assert len(lines) == 5
    assert lines[1].split()[0] == "1" and _local(A1) in lines[1] and "12m04s" in lines[1]
    assert lines[2].split()[0] == "-" and "attempt gate" in lines[2] and "5m12s" in lines[2]
    assert lines[3].split()[0] == "2" and "review claude-opus" in lines[3]
    assert "3m40s" in lines[3]
    assert lines[4].split()[0] == "-" and "merge gate" in lines[4] and "5m12s" in lines[4]


def test_unknown_run_number_scenario(workspace):
    ws = workspace()
    _write(ws, [_agent(A1, 1), _agent(A2, 1)])
    for n in ("3", "0", "-1"):
        rc, out = _logs(ws, T, "--run", n)
        assert rc == 1 and f"Run {n} not found; {T} has runs 1–2." in out


def test_damaged_line_scenario(workspace):
    ws = workspace()
    _write(ws, [_agent(A1, 1), _agent(A2, 1)], tail='{"v": 1, "type": "ag')
    d = ws.sys / ".orchestra" / "runs.jsonl"
    d.write_text("not json\n" + d.read_text(encoding="utf-8") + "[1]\n\n", encoding="utf-8")
    rc, out = _logs(ws, T)
    assert rc == 0 and "Traceback" not in out
    assert [ln.split()[0] for ln in out.splitlines()[1:]] == ["1", "2"]


def test_journal_off_scenario(workspace):
    ws = workspace()
    _write(ws, [_agent(A1, 1)])
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace("[general]\n", "[general]\njournal = false\n", 1),
        encoding="utf-8",
    )
    rc, out = _logs(ws, T)
    assert rc == 0 and "The run journal is off ([general] journal = false)." in out
    assert "start" not in out
