"""REQ-283 (RJ10): a forged gate_workers/nice value matches no profile in any journal reader.

Each reader gets journal lines the test writes with forged values; the result must be the
`unknown` profile (or no profile at all) and the forged value never reaches a note, ticket text,
CSV cell, comparison or argv.
"""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.app import debt, gitops
from beads_orch.app import gate as gates
from beads_orch.app.loop import merges
from beads_orch.platform import journal, schedule
from beads_orch.platform.config import C
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_gate_debt import DB, calls, debt_tickets
from tests.integration.test_gate_debt import env as debt_env  # noqa: F401  (fixture)
from tests.integration.test_logs_metrics import G1, G2, _gate, _metrics, _write
from tests.integration.test_req_approval_head import (
    DB as APPROVAL_DB,
)
from tests.integration.test_req_approval_head import (
    _commit_on_branch,
    _entry,
)
from tests.integration.test_req_approval_head import env as approval_env  # noqa: F401  (fixture)
from tests.integration.test_req_gate_output import (  # noqa: F401  (fixtures)
    _gate_text,
    _sh_spy,
    cfg,
    repo,  # noqa: F811
)
from tests.integration.test_req_merge_mechanics import g
from tests.integration.test_test_budget import (  # noqa: F401  (fixtures)
    bdlog,
    budget,
    env,
    line_logs,
    merge,
    written,
)

pytestmark = pytest.mark.component("gate")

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
        # the candidate's text opens with the debt frame; its diagnosis line ends like the note
        assert any(
            ln.endswith(("(unknown; 0 earlier like gates).", "(unknown; 0 earlier like gates)"))
            for ln in text.split("\n")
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
    debt.run_pass({})
    assert not calls(debt_env, "create") and not debt_tickets(debt_env)
    assert not any("filed" in x for x in debt_env.logs)


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_debt_forged_line_is_not_counted(debt_env, field, value):  # noqa: F811
    # two like gates and a forged one between them: the window of 3 stays short
    _write_journal([_debt_line(0), _debt_line(1, **{field: value}), _debt_line(2)])
    debt.run_pass({})
    assert not calls(debt_env, "create")
    # a third like gate fills the window; the ticket names the profile, never the forged value
    _write_journal([_debt_line(3, **{field: value}), _debt_line(4)])
    debt.run_pass({})
    (ticket,) = debt_tickets(debt_env)
    assert "(workers auto, nice 0)." in ticket["description"]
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
    debt.run_pass({})
    assert not calls(debt_env, "create") and not debt_tickets(debt_env)
    _write_journal([_debt_line(4, host="b", cpus=6)])
    debt.run_pass({})
    assert not calls(debt_env, "create")
    assert "\u001b" not in "".join(debt_env.logs)


FORGED_HOSTS = ["h" * 65, "../x", "unknown host", "un known", ["b"], {"b": 1}]
FORGED_CPUS = [0, 4097, -1, "6", True, 6.0]


@pytest.mark.req("REQ-335")
def test_req335_hj2_metrics_shows_forged_hosts_as_unknown(workspace, tmp_path):
    ws = workspace()
    forged = [{"host": "b", "cpus": c} for c in FORGED_CPUS] + [{"host": h} for h in FORGED_HOSTS]
    entries = [_gate(G1, 100, "merge", scope="full", host="b", cpus=6)]
    entries += [_gate(G2, 200, "merge", scope="full", **f) for f in forged]
    _write(ws, entries)
    csv_dir = tmp_path / "csv"
    rc, out = _metrics(ws, "--csv", str(csv_dir))
    assert rc == 0, out
    lines = out.splitlines()
    scope = lines[next(i for i, ln in enumerate(lines) if ln.startswith("scope")) :]
    rows = [ln.split() for ln in scope if ln.startswith("full")]
    # exactly the valid baseline profile and one unknown profile holding every forged gate
    assert len(rows) == 2 and rows[0][1:8] == ["b", "workers", "6,", "nice", "0,", "host", "b"]
    assert rows[0][8] == "1" and rows[1][1:3] == ["-", "unknown"] and rows[1][3] == str(len(forged))
    with open(csv_dir / "metrics-scope.csv", encoding="utf-8", newline="") as f:
        csv_rows = list(csv.DictReader(f))
    assert len(csv_rows) == 2
    unknown = [r for r in csv_rows if r["host"] in ("", "unknown")]
    assert len(unknown) == 1 and unknown[0]["gates"] == str(len(forged))
    for bad in ("../x", "un known", "unknown host", "h" * 65):
        assert bad not in out
        assert bad not in (csv_dir / "metrics-scope.csv").read_text(encoding="utf-8")


def _issue(cmd):
    return {"id": "t-1", "description": f"TEST: {cmd}"}


@pytest.mark.req("REQ-337")
def test_req337_hj5_renaming_the_host_changes_only_the_host_of_new_lines(
    repo,  # noqa: F811
    cfg,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    from beads_orch.app import approval
    from tests.unit.test_approval_decide import inp, pol

    machine = tmp_path / "machine.toml"
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setitem(C.general, "journal", True)
    cmds = ("true", "echo boom; exit 1")
    cases = {  # an approval-required and a held-back-for-nothing change
        "required": inp([("docs/adr/0001.md", 10)], labels=["security-sensitive"]),
        "automatic": inp([("README.md", 5)]),
    }

    def run(name):
        machine.write_text(f'[host]\nname = "{name}"\n', encoding="utf-8")
        schedule.reset()
        journal.path().unlink(missing_ok=True)
        runs = [gates.run_gate("db", _issue(cmd), str(repo), merge=True, st={}) for cmd in cmds]
        lines = [ln for ln in journal.read() if ln["type"] == "gate"]
        decisions = {k: approval.decide(v, pol()) for k, v in cases.items()}
        return runs, lines, decisions

    try:
        gates_a, lines_a, decisions_a = run("alpha")
        gates_b, lines_b, decisions_b = run("beta")
    finally:
        schedule.reset()
    # the same gate results and approval decisions under both names
    assert [g[0] for g in gates_a] == [True, False]
    assert gates_a == gates_b
    assert decisions_a == decisions_b
    assert decisions_a["required"].human is True and decisions_a["automatic"].human is False
    # the rename shows in the new lines' host and nowhere else
    assert (
        [ln["outcome"] for ln in lines_a]
        == ["passed", "failed"]
        == [ln["outcome"] for ln in lines_b]
    )
    assert {ln["host"] for ln in lines_a} == {"alpha"} and {ln["host"] for ln in lines_b} == {
        "beta"
    }
    volatile = {"host", "start", "end", "duration_s", "peak_rss_mb", "cpu_s"}
    strip = lambda lines: [{k: v for k, v in ln.items() if k not in volatile} for ln in lines]  # noqa: E731
    assert strip(lines_a) == strip(lines_b)


@pytest.mark.req("REQ-337")
def test_req337_hj5_merge_or_hold_is_the_same_under_both_host_names(approval_env, monkeypatch):  # noqa: F811
    """The production merge-or-hold path decides alike whatever `[host] name` says."""
    ae = approval_env
    machine = ae.tmp / "machine.toml"
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    files = {"auto": "README", "human": "docs/adr/0099-x.md"}  # automatic merge, ADR hold

    def run(name):
        machine.write_text(f'[host]\nname = "{name}"\n', encoding="utf-8")
        schedule.reset()
        before = len(ae.merges)
        seen = {}
        for kind, path in files.items():
            tid = ae.ws.bd(
                APPROVAL_DB, "create", f"{kind} {name}", "-t", "task", "-l", "role:impl-simple"
            )["id"]
            branch = f"feature/{kind}-{name}"
            g(ae.repo, "branch", branch, "develop")
            _commit_on_branch(ae.repo, branch, ae.tmp / f"seed-{kind}-{name}", path, f"{name}\n")
            ticket_repo(ae.s).put(ticket_repo(ae.s).ticket(APPROVAL_DB, tid).evolve(branch=branch))
            gitops.merge_or_hold(APPROVAL_DB, gitops.issue(APPROVAL_DB, tid), ae.s)
            merges._merge_pending_ready(ae.s)  # merges happen only in the merge queue
            entry = _entry(ae, tid)
            seen[kind] = (
                "ready-to-merge" in gitops.issue(APPROVAL_DB, tid)["labels"],
                entry["human"],
                entry["score"],
                sorted(entry["rules"]),
                [m[0] for m in ae.merges[before:]].count(branch),
            )
        return seen

    try:
        alpha, beta = run("alpha"), run("beta")
    finally:
        schedule.reset()
    assert alpha == beta
    assert alpha["auto"][:2] == (False, False) and alpha["auto"][4] == 1  # merged
    assert alpha["human"][:2] == (True, True) and alpha["human"][4] == 0  # held for approval
