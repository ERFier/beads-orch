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
    assert res["profile"] == {"host": None, "gate_workers": None, "nice": 0}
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
    assert lines[i + 1].split()[:6] == ["full", "-", "workers", "auto,", "nice", "0"]
    assert lines[i + 2].split()[:3] == ["full", "-", "unknown"]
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


HOSTILE = [
    {"host": 42},
    {"host": "a b"},
    {"host": ESC},
    {"cpus": True},
    {"cpus": "6"},
    {"gate_workers": 6, "cpus": True},
    {"gate_workers": 6, "cpus": "6"},
]


@pytest.mark.req("REQ-335")
@pytest.mark.parametrize("forged", HOSTILE, ids=[repr(f) for f in HOSTILE])
def test_req335_debt_forged_host_or_cpus_matches_no_profile(debt_env, forged):  # noqa: F811
    _write_journal([*[_debt_line(i) for i in range(3)], _debt_line(3, **forged)])
    loop._gate_debt({})
    assert not calls(debt_env, "create") and not debt_tickets(debt_env)
    _write_journal([_debt_line(4, host="b", cpus=6)])
    loop._gate_debt({})
    assert not calls(debt_env, "create")
    assert "\u001b" not in "".join(debt_env.logs)


FORGED_HOSTS = ["h" * 65, "../x", "unknown host", "un known", ["b"], {"b": 1}]
FORGED_CPUS = [0, 4097, -1, "6", True, 6.0]
FORGED_LINES = [{"host": h, "cpus": 6} for h in FORGED_HOSTS] + [
    {"host": "b", "cpus": c} for c in FORGED_CPUS
]
FORGED_IDS = [repr(f) for f in FORGED_LINES]


def _full(i, **kw):
    return _debt_line(i, **kw) | {"ticket": f"t{i}", "tests": None}


@pytest.mark.parametrize("forged", FORGED_LINES, ids=FORGED_IDS)
def test_req335_hj2_forged_host_or_cpus_has_no_profile(forged):
    assert journal.gate_profile({"nice": 0, **forged}) is None
    assert journal.profile_text(journal.gate_profile(forged)) == "unknown"


@pytest.mark.parametrize("forged", FORGED_LINES, ids=FORGED_IDS)
def test_req335_hj2_forged_line_joins_no_comparison(forged):
    like = [_full(i, host="b", cpus=6) for i in range(3)]
    bad = _full(5, **forged)
    # debt window: a forged line is dropped from the like set and never makes the window
    assert journal.debt_window([*like, bad], DB, None, 10) == []
    window = journal.debt_window([like[0], bad, *like[1:]], DB, None, 10)
    assert [x["ticket"] for x in window] == ["t0", "t1", "t2"]
    window = journal.debt_window([bad, *like], DB, None, 10)
    assert [x["ticket"] for x in window] == ["t0", "t1", "t2"]
    # test budget: neither as the change's gate (no profile) nor as an earlier "like" gate
    gate = _full(9, host="b", cpus=6)
    res = journal.test_budget([bad, like[0], gate], DB, ["t9"], "tests/e2e")
    assert res["like_gates"] == 1 and res["wall_ref_ticket"] == "t0"
    res = journal.test_budget([like[0], bad | {"ticket": "c"}], DB, ["c"], "tests/e2e")
    assert res["profile"] is None and res["like_gates"] == 0 and res["added_s"] is None
    # admission estimate: only the true like gate gives samples
    measured = {"stage": "merge", "peak_rss_mb": 9000, "cpu_s": 90, "duration_s": 3}
    good = {"type": "gate", "repo": DB, "host": "b", "cpus": 6, "nice": 0} | measured
    forged_line = {"type": "gate", "repo": DB, "nice": 0, **forged} | measured
    good = good | {"peak_rss_mb": 1000, "cpu_s": 3, "duration_s": 3}
    assert pool.estimate([forged_line, good], "merge", DB, "", ("b", 6, 0)) == (1250.0, 1.25)


@pytest.mark.req("REQ-335")
def test_req335_hj2_metrics_shows_forged_hosts_as_unknown(workspace, tmp_path):
    ws = workspace()
    forged = [{"host": "b", "cpus": c} for c in FORGED_CPUS] + [
        {"host": h} for h in FORGED_HOSTS if isinstance(h, str)
    ]
    entries = [_gate(G1, 100, "merge", scope="full", host="b", cpus=6)]
    entries += [_gate(G2, 200, "merge", scope="full", **f) for f in forged]
    _write(ws, entries)
    rc, out = _metrics(ws, "--csv", str(tmp_path / "csv"))
    assert rc == 0, out
    lines = out.splitlines()
    scope = lines[next(i for i, ln in enumerate(lines) if ln.startswith("scope")) :]
    rows = [ln.split() for ln in scope if ln.startswith("full")]
    assert rows[-1][1:3] == ["-", "unknown"]
    assert sum("unknown" in r for r in rows) == 1
    for bad in ("../x", "un known", "unknown host", "h" * 65):
        assert bad not in out
        assert bad not in (tmp_path / "csv" / "metrics-scope.csv").read_text(encoding="utf-8")


@pytest.mark.req("REQ-337")
@pytest.mark.parametrize("name", [None, "alpha", "beta"])
def test_req337_hj5_renaming_the_host_changes_no_merge_outcome(bdlog, tmp_path, monkeypatch, name):  # noqa: F811
    path = tmp_path / "machine.toml"
    if name is not None:
        path.write_text(f'[host]\nname = "{name}"\n', encoding="utf-8")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    schedule.reset()
    try:
        if name is not None:
            assert schedule.host_info().host == name  # the rename took effect for new lines
        e = bdlog
        assert merge(e) == (True, "", "")
        res = e.rec["test_budget"]
        # the journal lines read back carry no host: the decision is the same for every name
        assert res["profile"] == {"host": None, "gate_workers": None, "nice": 0}
        assert (res["like_gates"], res["gate_s"], res["wall_ref_ticket"]) == (1, 160.0, "ref")
        assert e.closed and e.rec["done"] is True
        assert not any("alpha" in t or "beta" in t for t in written(e))
    finally:
        schedule.reset()
