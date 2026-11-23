"""Security tests for `orch metrics` and `scripts/orch_stats.py` (REQ-112, REQ-116, REQ-117)."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import PROC_DEADLINE, install_fakes
from tests.integration.test_logs_metrics import (
    A1,
    A2,
    G1,
    G2,
    _agent,
    _bd_calls,
    _gate,
    _metrics,
    _parent_bd,
    _tests_gate,
    _usage,
    _write,
)

pytestmark = pytest.mark.component("telemetry")

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "orch_stats.py"
NAMES = [f"metrics-{n}.csv" for n in ("change", "day", "role", "ticket", "tool")]


def _bad_chars(text):
    return sorted(
        {
            hex(ord(c))
            for c in text
            if (ord(c) < 0x20 and c != "\n") or 0x7F <= ord(c) <= 0x9F or c == "‮"
        }
    )


def _hostile_journal():
    return [
        _agent(A1, 5, tool="x\x1b[2J", ticket="a.1"),
        _agent(A1, 5, status="\x1b]52;c;ZWNobyBoaQ==\x07", ticket="a‮.2", role="r\x9b"),
        _gate(G1, 1, "attempt", ticket="a‮.2", outcome="\x1b[31m"),
    ]


# ---------------------------------------------------------------- REQ-117


def test_req117_a_unchecked_ids_never_reach_bd(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "bd.log"
    _parent_bd(tmp_path, monkeypatch, {}, log)
    bad = ["--db=/tmp/x", "-x", "a b", "x\n"]
    es = [_agent(A1, 1, ticket=t) for t in bad]
    es.append(_agent(A1, 1, ticket="gone-1", repo="nope"))
    _write(ws, es)
    rc, out = _metrics(ws)
    assert rc == 0 and "Traceback" not in out
    assert _bd_calls(log) == []
    assert not log.exists() or all("/tmp/x" not in ln for ln in log.read_text().splitlines())
    assert _bad_chars(out) == []
    lines = out.splitlines()
    change = lines[: lines.index("") if "" in lines else len(lines)]
    names = [ln.split("  ")[0].strip() for ln in change[1:]]
    for g in ("--db=/tmp/x", "-x", "a b", "x", "gone-1"):
        assert g in names
    assert len(names) == 5


def test_req117_b_one_list_per_repo_and_option_parent(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "bd.log"
    _parent_bd(tmp_path, monkeypatch, {"p-1": "p-9", "q-1": "--help"}, log)
    es = [_agent(A1, 1, ticket="p-1") for _ in range(3)]
    es += [_agent(A1, 1, ticket="q-1"), _agent(A1, 1, ticket="q-1")]
    _write(ws, es)
    rc, out = _metrics(ws)
    assert rc == 0
    calls = _bd_calls(log)
    assert [c[:4] for c in calls] == [["list", "--all", "--limit", "0"]]
    assert not any(c[0] == "show" for c in calls)
    rows = {ln.split()[0]: ln.split() for ln in out.splitlines()[1:3] if ln.strip()}
    assert rows["p-9"][1] == "3"
    assert rows["q-1"][1] == "2"
    assert "--help" not in out


def _body_bd(tmp_path, monkeypatch, body, log):
    """A `bd` ahead of the fakes that answers `list --all` with the literal text `body`."""
    d = tmp_path / "bodybin"
    d.mkdir()
    exe = d / "bd"
    exe.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps({{'argv': sys.argv[1:]}}) + '\\n')\n"
        f"print({body!r})\n"
    )
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")


def test_req234_c_no_journal_string_in_bd_argv(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "bd.log"
    _parent_bd(tmp_path, monkeypatch, {"p-1": "--help", "p-2": "p-9"}, log)
    bad = ["--db=/tmp/x", "-x", "a b", "x\n", "--help"]
    strings = [*bad, "nope", "gone-1", "p-1"]
    for n, tickets in enumerate((bad, bad[:-1])):
        es = [_agent(A1, 1, ticket=t) for t in tickets]
        es.append(_agent(A1, 1, ticket="gone-1", repo="nope"))
        es.append(_agent(A1, 1, ticket="p-1"))
        es.append(_tests_gate(G2, ticket="p-1"))
        _write(ws, es)
        csv_dir = tmp_path / f"csv{n}"
        for args in ((), ("--tests",), ("--csv", str(csv_dir))):
            log.unlink(missing_ok=True)
            rc, out = _metrics(ws, *args)
            assert rc == 0 and "Traceback" not in out
            calls = _bd_calls(log)
            assert len(calls) <= 1
            for argv in calls:
                assert argv == ["list", "--all", "--limit", "0", *argv[4:]]
                assert argv == calls[0]
                assert not any(t in el for el in argv for t in strings)
            assert any(ln.startswith("p-1 ") for ln in out.splitlines())
            if n == 1:  # no journal ticket is named `--help`: the parent must not surface
                assert "--help" not in out
        if n == 1:
            for f in csv_dir.iterdir():
                assert "--help" not in f.read_text(encoding="utf-8")


def test_req234_c_dict_form_list_groups(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "bd.log"
    body = json.dumps({"issues": [{"id": "p-1", "parent": "p-9"}]})
    _body_bd(tmp_path, monkeypatch, body, log)
    _write(ws, [_agent(A1, 1, ticket="p-1"), _agent(A1, 1, ticket="p-1")])
    rc, out = _metrics(ws)
    assert rc == 0 and len(_bd_calls(log)) == 1
    assert [ln for ln in out.splitlines() if ln.startswith("p-9 ")][0].split()[1] == "2"


@pytest.mark.parametrize("body", ["not json at all", json.dumps([1, "x", None])])
def test_req234_c_unusable_list_maps_every_ticket_to_itself(workspace, tmp_path, monkeypatch, body):
    ws = workspace()
    log = tmp_path / "bd.log"
    _body_bd(tmp_path, monkeypatch, body, log)
    _write(ws, [_agent(A1, 1, ticket="p-1"), _agent(A1, 1, ticket="p-2")])
    rc, out = _metrics(ws)
    assert rc == 0 and "Traceback" not in out
    assert len(_bd_calls(log)) == 1
    for g in ("p-1 ", "p-2 "):
        assert any(ln.startswith(g) for ln in out.splitlines())


def test_req234_b_since_and_tests_one_call(workspace, tmp_path, monkeypatch):
    ws = workspace()
    log = tmp_path / "bd.log"
    _parent_bd(tmp_path, monkeypatch, {"p-1": "p-9"}, log)
    es = [_agent(A1, 1, ticket="p-1"), _agent(A1, 1, ticket="q-1"), _tests_gate(G2, ticket="p-1")]
    _write(ws, es)

    def names(out):
        lines = out.splitlines()
        change = lines[: lines.index("") if "" in lines else len(lines)]
        return [ln.split("  ")[0].strip() for ln in change[1:]]

    rc, plain = _metrics(ws)
    assert rc == 0
    for args in (("--since", "2000-01-01"), ("--tests",)):
        log.unlink(missing_ok=True)
        rc, out = _metrics(ws, *args)
        assert rc == 0
        calls = _bd_calls(log)
        assert len(calls) <= 1 and not any(c[0] == "show" for c in calls)
        if args[0] == "--since":
            assert names(out) == names(plain)
        else:
            assert "p-9" in out


def test_req117_c_csv_cells_are_formula_guarded(workspace, tmp_path):
    ws = workspace()
    evil = ['=HYPERLINK("http://x")', "-2", "\tlead", "+1", "@SUM(A1)"]
    es = [_agent(A1, 3, ticket=evil[0], tool="+1", role="@SUM(A1)", usage=_usage(0.5))]
    es += [_agent(A1, 2, ticket=t, tool="+1") for t in evil[1:3]]
    _write(ws, es)
    d = tmp_path / "csv"
    rc, out = _metrics(ws, "--csv", str(d))
    assert rc == 0
    seen = {}
    for n in NAMES:
        with open(d / n, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                seen.setdefault(n, []).append(r)
                assert r["name"][:1] not in ("=", "+", "-", "@", "\t", "\r")
                for k in ("runs", "runs_with_usage", "runs_total", "input", "output"):
                    int(r[k])
                for k in ("agent_s", "gate_s"):
                    float(r[k])
                if r["cost_usd"]:
                    float(r["cost_usd"])
    tickets = {r["name"] for r in seen["metrics-ticket.csv"]}
    assert {"'" + evil[0], "'-2", "'\tlead"} <= tickets
    assert "'+1" in {r["name"] for r in seen["metrics-tool.csv"]}


def test_req117_d_csv_target_must_be_a_directory_and_only_six_files(workspace, tmp_path):
    ws = workspace()
    _write(ws, [_agent(A1, 1, ticket="x.1", tool="../../evil", role="a/b")])
    blocker = tmp_path / "plain"
    blocker.write_text("keep")
    rc, out = _metrics(ws, "--csv", str(blocker))
    assert rc == 1 and f"Cannot write {blocker}" in out
    assert blocker.read_text() == "keep"
    d = tmp_path / "dir"
    rc, out = _metrics(ws, "--csv", str(d))
    assert rc == 0
    assert sorted(p.name for p in d.iterdir()) == sorted([*NAMES, "metrics-hosts.csv"])
    assert not (tmp_path / "evil").exists()


# ---------------------------------------------------------------- REQ-116


def test_req116_metrics_output_is_printable(workspace, tmp_path):
    ws = workspace()
    _write(ws, _hostile_journal())
    rc, out = _metrics(ws, "--csv", str(tmp_path / "c"))
    assert rc == 0 and "Traceback" not in out
    assert _bad_chars(out) == []
    assert "Total: 2 runs" in out


def _script(tmp_path, entries):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    install_fakes(bin_dir, fallback=True)
    beads = tmp_path / ".beads"
    beads.mkdir()
    (beads / "db.json").write_text(json.dumps({"n": 0, "i": {}, "kids": {}}))
    data = tmp_path / "data"
    (data / "logs").mkdir(parents=True)
    (data / "runs.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8"
    )
    r = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            str(tmp_path),
            "--data-dir",
            str(data),
            "--out",
            str(tmp_path / "out"),
            "--markdown",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=PROC_DEADLINE,
        env={
            **os.environ,
            "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
            "HOME": str(tmp_path),
            "BEADS_DIR": str(beads),
        },
    )
    return r


def test_req116_stats_script_output_is_printable(tmp_path):
    es = [e | {"end": A2, "model": "m\x1b[2J‮"} for e in _hostile_journal() if e["type"] == "agent"]
    r = _script(tmp_path, es)
    assert "Traceback" not in r.stderr
    assert _bad_chars(r.stdout) == []
    assert _bad_chars(r.stderr) == []


# ---------------------------------------------------------------- REQ-112 (a)


def test_req112_metrics_survives_malformed_fields(workspace):
    ws = workspace()
    _write(
        ws,
        [
            _agent(A1, "x"),
            _agent(A1, 1, ticket=5),
            _agent(A1, 1, usage=[]),
            _agent(A1, 1, usage={"input": "x", "cost_usd": "y"}),
            _agent(A1, 1, repo=None, role=7),
        ],
        tail="[1, 2]\nnull\n",
    )
    rc, out = _metrics(ws)
    assert rc == 0 and "Traceback" not in out and "Total: 5 runs" in out


def test_req112_stats_script_survives_malformed_fields(tmp_path):
    es = [
        _agent(A1, "x", end=A2),
        _agent(A1, 1, ticket=5, end=A2),
        _agent(A1, 1, usage=[], end=A2),
        _agent(A1, 1, usage={"input": "x", "cost_usd": []}, end=A2),
        _gate(G1, "x", "attempt"),
        _gate(G1, 1, "merge", ticket=5),
    ]
    r = _script(tmp_path, es)
    assert "Traceback" not in r.stderr and "Traceback" not in r.stdout


# ---------------------------------------------------------------- run-metrics scenarios


def test_cost_per_change_scenario(workspace):
    ws = workspace()
    es = [_agent(A1, 10, ticket="e.1", usage=_usage(1.0)) for _ in range(2)]
    es += [_agent(A1, 10, ticket="e.2", usage=_usage(0.25)), _agent(A1, 4, ticket="f.1")]
    _write(ws, es)
    rc, out = _metrics(ws)
    assert rc == 0
    rows = {ln.split()[0]: ln for ln in out.splitlines() if ln.startswith(("e ", "f "))}
    assert "$2.25" in rows["e"] and "3/3 runs with usage" in rows["e"]
    assert "-" in rows["f"] and "0/1 runs with usage" in rows["f"]
    assert "cost $2.25 (3/4 runs with usage)" in out


def test_window_scenario(workspace):
    ws = workspace()
    old, new = "2026-10-01T12:00:00+00:00", "2026-10-20T12:00:00+00:00"
    _write(ws, [_agent(old, 9, ticket="o.1"), _agent(new, 4, ticket="n.1")])
    rc, out = _metrics(ws, "--since", "2026-10-10")
    assert rc == 0 and "Total: 1 runs" in out
    assert not any(ln.startswith("o ") for ln in out.splitlines())
    rc, out = _metrics(ws, "--since", "2026-10-25")
    assert rc == 0 and "Total: 0 runs" in out


def test_empty_journal_scenario(workspace):
    ws = workspace()
    rc, out = _metrics(ws)
    assert rc == 0 and "Traceback" not in out
    assert "No run journal yet (" in out and "runs.jsonl" in out


def test_empty_journal_file_prints_zero_totals(workspace):
    ws = workspace()
    _write(ws, [])
    rc, out = _metrics(ws)
    assert rc == 0 and "Traceback" not in out
    assert "Total: 0 runs" in out


def test_damaged_line_is_skipped_by_metrics(workspace):
    ws = workspace()
    _write(
        ws,
        [_agent(A1, 5, ticket="d.1"), _agent(A1, 5, ticket="d.2")],
        tail='{"v": 1, "type": "agent", "ticket": "zz.9\n{broken\n',
    )
    rc, out = _metrics(ws)
    assert rc == 0 and "Traceback" not in out
    assert "Total: 2 runs" in out and "zz" not in out


def test_req566_metrics_unchanged(workspace):
    ws = workspace()
    base = [_agent(A1, 5, ticket="m.1"), _gate(G1, 1, "attempt", ticket="m.1")]
    extra = [
        {"v": 1, "type": "bd-gc", "repo": "app", "ok": True, "duration_s": 1.0},
        {
            "v": 1,
            "type": "bd-calls",
            "repo": "app",
            "calls": {"show": 3},
            "cache_hits": 2,
            "run_s": 1.0,
            "wait_s": 0.0,
        },
    ]
    _write(ws, base)
    plain = _metrics(ws)
    _write(ws, [base[0], extra[0], base[1], extra[1]])
    assert _metrics(ws) == plain and plain[0] == 0


def test_req569_line_at_stop_of_run_once(workspace, tmp_path, monkeypatch):
    from tests.integration.test_bd_pass_cache import run_once

    ws = workspace()
    run_once(ws, tmp_path, monkeypatch)
    path = ws.sys / ".orchestra" / "runs.jsonl"
    entries = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
    lines = [e for e in entries if e.get("type") == "bd-calls"]
    repos = [e["repo"] for e in lines]
    assert repos and len(repos) == len(set(repos))  # one line per db with calls
    assert all(sum(e["calls"].values()) > 0 for e in lines)
