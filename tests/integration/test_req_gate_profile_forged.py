"""REQ-283 (RJ10): a forged gate_workers/nice value matches no profile in any journal reader.

Each reader gets journal lines the test writes with forged values; the result must be the
`unknown` profile (or no profile at all) and the forged value never reaches a note, ticket text,
CSV cell, comparison or argv.
"""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import journal, loop, pool, schedule
from beads_orch.config import C
from tests.integration.test_gate_debt import DB, calls, debt_tickets
from tests.integration.test_gate_debt import env as debt_env  # noqa: F401  (fixture)
from tests.integration.test_logs_metrics import G1, G2, _gate, _metrics, _write
from tests.integration.test_req_gate_output import (  # noqa: F401  (fixtures)
    _gate_text,
    _sh_spy,
    cfg,
    repo,
)
from tests.integration.test_test_budget import (  # noqa: F401  (fixtures)
    bdlog,
    budget,
    env,
    line_logs,
    merge,
    written,
)

ESC = "\u001b[31m10"
FORGED = [True, "4", 10**30, ESC]
FIELDS = [(f, v) for f in ("gate_workers", "nice") for v in FORGED]
IDS = [f"{f}-{type(v).__name__}" for f, v in FIELDS]
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _texts(e):
    """Everything orch wrote or logged in a budget run, as one list of strings."""
    return [*written(e), *[x for x in e.logs if isinstance(x, str)], *[str(c) for c in e.bd]]


def _no_raw_value(texts, value):
    for t in texts:
        assert "\u001b" not in t
        assert str(value) not in t or value in (True, "4")  # short values collide with numbers


def _no_test_line(e):
    for _, *argv in e.bd:
        for a in argv:
            assert not any(ln.strip().upper().startswith("TEST:") for ln in str(a).splitlines())


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_budget_forged_gate_has_unknown_profile(bdlog, field, value):  # noqa: F811
    e = bdlog
    e.lines[0][field] = value  # an earlier gate forged the same way never matches the gate
    e.lines[1][field] = value
    assert merge(e) == (True, "", "")
    res = e.rec["test_budget"]
    assert res["profile"] is None and res["like_gates"] == 0
    assert res["wall_ref_ticket"] is None and res["added_s"] is None
    assert line_logs(e, "test budget ")
    (log,) = [x for x in e.logs if isinstance(x, str) and x.startswith("epic: test budget")]
    assert log.endswith("(unknown; 0 earlier like gates)")
    notes = [t for t in written(e) if t.startswith("Test budget exceeded")]
    notes += [t for t in written(e) if "exceeded the test budget" in t]
    assert notes
    for text in notes:
        assert text.split("\n")[0].endswith("(unknown; 0 earlier like gates).") or text.endswith(
            "(unknown; 0 earlier like gates)"
        )
    _no_raw_value(_texts(e), value)
    _no_test_line(e)


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_budget_forged_earlier_gate_is_no_wall_reference(bdlog, field, value):  # noqa: F811
    e = bdlog
    e.lines[0][field] = value
    assert merge(e) == (True, "", "")
    res = e.rec["test_budget"]
    assert res["profile"] == {"gate_workers": None, "nice": 0}
    assert res["like_gates"] == 0 and res["wall_ref_ticket"] is None
    assert res["wall_ref_start"] is None and res["added_s"] is None
    assert res["ref_ticket"] == "ref"  # the test-count reference is not profile bound
    _no_raw_value(_texts(e), value)
    _no_test_line(e)


def _debt_line(i, dur=200, **kw):
    start = T0 + timedelta(minutes=i)
    line = {
        "v": 1,
        "type": "gate",
        "ticket": f"t{i}",
        "repo": DB,
        "stage": "merge",
        "scope": "full",
        "outcome": "passed",
        "start": journal.iso(start),
        "duration_s": dur,
        "gate_workers": None,
        "nice": 0,
    }
    return line | kw


def _write_journal(lines):
    for line in lines:
        journal.append(line)


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_debt_forged_newest_gate_gives_empty_window(debt_env, field, value):  # noqa: F811
    _write_journal([*[_debt_line(i) for i in range(3)], _debt_line(3, **{field: value})])
    loop._gate_debt({})
    assert not calls(debt_env, "create") and not debt_tickets(debt_env)
    assert not any("filed" in x for x in debt_env.logs)


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_debt_forged_line_is_not_counted(debt_env, field, value):  # noqa: F811
    # two like gates and a forged one between them: the window of 3 stays short
    _write_journal([_debt_line(0), _debt_line(1, **{field: value}), _debt_line(2)])
    loop._gate_debt({})
    assert not calls(debt_env, "create")
    # a third like gate fills the window; the ticket names the profile, never the forged value
    _write_journal([_debt_line(3, **{field: value}), _debt_line(4)])
    loop._gate_debt({})
    (ticket,) = debt_tickets(debt_env)
    assert "with workers auto, nice 0 is" in ticket["description"]
    assert "\u001b" not in ticket["description"]
    assert "unknown" not in ticket["description"]
    assert any("workers auto, nice 0)" in x for x in debt_env.logs)
    for argv in calls(debt_env, "create"):
        assert not any(a.strip().upper().startswith("TEST:") for a in argv)


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_metrics_forged_line_is_an_unknown_row(workspace, tmp_path, field, value):
    ws = workspace()
    _write(
        ws,
        [
            _gate(G1, 100, "merge", scope="full"),
            _gate(G2, 200, "merge", scope="full", **{field: value}),
        ],
    )
    out_dir = tmp_path / "csv"
    rc, out = _metrics(ws, "--csv", str(out_dir))
    assert rc == 0 and "\u001b" not in out
    lines = out.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("scope"))
    assert lines[i + 1].split()[:5] == ["full", "workers", "auto,", "nice", "0"]
    assert lines[i + 2].split()[:2] == ["full", "unknown"]
    raw = (out_dir / "metrics-scope.csv").read_text(encoding="utf-8")
    assert "\u001b" not in raw
    with open(out_dir / "metrics-scope.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [(r["gate_workers"], r["nice"], r["median_s"]) for r in rows] == [
        ("", "0", "100"),
        ("", "", "200"),
    ]


def _run_line(**kw):
    line = {"type": "gate", "repo": "app", "stage": "merge", "duration_s": 10}
    return line | {"peak_rss_mb": 1000, "cpu_s": 10} | kw


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_admission_ignores_forged_lines(field, value):
    lines = [
        _run_line(gate_workers=4, nice=10, peak_rss_mb=800, cpu_s=10),
        _run_line(**{field: value}, peak_rss_mb=9000, cpu_s=90),
        _run_line(gate_workers=2, nice=10, peak_rss_mb=5000, cpu_s=50),
    ]
    assert pool.estimate(lines, "merge", "app", "", profile=(4, 10)) == (1000.0, 1.25)


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_admission_falls_back_when_only_forged_lines_claim_the_profile(field, value):
    lines = [_run_line(**{field: value}, peak_rss_mb=800, cpu_s=10)]
    assert pool.estimate(lines, "merge", "app", "", profile=(4, 10)) == (1000.0, 1.25)
    assert pool.estimate(lines, "merge", "app", "", profile=(None, 0)) == (1000.0, 1.25)


def test_req283_gate_never_reads_its_profile_from_the_journal(repo, cfg, monkeypatch):  # noqa: F811
    forged = [
        _run_line(gate_workers=99, nice=19),
        _run_line(gate_workers=True, nice="4"),
        _run_line(gate_workers=10**30, nice=ESC),
    ]
    cmd = 'echo "w=${ORCH_GATE_WORKERS:-auto}"'
    act = schedule.Active(gate_workers=4)
    seen = _sh_spy(monkeypatch)
    base = _gate_text(repo, cmd, act, monkeypatch)
    monkeypatch.setattr(journal, "read", lambda *a, **k: forged)
    C.general["journal"] = True
    out = _gate_text(repo, cmd, act, monkeypatch)
    assert "w=4" in base and "w=4" in out
    assert len(seen) == 2
    (argv1, kw1), (argv2, kw2) = seen
    assert argv1 == argv2
    assert kw1["extra_env"]["ORCH_GATE_WORKERS"] == kw2["extra_env"]["ORCH_GATE_WORKERS"] == "4"
    assert kw1["nice"] == kw2["nice"]
    assert not any("99" in a for a in argv2)
