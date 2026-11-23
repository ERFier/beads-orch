"""`orch logs`: list a ticket's journaled runs and print one run's log (ADR-0022 Decision 6)."""

from __future__ import annotations

import json
import os
from datetime import datetime

import pytest

from beads_orch.app import gate as gates

pytestmark = pytest.mark.component("ops")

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


# ---------------------------------------------------------------- orch metrics


def _metrics(ws, *args):
    import subprocess
    import sys

    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "metrics", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r.returncode, r.stdout + r.stderr


def _usage(cost=0.5):
    return {"input": 10, "cached_input": 5, "cache_write": 1, "output": 7, "cost_usd": cost}


def _parent_bd(tmp_path, monkeypatch, parents, log, fail=False):
    """A `bd` ahead of the fakes on PATH: `list --all` answers with `parent` fields (the fakes keep none)."""
    d = tmp_path / "parentbin"
    d.mkdir()
    exe = d / "bd"
    exe.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps({{'argv': sys.argv[1:]}}) + '\\n')\n"
        f"p = {parents!r}\n"
        f"if {fail!r} or sys.argv[1] != 'list' or '--all' not in sys.argv:\n"
        "    sys.exit(1)\n"
        "print(json.dumps([{'id': k, 'parent': v} for k, v in p.items()]))\n"
    )
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")


def _bd_calls(log):
    if not log.exists():
        return []
    return [json.loads(x)["argv"] for x in log.read_text().splitlines()]


def test_metrics_cost_per_change_and_total(workspace):
    ws = workspace()
    es = [_agent(A1, 10, ticket="x.1", usage=_usage()) for _ in range(10)]
    es += [_agent(A1, 10, ticket="x.2", usage=_usage()) for _ in range(10)]
    es += [_agent(A2, 5, ticket="x.2"), _agent(A2, 5, ticket="x.2")]
    es += [_gate(G1, 60, "attempt", ticket="x.1")]
    _write(ws, es, tail='{"v": 1, "type": "ag')
    rc, out = _metrics(ws)
    assert rc == 0
    row = next(ln for ln in out.splitlines() if ln.startswith("x "))
    assert "20/22 runs with usage" in row and "$10.00" in row
    assert out.splitlines()[0].split()[:2] == ["change", "runs"]
    tables = [ln.split()[0] for ln in out.splitlines() if ln.split()[:2] == ["change", "runs"]]
    assert tables == ["change"]
    for t in ("ticket", "role", "tool", "day"):
        assert f"{t} " in out
    assert "Total: 22 runs, agent 3m30s, gate 1m00s, cost $10.00 (20/22 runs with usage)" in out


def test_metrics_since(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "bd.log"
    _parent_bd(tmp_path, monkeypatch, {}, log)
    old, new = "2026-10-10T12:00:00+00:00", "2026-10-19T12:00:00+00:00"
    _write(ws, [_agent(old, 100, ticket="a.1"), _agent(new, 7, ticket="b.1"), _agent("junk", 1)])
    rc, out = _metrics(ws, "--since", "2026-10-17")
    assert rc == 0 and "b " in out and "a " not in out and "Total: 1 runs" in out
    assert _bd_calls(log) == []
    rc, out = _metrics(ws)
    assert "Total: 3 runs" in out
    rc, out = _metrics(ws, "--since", "17.10.2026")
    assert rc == 2


def test_metrics_no_journal_and_off(workspace):
    ws = workspace()
    rc, out = _metrics(ws)
    assert rc == 0 and "No run journal yet (" in out and "runs.jsonl" in out
    assert "journal is off" not in out
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace("[general]\n", "[general]\njournal = false\n", 1),
        encoding="utf-8",
    )
    rc, out = _metrics(ws)
    assert rc == 0 and "No run journal yet (" in out and "journal is off" in out


def test_metrics_parent_lookup_once(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "bd.log"
    parents = {"plain-1": "epic-7", "bad-1": "--evil", "np-1": ""}
    _parent_bd(tmp_path, monkeypatch, parents, log)
    es = [_agent(A1, 1, ticket="plain-1") for _ in range(3)]
    es += [_gate(G1, 1, "merge", ticket="plain-1")]
    es += [_agent(A1, 1, ticket="bad-1"), _agent(A1, 1, ticket="np-1")]
    es += [_agent(A1, 1, ticket="-x"), _agent(A1, 1, ticket="gone-1", repo="nope")]
    _write(ws, es)
    rc, out = _metrics(ws)
    assert rc == 0
    assert [ln for ln in out.splitlines() if ln.startswith("epic-7 ")][0].split()[1] == "3"
    for g in ("bad-1 ", "np-1 ", "-x ", "gone-1 "):
        assert any(ln.startswith(g) for ln in out.splitlines())
    calls = _bd_calls(log)
    assert [c[:4] for c in calls] == [["list", "--all", "--limit", "0"]]
    assert not any(c[0] == "show" for c in calls)


def test_metrics_bd_failure_maps_to_self(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "bd.log"
    _parent_bd(tmp_path, monkeypatch, {}, log, fail=True)
    _write(ws, [_agent(A1, 1, ticket="plain-1"), _agent(A1, 1, ticket="plain-2")])
    rc, out = _metrics(ws)
    assert rc == 0
    for g in ("plain-1 ", "plain-2 "):
        assert any(ln.startswith(g) for ln in out.splitlines())
    assert len(_bd_calls(log)) == 1


def test_metrics_spec_label(workspace):
    ws = workspace()
    _write(ws, [_agent(A1, 1, ticket="x.1")])
    d = ws.sys / ".orchestra"
    st = {"specs": {"csaf-toolkit:openspec/changes/my-change": {"epic": "x"}, "bad": 5}}
    (d / "state.json").write_text(json.dumps(st))
    rc, out = _metrics(ws)
    assert rc == 0 and "x (my-change)" in out


def test_metrics_csv(workspace, tmp_path):
    ws = workspace()
    evil = '=HYPERLINK("http://x")'
    _write(
        ws,
        [
            _agent(A1, 10, ticket=evil, usage=_usage(0.25)),
            _agent(A1, 5, ticket="a.1", tool="\tt"),
            _gate(G1, 3, "merge", ticket="a.1"),
        ],
    )
    out_dir = tmp_path / "o" / "csv"
    rc, out = _metrics(ws, "--csv", str(out_dir))
    assert rc == 0 and "Total: 2 runs" in out
    names = sorted(p.name for p in out_dir.iterdir())
    assert names == [
        f"metrics-{n}.csv" for n in ("change", "day", "hosts", "role", "scope", "ticket", "tool")
    ]
    import csv

    head = [
        "name",
        "runs",
        "agent_s",
        "gate_s",
        "input",
        "cached_input",
        "cache_write",
        "output",
        "cost_usd",
        "runs_with_usage",
        "runs_total",
    ]
    for n in names:
        with open(out_dir / n, encoding="utf-8", newline="") as f:
            want = [
                "scope",
                "host",
                "gate_workers",
                "nice",
                "gates",
                "reused",
                "gate_s",
                "median_s",
            ]
            if n == "metrics-hosts.csv":
                continue
            assert next(csv.reader(f)) == (want if n == "metrics-scope.csv" else head)
    with open(out_dir / "metrics-ticket.csv", encoding="utf-8", newline="") as f:
        rows = {r["name"]: r for r in csv.DictReader(f)}
    assert "'" + evil in rows
    r = rows["'" + evil]
    assert int(r["runs"]) == 1 and float(r["agent_s"]) == 10 and float(r["cost_usd"]) == 0.25
    assert int(r["runs_with_usage"]) == 1 and int(r["runs_total"]) == 1
    assert rows["a.1"]["cost_usd"] == ""
    with open(out_dir / "metrics-tool.csv", encoding="utf-8", newline="") as f:
        assert "'\tt" in [r["name"] for r in csv.DictReader(f)]


def test_metrics_csv_unwritable(workspace, tmp_path):
    ws = workspace()
    _write(ws, [_agent(A1, 1)])
    blocker = tmp_path / "file"
    blocker.write_text("x")
    rc, out = _metrics(ws, "--csv", str(blocker))
    assert rc == 1 and f"Cannot write {blocker}:" in out


def _tests_gate(start, **kw):
    t = {
        "slowest": [["t/a.py::x", 4.0], ["t/b.py::y", 1.5]],
        "files": [["t/a.py", 4.0, 2]],
        "groups": [["t", 5.5, 3]],
    }
    return _gate(start, 60, "merge", scope="full", tests=t, **kw)


def test_metrics_scope_table(workspace):
    ws = workspace()
    _write(ws, [_gate(G1, 60, "attempt"), _tests_gate(G2), _gate(G2, 5, "merge", outcome="reused")])
    rc, out = _metrics(ws)
    assert rc == 0
    lines = out.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("scope"))
    assert lines[i].split() == [
        "scope",
        "host",
        "profile",
        "gates",
        "reused",
        "gate",
        "time",
        "median",
    ]
    prof = ["workers", "auto,", "nice", "0"]
    assert lines[i + 1].split() == ["attempt", "-", *prof, "1", "0", "1m00s", "1m00s"]
    assert lines[i + 2].split() == ["full", "-", *prof, "2", "1", "1m05s", "1m00s"]
    assert lines.index(next(ln for ln in lines if ln.startswith("Total:"))) > i


def test_metrics_scope_per_profile(workspace, tmp_path):
    ws = workspace()
    G3 = "2026-10-01T10:30:00+00:00"
    _write(
        ws,
        [
            _gate(G1, 960, "merge", scope="full", gate_workers=4, nice=10),
            _gate(G2, 520, "merge", scope="full", gate_workers=None, nice=0),
            _gate(G3, 100, "merge", scope="full", gate_workers=4, nice=40),
        ],
    )
    out_dir = tmp_path / "csv"
    rc, out = _metrics(ws, "--csv", str(out_dir))
    assert rc == 0
    lines = out.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("scope"))
    assert lines[i + 1].split() == [
        "full",
        "-",
        "workers",
        "auto,",
        "nice",
        "0",
        "1",
        "0",
        "8m40s",
        "8m40s",
    ]
    assert lines[i + 2].split()[:7] == ["full", "-", "workers", "4,", "nice", "10", "1"]
    assert lines[i + 2].split()[-1] == "16m00s"
    assert lines[i + 3].split()[:3] == ["full", "-", "unknown"]
    import csv

    with open(out_dir / "metrics-scope.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [(r["gate_workers"], r["nice"], r["median_s"]) for r in rows] == [
        ("", "0", "520"),
        ("4", "10", "960"),
        ("", "", "100"),
    ]


def test_metrics_tests_option(workspace, tmp_path):
    ws = workspace()
    _write(ws, [_tests_gate(G2), _agent(A1, 5)])
    rc, out = _metrics(ws, "--tests")
    assert rc == 0 and "Total:" not in out
    assert "t/a.py::x  4.00 s  4.00 s      1" in out.replace("   ", "  ") or "4.00 s" in out
    assert "group" in out and "change" in out
    assert "gate_s  added_s  noise_s  est_s  added_tests  added_e2e" in " ".join(
        out.split()
    ).replace(
        "gate_s added_s noise_s est_s added_tests added_e2e",
        "gate_s  added_s  noise_s  est_s  added_tests  added_e2e",
    )
    d = tmp_path / "c"
    rc, out = _metrics(ws, "--tests", "--csv", str(d))
    assert rc == 0
    assert sorted(p.name for p in d.iterdir()) == [
        f"metrics-{n}.csv" for n in ("budget", "files", "groups", "tests", "trend")
    ]
    rc, out = _metrics(ws, "--tests", "--since", "2030-01-01")
    assert rc == 0 and out.strip() == "No gate in the window reported tests."
    junk = '{"type": "gate", "repo": ["r"], "ticket": 5}\n[1]\nnot json\n{"type": "gate"\n'
    _write(ws, [_tests_gate(G2)], tail=junk)
    rc, out = _metrics(ws, "--tests", "--csv", str(tmp_path / "junk"))
    assert rc == 0 and "added_e2e" in out


@pytest.mark.req("REQ-173")
def test_req173_d_metrics_tests_csv_is_read_only(workspace, tmp_path, monkeypatch):
    ws = workspace()
    evil = {
        "slowest": [["\x1b]52;c;ZXZpbA==\x07", 3.0], ['=HYPERLINK("http://x")', 2.0]],
        "files": [["‮f", 1.0, 1]],
        "groups": [["g\r", 1.0, 1]],
    }
    _write(ws, [_gate(G2, 60, "merge", scope="full", tests=evil)])
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))

    def snapshot():
        return {
            p: p.read_bytes()
            for p in sorted(ws.sys.rglob("*"))
            if p.is_file() and p.name != "runs.jsonl"
        }

    before = snapshot()
    d = tmp_path / "csvdir"
    rc, out = _metrics(ws, "--tests", "--csv", str(d))
    assert rc == 0
    for bad in ("\x1b", "\x07", "\r", "‮"):
        assert bad not in out
    writes = {"create", "update", "close", "reopen", "delete", "label", "comment", "note", "dep"}
    rows = [json.loads(x)["argv"] for x in log.read_text().splitlines()] if log.exists() else []
    assert not [r for r in rows if r and r[0] in writes]
    assert snapshot() == before
    assert sorted(p.name for p in d.iterdir()) == [
        f"metrics-{n}.csv" for n in ("budget", "files", "groups", "tests", "trend")
    ]
    assert (
        (d / "metrics-budget.csv")
        .read_text(encoding="utf-8")
        .startswith("change,gate_s,added_s,noise_s,est_s,added_tests,added_e2e")
    )
    cells = (d / "metrics-tests.csv").read_text(encoding="utf-8")
    assert "'=HYPERLINK" in cells


@pytest.mark.req("REQ-181")
def test_req181_c_metrics_tests_csv_changes_no_state_and_reads_malformed_lines(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    ref = _tests_gate("2026-10-17T11:00:00+00:00", ticket="other.1")
    tail = '{"type": "gate", "repo": ["r"], "ticket": 5}\n[1]\nnot json\n{"type": "gate"\n'
    d = _write(ws, [ref, _tests_gate(G2)], tail=tail)
    (d / "state.json").write_text('{"tickets": {}}\n', encoding="utf-8")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    state, runs = (d / "state.json").read_bytes(), (d / "runs.jsonl").read_bytes()

    rc, out = _metrics(ws, "--tests", "--csv", str(tmp_path / "csv"))

    assert rc == 0, out
    assert (d / "state.json").read_bytes() == state
    assert (d / "runs.jsonl").read_bytes() == runs
    rows = [json.loads(x)["argv"] for x in log.read_text().splitlines()] if log.exists() else []
    assert all(r and r[0] in {"show", "list"} for r in rows)


def _host_gate(start, dur, host, **kw):
    return _gate(start, dur, "merge", scope="full", host=host, cpus=4, **kw)


@pytest.mark.req("REQ-336")
@pytest.mark.parametrize(
    ("args", "rc", "must", "mustnot"),
    [
        pytest.param(
            ["--host", "a", "--tests"], 0, ["t/a.py::x", "t/a.py"], ["host b"], id="filter-tests"
        ),
        pytest.param(["--host", "a"], 0, ["Total: 1 runs"], ["\nb "], id="filter"),
        pytest.param(["--host", "unknown"], 0, ["Total: 1 runs"], ["\na "], id="unknown"),
        pytest.param(["--host", "c"], 0, ["no journal lines for host c"], ["Total:"], id="none"),
        pytest.param(["--host", "a b"], 2, ["--host"], ["Total:"], id="invalid"),
    ],
)
def test_req336_metrics_host(workspace, args, rc, must, mustnot):
    ws = workspace()
    _write(
        ws,
        [
            _agent(A1, 10, host="a"),
            _host_gate(G1, 60, "a", tests={"slowest": [["t/a.py::x", 4.0]], "files": []}),
            _tests_gate(G2, host="b"),
            _agent(A1, 5),
            _gate(G2, 5, "attempt"),
        ],
    )
    code, out = _metrics(ws, *args)
    assert code == rc
    for m in must:
        assert m in out
    for m in mustnot:
        assert m not in out


@pytest.mark.req("REQ-336")
def test_req336_metrics_host_table_and_csv(workspace, tmp_path):
    import csv

    ws = workspace()
    _write(
        ws,
        [
            _agent(A1, 10, host="a"),
            _host_gate(G1, 60, "a", cpu_model="Xeon", mem_mb=2048),
            _gate(G2, 5, "attempt"),
        ],
    )
    out_dir = tmp_path / "csv"
    rc, out = _metrics(ws, "--csv", str(out_dir))
    assert rc == 0
    lines = out.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("host  "))
    assert lines[i].split()[:3] == ["host", "cpu", "model"]
    assert lines[i + 1].split()[:4] == ["a", "Xeon", "2048", "4"]
    assert lines[i + 2].split()[:4] == ["unknown", "-", "-", "-"]
    with open(out_dir / "metrics-hosts.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["host", "cpu_model", "mem_mb", "cpus", "first", "last", "runs", "gates"]
    assert rows[1][:4] == ["a", "Xeon", "2048", "4"] and rows[2][:4] == ["unknown", "", "", ""]
    with open(out_dir / "metrics-scope.csv", encoding="utf-8", newline="") as f:
        assert next(csv.reader(f))[:3] == ["scope", "host", "gate_workers"]


@pytest.mark.req("REQ-336")
@pytest.mark.parametrize("host", ["a", "unknown"])
def test_req336_metrics_host_tests_budget_uses_only_the_selected_host(workspace, host):
    ws = workspace()
    other = "b" if host == "a" else "a"

    def gate(start, dur, h, n):
        t = {"slowest": [["t/a.py::x", 1.0]], "files": [["t/a.py", 1.0, n]], "groups": []}
        kw = {} if h == "unknown" else {"host": h}
        return _gate(start, dur, "merge", scope="full", cpus=4, tests=t, **kw) | {
            "ticket": "ref" if start < G1 else T
        }

    _write(
        ws,
        [
            gate("2026-10-16T10:00:00+00:00", 8, host, 5),
            gate(G1, 10, host, 7),
            gate(G2, 99, other, 50),
        ],
    )
    rc, out = _metrics(ws, "--host", host, "--tests", "--since", "2026-10-17")
    assert rc == 0, out
    row = next(ln for ln in out.splitlines() if ln.startswith("csaf-toolkit-1") and "+2.0" in ln)
    assert row.split()[1:3] == ["10.0", "+2.0"]
    assert "99.0" not in out
    assert ("host a" in row) == (host == "a")
    assert f"host {other}" not in out


@pytest.mark.req("REQ-336")
def test_req336_metrics_host_controls_never_reach_terminal_or_csv(workspace, tmp_path):
    ws = workspace()
    bad = "2026-10-17T12:00:00\x1b[2J\x07"
    _write(ws, [_host_gate(bad, 60, "a", cpu_model="Xe\x1bon")])
    d = tmp_path / "csv"
    rc, out = _metrics(ws, "--csv", str(d))
    assert rc == 0, out
    text = out + (d / "metrics-hosts.csv").read_text(encoding="utf-8")
    assert "\x1b" not in text and "\x07" not in text


RAW_ID = "0123456789abcdef0123456789abcdef"
HOSTNAME = "alices-laptop.example"


@pytest.fixture
def host_sources(tmp_path, monkeypatch):
    """A machine-id file and a host name that must never appear in any output."""
    from beads_orch.platform import schedule

    schedule.reset()
    (tmp_path / "machine-id").write_text(RAW_ID + "\n", encoding="utf-8")
    monkeypatch.setattr(schedule, "MACHINE_ID_FILES", (tmp_path / "machine-id",))
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: HOSTNAME)
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "machine.toml"))
    yield schedule
    schedule.reset()


@pytest.mark.req("REQ-334")
@pytest.mark.parametrize("source", ["machine-id", "hostname"])
def test_req334_hj1_no_raw_host_value_in_journal_status_doctor_or_csv(
    workspace, host_sources, tmp_path, monkeypatch, capsys, source
):
    import argparse
    import hashlib
    from datetime import UTC

    from beads_orch.adapters import agents as adapters_agents
    from beads_orch.app import doctor
    from beads_orch.app.cli import status as cli_status
    from beads_orch.app.doctor import make_context
    from beads_orch.platform.config import C

    if source == "hostname":
        monkeypatch.setattr(host_sources, "MACHINE_ID_FILES", (tmp_path / "absent",))
    raw = RAW_ID if source == "machine-id" else HOSTNAME
    hashed = hashlib.sha256(b"beads-orch host\0" + raw.encode()).hexdigest()[:12]
    ws = workspace()
    C.load(ws.sys / "orch.toml")
    t = datetime.now(UTC)
    run = {
        "res": {"status": "done"}, "timed_out": False, "exc": None, "returncode": 0,
        "log": None, "start": t, "end": t, "duration_s": 1.0,
    }  # fmt: skip
    # the production writers: the agent line (agents) and the gate line (gitops)
    adapters_agents._journal_run("csaf-toolkit", T, "fake", object(), "implementer", 1, "s", None,
                        run, "agent", False)  # fmt: skip
    gates.journal_gate(
        ticket=T, repo="csaf-toolkit", stage="merge", rerun_of=None, command="pytest", start=t,
        end=t, duration_s=1.0, outcome="passed", flaky=False, scope="full", cpus=4,
    )  # fmt: skip
    cli_status.cmd_status(argparse.Namespace())
    status = capsys.readouterr().out
    (check,) = doctor.run(make_context(C), only=["machine-settings"])
    assert (ws.sys / ".orchestra" / "runs.jsonl").is_file()
    out_dir = tmp_path / "csv"
    rc, metrics = _metrics(ws, "--csv", str(out_dir))
    assert rc == 0, metrics
    journal_text = (ws.sys / ".orchestra" / "runs.jsonl").read_text(encoding="utf-8")
    lines = [json.loads(x) for x in journal_text.splitlines()]
    assert [ln["host"] for ln in lines] == [hashed, hashed]
    assert hashed != hashlib.sha256(raw.encode()).hexdigest()[:12]  # the prefix matters
    csvs = "".join(p.read_text(encoding="utf-8") for p in sorted(out_dir.glob("*.csv")))
    assert hashed in status and hashed in check.message and hashed in csvs
    host_rows = (out_dir / "metrics-hosts.csv").read_text(encoding="utf-8")
    assert hashed in host_rows and hashed in metrics
    for text in (journal_text, status, check.message, metrics, csvs):
        for secret in (RAW_ID, HOSTNAME, "alices-laptop"):
            assert secret not in text


@pytest.mark.req("REQ-336")
def test_req336_hj3_hostile_journal_values_reach_no_terminal_or_csv(workspace, tmp_path):
    import csv

    ws = workspace()
    nasty = "Xe\x1b[31mon\x00\r\x9b2J\u2028"
    _write(
        ws,
        [
            _host_gate(G1, 60, "ok-host", cpu_model="Xeon \x1b[2J"),
            _host_gate(G2, 60, "nasty-host", cpu_model=nasty),
            _host_gate(G2, 61, "formula-host", cpu_model="=SUM(1)"),
            _host_gate(G2, 62, "bad\x1b[2Jhost\x07", cpu_model=nasty),
            _host_gate(G2, 63, "-cmd|calc", cpu_model="=SUM(1)"),
            _agent(A1, 10, host="\u202ehost\r\n"),
        ],
    )
    d = tmp_path / "csv"
    rc, out = _metrics(ws, "--csv", str(d))
    assert rc == 0, out
    texts = [out] + [p.read_text(encoding="utf-8") for p in sorted(d.glob("*.csv"))]
    for text in texts:
        for ch in text:
            assert ch in "\n\r" or (ord(ch) >= 32 and not 0x7F <= ord(ch) <= 0x9F), repr(ch)
        assert "\u2028" not in text and "\u202e" not in text
    with open(d / "metrics-hosts.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert "\r" not in "".join(c for r in rows for c in r)
    hosts = {r[0]: r for r in rows[1:]}
    assert {"ok-host", "nasty-host", "formula-host", "unknown"} <= set(hosts)
    assert not any("\x1b" in h for h in hosts)
    assert hosts["nasty-host"][1] == ""  # a model with control characters is dropped, not shown
    assert hosts["ok-host"][1] == ""  # so is the earlier one that holds an ESC sequence
    assert "nasty-host" in out and "formula-host" in out and "Xe" not in out
    for name, row in hosts.items():
        assert not name.startswith(("=", "+", "@")), name
        assert not row[1].startswith(("=", "+", "-", "@")), row
