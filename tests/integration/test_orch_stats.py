"""The standalone statistics script prefers journal data and retains legacy runs."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.conftest import PROC_DEADLINE, install_fakes

pytestmark = pytest.mark.component("telemetry")

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "orch_stats.py"
START = 1792231200
RUN_COLUMNS = (
    "db ticket tool start rerun end model cost_usd input cache_read cache_write output "
    "test_s test_calls transcript minutes kind owner epic day"
).split()


def stamp(offset=0):
    return datetime.fromtimestamp(START + offset, UTC).isoformat()


def agent(**fields):
    return (
        dict(
            v=1,
            type="agent",
            repo="app",
            ticket="app-1.1",
            tool="claude-test",
            start=stamp(),
            end=stamp(120),
            model="configured",
            rerun=False,
        )
        | fields
    )


@pytest.fixture
def stats(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    install_fakes(bin_dir, fallback=True)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("BEADS_DIR", str(tmp_path / ".beads"))
    beads = tmp_path / ".beads"
    beads.mkdir()
    issues = {
        f"app-1.{n}": dict(
            id=f"app-1.{n}", title="Work", status="closed", labels=["role:impl"], issue_type="task"
        )
        for n in range(1, 5)
    }
    (beads / "db.json").write_text(json.dumps(dict(n=0, i=issues, kids={})))
    data = tmp_path / "data"
    (data / "logs").mkdir(parents=True)

    def run(entries=None, *, raw=b"", markdown=False, extra=()):
        if entries is not None:
            (data / "runs.jsonl").write_bytes(
                raw + b"".join((json.dumps(e) + "\n").encode() for e in entries)
            )
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--repo",
                str(tmp_path),
                "--data-dir",
                str(data),
                "--out",
                str(tmp_path / "out"),
                *(["--markdown"] if markdown else []),
                *extra,
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=PROC_DEADLINE,
        )
        tables = {}
        for f in (tmp_path / "out").glob("*.csv"):
            with f.open(newline="") as fh:
                tables[f.stem] = list(csv.DictReader(fh))
        return result.stdout, tables

    return tmp_path, data, run


def log(data, ticket="app-1.1", tool="claude-test", offset=0, rerun=False):
    name = f"app__{ticket}__{tool}__{START + offset}" + ("__rerun" if rerun else "") + ".log"
    path = data / "logs" / name
    path.touch()
    os.utime(path, (START + offset + 600, START + offset + 600))
    return path


def transcript(root, family, offset=0):
    if family == "claude":
        path = root / ".claude/projects/-tmp-orch-worktrees/session.jsonl"
        entries = [
            dict(
                timestamp=stamp(offset),
                type="cost-state",
                totalCostUSD=99,
                modelUsage={"legacy": dict(inputTokens=999, outputTokens=888)},
            )
        ]
    else:
        path = root / ".codex/sessions/session.jsonl"
        entries = [
            dict(timestamp=stamp(offset), type="turn_context", payload=dict(model="old")),
            dict(
                type="event_msg",
                payload=dict(
                    type="token_count",
                    info=dict(total_token_usage=dict(input_tokens=999, output_tokens=888)),
                ),
            ),
        ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))


@pytest.mark.parametrize("family", ["claude", "codex"])
def test_journal_overrides_log_and_transcript_usage(stats, family):
    root, data, run = stats
    matched = log(data, tool=family + "-test")
    log(data, ticket="app-1.2", offset=3600)
    transcript(root, family)
    stdout, tables = run(
        [
            agent(
                tool=family + "-test",
                log="/other-host/" + matched.name,
                start=stamp(1),
                end=stamp(61),
                transcript="/other-host/session.jsonl",
                usage=dict(
                    input=10,
                    cached_input=20,
                    cache_write=30,
                    output=40,
                    cost_usd=1.25,
                    models=["reported"],
                ),
            )
        ]
    )
    assert json.loads(stdout)["runs"] == 2
    rows = tables["runs"]
    assert list(rows[0]) == RUN_COLUMNS
    assert [r["ticket"] for r in rows] == ["app-1.1", "app-1.2"]
    assert rows[0]["input"] == "10"
    assert rows[0]["cache_read"] == "20"
    assert rows[0]["cache_write"] == "30"
    assert rows[0]["output"] == "40"
    assert rows[0]["cost_usd"] == "1.25"
    assert rows[0]["model"] == "reported"
    assert float(rows[0]["start"]) == START + 1
    assert float(rows[0]["end"]) == START + 61
    assert rows[0]["minutes"] == "1.0"
    assert tables["tickets"][0]["input_tok"] == "60"


@pytest.mark.parametrize("usage", [None, "invalid"])
@pytest.mark.parametrize("family", ["claude", "codex"])
def test_runs_without_journal_usage_keep_transcript_fallback(stats, family, usage):
    root, data, run = stats
    matched = log(data, tool=family + "-test")
    transcript(root, family)
    _, tables = run([agent(tool=family + "-test", log=str(matched), usage=usage)])
    assert tables["runs"][0]["input"] == "999"
    assert tables["runs"][0]["output"] == "888"


def test_req112_malformed_journal_is_skipped(stats):
    _, data, run = stats
    raw = (
        b'{"v":1,\n{"v":2}\n[1]\n\xff\xfe\n'
        + b"[" * 500_000
        + b"\n"
        + b"1" * 5000
        + b"\n"
        + b" " * (3 * (2**20 + 1))
        + json.dumps(agent()).encode()
        + b"\n"
        + b" " * (2**20)
        + b"\n"
        + ("\u00e9" * (2**19 + 1)).encode()
        + b"\n"
    )
    invalid = [
        agent(v=True),
        agent(v="1"),
        agent(v=2),
        agent(type="other"),
        agent(start=3),
        agent(start="bad"),
        agent(start="99999-01-01"),
        agent(start="0001-01-01T00:00:00+14:00"),
        agent(start="9999-12-31T23:59:59-14:00"),
    ]
    stdout, tables = run(invalid + [agent(log=None)], raw=raw)
    assert json.loads(stdout)["runs"] == 1
    assert tables["runs"][0]["minutes"] == "0.0"
    assert tables["runs"][0]["end"] == tables["runs"][0]["start"]
    assert not list((data / "logs").iterdir())


@pytest.mark.parametrize("tail", [b"", b" " * (3 * (2**20 + 1))], ids=["valid", "oversized"])
def test_req112_journal_without_final_newline(stats, tail):
    _, _, run = stats
    raw = json.dumps(agent()).encode() + (b"\n" + tail if tail else b"")
    stdout, tables = run([], raw=raw)
    assert json.loads(stdout)["runs"] == 1
    assert tables["runs"][0]["minutes"] == "0.0"


@pytest.mark.parametrize("bad", [None, True, -1, -1.5, "3", float("inf"), float("nan")])
def test_journal_field_types_and_zero_minute_failures(stats, bad):
    _, _, run = stats
    _, tables = run(
        [
            agent(
                repo=bad,
                ticket=bad,
                tool=bad,
                model=bad,
                log=bad,
                end=bad,
                rerun="true",
                transcript=bad,
                usage=dict(
                    input=bad,
                    cached_input=bad,
                    cache_write=bad,
                    output=bad,
                    cost_usd=bad,
                    models=bad,
                ),
            )
        ]
    )
    row = tables["runs"][0]
    assert row["minutes"] == "0.0"
    assert row["input"] == row["cache_read"] == row["cache_write"] == row["output"] == "0"
    assert float(row["cost_usd"]) == 0
    assert row["rerun"] == "0"
    assert row["transcript"] == (bad if isinstance(bad, str) else "journal")


def test_req116_journal_strings_are_printable_and_bounded(stats):
    _, _, run = stats
    stdout, tables = run(
        [
            agent(
                repo="r\n" + "a" * 220,
                ticket="t\x1b[2J" + "a" * 220,
                tool="x\x1b[2J" + "a" * 220,
                model="m\t" + "a" * 220,
                transcript="/p\r" + "a" * 4200,
                usage=dict(models=["m\x1b[2J" + "a" * 220, 3]),
            )
        ],
        markdown=True,
    )
    assert "\x1b" not in stdout
    row = tables["runs"][0]
    for col in ("db", "ticket", "tool", "model"):
        assert len(row[col]) == 200
        assert row[col].isprintable()
    assert len(row["transcript"]) == 4096
    assert row["transcript"].isprintable()
    assert row["tool"].startswith("x?[2J")


def test_journal_gate_durations_replace_transcript_estimates(stats):
    _, data, run = stats
    first = log(data)
    second = log(data, offset=300, rerun=True)
    gate = dict(
        v=1,
        type="gate",
        repo="app",
        ticket="app-1.1",
        start=stamp(200),
        outcome="failed",
        duration_s=30,
    )
    _, tables = run(
        [
            agent(log=str(first)),
            agent(log=str(second), start=stamp(300), end=stamp(360), rerun=True),
            gate,
            gate | dict(start=stamp(400), outcome="passed", duration_s=12),
            gate | dict(start=stamp(450), outcome="reused", duration_s=None),
            gate | dict(ticket="missing"),
            gate | dict(start=stamp(-1), duration_s="bad"),
        ]
    )
    rows = tables["runs"]
    assert [(r["test_s"], r["test_calls"]) for r in rows] == [("30.0", "2"), ("12.0", "1")]
    assert tables["tickets"][0]["test_min"] == "0.7"


def test_missing_journal_retains_legacy_csv_and_console_counts(stats):
    _, data, run = stats
    log(data)
    console = data / "console.log"
    console.write_text("[orch 10:00:00] app-1.1: gate flaky\n")
    stdout, tables = run(extra=["--orch-log", str(console)])
    assert json.loads(stdout)["runs"] == 1
    assert list(tables["runs"][0]) == RUN_COLUMNS
    assert tables["epics"][0]["gate_flaky"] == "1"


@pytest.mark.parametrize("log_value", ["", "/missing/log.log"])
def test_journal_runs_without_local_logs_and_empty_usage(stats, log_value):
    _, _, run = stats
    _, tables = run([agent(log=log_value, usage=dict(models=[]))], markdown=True)
    row = tables["runs"][0]
    assert row["minutes"] == ("2.0" if log_value else "0.0")
    assert row["model"] == "no-reply"
    assert row["transcript"] == "journal"


def test_journal_matches_legacy_rerun_and_imports_only_missing_usage(stats):
    root, data, run = stats
    first = log(data)
    second = log(data, offset=300, rerun=True)
    imported = root / "import.csv"
    columns = (
        "db ticket tool start rerun input cache_read cache_write output test_calls "
        "cost_usd test_s model transcript"
    ).split()
    with imported.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for offset, rerun in [(0, 0), (300, 1)]:
            writer.writerow(
                dict(
                    db="app",
                    ticket="app-1.1",
                    tool="claude-test",
                    start=START + offset,
                    rerun=rerun,
                    input=80,
                    cache_read=0,
                    cache_write=0,
                    output=10,
                    test_calls=1,
                    cost_usd=0.5,
                    test_s=40,
                    model="imported",
                    transcript="elsewhere",
                )
            )
    _, tables = run(
        [
            agent(log=str(first), usage=dict(input=5)),
            agent(log=str(second), start=stamp(300), end=stamp(360), rerun=True),
        ],
        extra=["--import-runs", str(imported)],
    )
    assert len(tables["runs"]) == 2
    assert tables["runs"][0]["input"] == "5"
    assert tables["runs"][1]["input"] == "80"
    assert tables["runs"][1]["cost_usd"] == "0.5"


def test_journal_gate_replaces_legacy_transcript_test_time(stats):
    root, data, run = stats
    matched = log(data)
    path = root / ".claude/projects/-tmp-orch-worktrees/session.jsonl"
    path.parent.mkdir(parents=True)
    entries = [
        dict(
            type="assistant",
            timestamp=stamp(),
            message=dict(
                content=[
                    dict(type="tool_use", name="Bash", id="test", input=dict(command="pytest"))
                ]
            ),
        ),
        dict(
            type="user",
            timestamp=stamp(90),
            message=dict(content=[dict(type="tool_result", tool_use_id="test")]),
        ),
    ]
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    _, tables = run(
        [
            agent(log=str(matched)),
            dict(
                v=1,
                type="gate",
                repo="app",
                ticket="app-1.1",
                start=stamp(200),
                outcome="passed",
                duration_s=15.5,
            ),
        ]
    )
    assert tables["runs"][0]["test_s"] == "15.5"
    assert tables["runs"][0]["test_calls"] == "1"


def test_journal_gates_preserve_older_runs_test_times(stats):
    root, data, run = stats
    log(data)
    log(data, offset=3600)
    imported = root / "older.csv"
    imported.write_text(
        "db,ticket,tool,start,rerun,input,cache_read,cache_write,output,test_calls,"
        "cost_usd,test_s,model,transcript\n"
        f"app,app-1.1,claude-test,{START},0,1,0,0,1,1,0,90,old,old\n"
    )
    _, tables = run(
        [
            dict(
                v=1,
                type="gate",
                repo="app",
                ticket="app-1.1",
                start=stamp(4200),
                outcome="passed",
                duration_s=12.5,
            )
        ],
        extra=["--import-runs", str(imported)],
    )
    assert [r["test_s"] for r in tables["runs"]] == ["90.0", "12.5"]
