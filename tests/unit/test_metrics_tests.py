"""`journal.scope_rows`, `journal.test_tables` and `orch metrics --tests` (ADR-0028 Decision 5)."""

from __future__ import annotations

import csv
from argparse import Namespace
from datetime import date

import pytest

from beads_orch.app.cli import main as app_cli_main
from beads_orch.app.cli import metrics
from beads_orch.platform import journal


def g(start="2026-10-17T12:00:00+00:00", dur=10, stage="merge", **kw):
    e = {"v": 1, "type": "gate", "ticket": "a.1", "repo": "r", "stage": stage, "start": start}
    e |= {"duration_s": dur, "outcome": "passed"}
    return e | kw


def test_scope_rows_counts_reused_median():
    lines = [
        g(stage="attempt", dur=10),
        g(stage="attempt", dur=30),
        g(stage="attempt", dur=1000, outcome="reused"),
        g(scope="integration", dur=None),
        g(stage="release", dur=5),  # old line: full
        g(stage="rerun", rerun_of="attempt", dur=20),
        g(stage="other"),
        {"type": "agent"},
    ]
    rows = journal.scope_rows(lines)
    assert [r["scope"] for r in rows] == ["attempt", "integration", "full"]
    a, i, f = rows
    assert (a["gates"], a["reused"], a["gate_s"], a["median_s"]) == (4, 1, 1060, 20)
    assert (i["gates"], i["median_s"], i["gate_s"]) == (1, None, 0)
    assert f["gates"] == 1 and f["median_s"] == 5
    assert journal.scope_rows([]) == []


def tg(start, tests, **kw):
    return g(start, tests=tests, scope="full", **kw)


def test_tables_means_and_limits():
    lines = [
        tg(
            "2026-10-17T12:00:00+00:00",
            {
                "slowest": [["a", 2.0], ["b", 2.0]],
                "files": [["f", 1.0, 3]],
                "groups": [["g/h", 1.0, 3]],
            },
        ),
        tg(
            "2026-10-18T12:00:00+00:00",
            {"slowest": [["a", 4.0]], "files": [["f", 3.0, 5]], "groups": [["g/h", 3.0, 5]]},
        ),
    ]
    t = journal.test_tables(lines)
    assert t["tests"] == [
        {"test": "a", "mean": 3.0, "max": 4.0, "gates": 2},
        {"test": "b", "mean": 2.0, "max": 2.0, "gates": 1},
    ]
    assert t["files"] == [{"file": "f", "mean": 2.0, "tests": 5, "gates": 2}]
    assert t["groups"] == [{"group": "g/h", "mean": 2.0, "tests": 5, "gates": 2}]
    many = {
        "slowest": [[f"t{i:02d}", float(i)] for i in range(30)],
        "files": [[f"f{i:02d}", float(i), 1] for i in range(30)],
        "groups": [[f"g{i:02d}", float(i), 1] for i in range(30)],
    }
    t = journal.test_tables([tg("2026-10-17T12:00:00+00:00", many)])
    assert (len(t["tests"]), len(t["files"]), len(t["groups"])) == (20, 20, 30)
    assert t["tests"][0]["test"] == "t29"


def test_tables_skip_malformed():
    bad = [
        tg("2026-10-17T12:00:00+00:00", "x"),
        tg("2026-10-17T12:00:00+00:00", {"slowest": "x", "files": 3}),
        tg(
            "2026-10-17T12:00:00+00:00",
            {
                "slowest": [["a"], [1, 2], ["n", "s"], ["n", float("nan")], ["n", -1], "zz"],
                "files": [[1, "x", 2], ["f", 1.0, "c"], ["f", 1.0, True], ["f", 1.0, -1], ["f"]],
                "groups": None,
            },
        ),
        g(tests={"slowest": [["z", 1.0]]}, stage="attempt"),
    ]
    t = journal.test_tables(bad)
    assert t["tests"] == [{"test": "z", "mean": 1.0, "max": 1.0, "gates": 1}]
    assert t["files"] == [] and t["groups"] == []


def test_trend_order_and_filters():
    lines = [
        g("2026-10-19T12:00:00+00:00", 30, ticket="b"),
        g("2026-10-17T12:00:00+00:00", 10, ticket="a"),
        g("2026-10-18T12:00:00+00:00", 50, ticket="a"),
        g("2026-10-18T12:00:00+00:00", 99, ticket="a", outcome="failed"),
        g("2026-10-18T12:00:00+00:00", 99, ticket="a", stage="attempt"),
        g("2026-10-18T12:00:00+00:00", 99, ticket="a", scope="integration"),
        g("2026-10-18T12:00:00+00:00", None, ticket="c"),
        g("junk", 7, ticket="d"),
        g("2026-10-18T12:00:00+00:00", 5, ticket=None),
    ]
    rows = journal.test_tables(lines)["trend"]
    assert [(r["change"], r["gates"], r["median_s"]) for r in rows] == [
        ("a", 2, 30),
        ("b", 1, 30),
        ("d", 1, 7),
    ]
    assert rows[0]["first"] == "2026-10-17" or rows[0]["first"].startswith("2026-10-1")
    assert rows[2]["first"] == "-"
    rows = journal.test_tables(lines, lambda e: "all")["trend"]
    assert rows[0]["change"] == "all" and rows[0]["gates"] == 5


def _args(tmp_path, since=None, csv_dir=None):
    return Namespace(since=since, csv=csv_dir, tests=True)


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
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
    monkeypatch.setattr(app_cli_main.C, "repos", {"r": {}}, raising=False)

    def go(lines, **kw):
        import json

        p.write_text("".join(json.dumps(e) + "\n" for e in lines), encoding="utf-8")
        metrics.cmd_metrics(Namespace(since=kw.get("since"), csv=kw.get("csv"), tests=True))
        return capsys.readouterr().out

    return go


def test_cli_window_and_empty(run):
    data = {"slowest": [["a", 1.0]], "files": [["f", 1.0, 1]], "groups": [["g", 1.0, 1]]}
    old = tg("2026-10-01T12:00:00+00:00", data)
    assert "No gate in the window reported tests." in run([g()])
    out = run([old], since=date(2026, 10, 10))
    assert out.strip() == "No gate in the window reported tests."
    out = run([old])
    assert "1.00 s" in out and "No gate" not in out


def test_cli_trend_without_tests(run):
    out = run([g("2026-10-17T12:00:00+00:00", 70, scope="full")])
    assert out.splitlines()[0] == "No gate in the window reported tests."
    assert "change" in out and "1m10s" in out


def test_cli_csv(run, tmp_path):
    evil = "=cmd"
    data = {"slowest": [[evil, 1.5]], "files": [[evil, 1.5, 2]], "groups": [[evil, 1.5, 2]]}
    d = tmp_path / "o"
    run([tg("2026-10-17T12:00:00+00:00", data, ticket="a.1")], csv=d)
    assert sorted(p.name for p in d.iterdir()) == [
        f"metrics-{n}.csv" for n in ("budget", "files", "groups", "tests", "trend")
    ]
    with open(d / "metrics-tests.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows == [["test", "mean", "max", "gates"], ["'=cmd", "1.5", "1.5", "1"]]
    with open(d / "metrics-files.csv", encoding="utf-8", newline="") as f:
        assert next(csv.reader(f)) == ["file", "mean", "tests", "gates"]
    with open(d / "metrics-trend.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["change", "gates", "median_s", "first"] and rows[1][0] == "a"
    e = tmp_path / "empty"
    run([g(stage="attempt")], csv=e)
    assert list(e.iterdir()) == []


def test_cli_csv_unwritable(run, tmp_path):
    blocker = tmp_path / "f"
    blocker.write_text("x")
    data = {"slowest": [["a", 1.0]]}
    with pytest.raises(SystemExit) as ei:
        run([tg("2026-10-17T12:00:00+00:00", data)], csv=blocker / "sub")
    assert ei.value.code == 1


def test_huge_and_overflowing_values_never_raise(run):
    big = 10**400
    lines = [
        tg("2026-10-17T12:00:00+00:00", {"slowest": [["a", big]], "files": [["f", big, 1]]}),
        g(dur=big, scope="full"),
        g("0001-01-01T00:00:00+05:00", 5, scope="full"),
        g("9999-12-31T23:59:59-12:00", 5, scope="full", ticket="b.1"),
    ]
    assert journal.scope_rows(lines)[0]["gates"] == 4
    t = journal.test_tables(lines)
    assert t["tests"] == [] and t["files"] == []
    assert [r["change"] for r in t["trend"]] == ["a.1", "b.1"]
    run(lines)


def test_infinite_sums_and_medians_are_dashes(run, tmp_path):
    lines = [g(dur=1e308, scope="full"), g(dur=1e308, scope="full")]
    row = journal.scope_rows(lines)[0]
    assert row["gate_s"] is None and row["median_s"] is None
    assert journal.test_tables(lines)["trend"][0]["median_s"] is None
    out = run(lines, csv=tmp_path)
    assert "-" in out
    assert (tmp_path / "metrics-trend.csv").exists()


@pytest.mark.req("REQ-173")
def test_req173_b_malformed_tests_entries_are_skipped_without_exception(run):
    lines = [
        tg("2026-10-17T12:00:00+00:00", "x"),
        tg("2026-10-17T12:00:00+00:00", {"slowest": [["a"]]}),
        tg("2026-10-17T12:00:00+00:00", {"files": [[1, "x", 2]]}),
        tg("2026-10-17T12:00:00+00:00", {"slowest": [["a"]], "files": [[1, "x", 2]]}),
    ]
    t = journal.test_tables(lines)
    assert t["tests"] == [] and t["files"] == [] and t["groups"] == []
    run(lines)  # the console report does not raise either


@pytest.mark.req("REQ-173")
def test_req173_c_hostile_test_names_are_masked_on_the_console(run):
    names = ["\x1b]52;c;ZXZpbA==\x07", "\rspoof", "‮evil", "ok\nsecond"]
    data = {"slowest": [[n, 1.0 + i] for i, n in enumerate(names)]}
    out = run([tg("2026-10-17T12:00:00+00:00", data)])
    for bad in ("\x1b", "\x07", "\r", "‮"):
        assert bad not in out
    assert "second" not in out


@pytest.mark.req("REQ-173")
def test_req173_c_formula_test_name_gets_a_quote_in_every_csv(run, tmp_path):
    evil = '=HYPERLINK("http://x")'
    data = {"slowest": [[evil, 1.0]], "files": [[evil, 1.0, 1]], "groups": [[evil, 1.0, 1]]}
    run([tg("2026-10-17T12:00:00+00:00", data)], csv=tmp_path)
    for n in ("tests", "files", "groups"):
        with open(tmp_path / f"metrics-{n}.csv", encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        assert rows[1][0] == "'" + evil


@pytest.mark.req("REQ-181")
def test_req181_budget_table(run, tmp_path):
    def gt(start, dur, count, e2e, ticket, **kw):
        tests = {"count": count, "groups": [["tests/e2e", 1.0, e2e]]}
        return (
            tg(start, tests, dur=dur, ticket=ticket, **kw)
            if False
            else (tg(start, tests, ticket=ticket, **kw) | {"duration_s": dur})
        )

    evil = '=HYPERLINK("http://x")\x1b\u202e'
    ref = gt("2026-09-01T12:00:00+00:00", 400, 4000, 980, "r.1")
    new = gt("2026-10-17T12:00:00+00:00", 460, 4100, 1000, "a.1")
    noref = gt("2026-10-18T12:00:00+00:00", 30, 5, 1, "b.1", repo="other")
    fast = gt("2026-10-19T12:00:00+00:00", 395, 4100, 1000, evil)
    window = [new, noref, fast]
    history = [ref, *window, {"type": "gate"}, "x", {"type": "gate", "repo": ["r"]}]
    t = journal.test_tables(window, history=history)
    assert [r["change"] for r in t["budget"]] == [r["change"] for r in t["trend"]]
    rows = {r["change"]: r for r in t["budget"]}
    assert rows["a.1"] == {
        "change": "a.1",
        "gate_s": 460.0,
        "added_s": 60.0,
        "noise_s": None,
        "est_s": 9.2,
        "added_tests": 100,
        "added_e2e": 20,
        "suffix": " (workers auto, nice 0; 1 earlier like gates)",
    }
    assert rows["b.1"]["gate_s"] is None and rows["b.1"]["added_e2e"] is None
    assert rows[evil]["added_s"] == -65.0
    assert journal.test_tables(window)["budget"][0]["gate_s"] is None  # R outside the window
    assert journal.test_tables([])["budget"] == []
    custom = journal.test_tables(window, history=history, e2e_group={"r": "tests/unit"})
    assert {r["change"]: r for r in custom["budget"]}["a.1"]["added_e2e"] == 0

    out = run([ref, *window], csv=tmp_path)
    lines = out.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("change") and "gate_s" in ln)
    assert lines[i - 1] == ""
    assert lines[i].split() == [
        "change",
        "gate_s",
        "added_s",
        "noise_s",
        "est_s",
        "added_tests",
        "added_e2e",
        "like",
    ]
    assert lines[i + 2].split()[:7] == ["a", "460.0", "+60.0", "-", "+9.2", "+100", "+20"]
    assert lines[i + 2].endswith("workers auto, nice 0; 1 earlier like gates")
    assert any(ln.split() == ["b", "-", "-", "-", "-", "-", "-", "-"] for ln in lines)
    assert "\x1b" not in out and "\u202e" not in out and 'HYPERLINK("http://x")?' in out
    with open(tmp_path / "metrics-budget.csv", encoding="utf-8", newline="") as f:
        csv_rows = list(csv.reader(f))
    assert csv_rows[0] == [
        "change",
        "gate_s",
        "added_s",
        "noise_s",
        "est_s",
        "added_tests",
        "added_e2e",
    ]
    by = {r[0]: r[1:] for r in csv_rows[1:]}
    assert by["a"] == ["460", "60", "", "9.2", "100", "20"]
    assert by["b"] == ["", "", "", "", "", ""]
    assert float(by["'" + evil][1]) == -65

    def summary(count, group_count):
        return {"count": count, "groups": [["tests/unit", 10.0, group_count]]}

    earlier = [
        gt(f"2026-10-{day:02d}T12:00:00+00:00", 1 + (day - 1) * 100.05, 1, 0, f"p.{day}")
        for day in range(1, 4)
    ]
    reference = gt("2026-10-04T12:00:00+00:00", 10, 11, 0, "ref.1") | {"tests": summary(11, 11)}
    estimated = gt("2026-10-05T12:00:00+00:00", 32, 10, 0, "est.1") | {"tests": summary(10, 10)}
    est_csv = tmp_path / "estimate"
    est_out = run([*earlier, reference, estimated], csv=est_csv)
    assert any(
        ln.split()[:7] == ["est", "32.0", "+22.0", "148.3", "-3.2", "-1", "+0"]
        and ln.endswith("workers auto, nice 0; 4 earlier like gates")
        for ln in est_out.splitlines()
    ), est_out
    with open(est_csv / "metrics-budget.csv", encoding="utf-8", newline="") as f:
        est_rows = list(csv.reader(f))
    assert est_rows[0] == [
        "change",
        "gate_s",
        "added_s",
        "noise_s",
        "est_s",
        "added_tests",
        "added_e2e",
    ]
    est_by_change = {row[0]: row[1:] for row in est_rows[1:]}
    assert est_by_change["est"] == ["32", "22", "148.3", "-3.2", "-1", "0"]


def test_req748_scope_rows_show_a_standalone_row():
    rows = journal.scope_rows([g(stage="base", scope="standalone"), g(stage="base", scope="full")])
    assert [r["scope"] for r in rows] == ["standalone", "full"]
