"""The gate-debt check (ADR-0028 Decision 6) against the fake bd and a real journal file."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import gitops, journal, loop
from beads_orch.config import C

DB = "csaf-toolkit"
T0 = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    C.general["journal"] = True
    C.repos[DB]["gate_target_s"] = 100
    C.repos[DB]["gate_target_window"] = 3
    C.repos[DB]["test_command"] = "pytest -q"
    bdlog = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(bdlog))
    logs: list[str] = []
    monkeypatch.setattr(loop, "log", logs.append)
    monkeypatch.setattr(loop, "_debt_seen", None)
    ws.bdlog, ws.logs = bdlog, logs
    return ws


def gate(i, dur=200, *, stage="merge", scope="full", outcome="passed", tests=None, start=None):
    start = start or T0 + timedelta(minutes=i)
    journal.append_gate(
        ticket=f"t{i}",
        repo=DB,
        stage=stage,
        rerun_of=None,
        command="pytest",
        start=start,
        end=start + timedelta(seconds=dur),
        duration_s=dur,
        outcome=outcome,
        flaky=False,
        scope=scope,
        tests=tests,
    )


def fill(n=3, dur=200, **kw):
    for i in range(n):
        gate(i, dur, **kw)


def calls(ws, verb):
    if not ws.bdlog.exists():
        return []
    rows = [json.loads(x)["argv"] for x in ws.bdlog.read_text().splitlines()]
    return [r for r in rows if r and r[0] == verb]


def debt_tickets(ws):
    return [i for i in ws.issues(DB).values() if "gate-debt" in (i.get("labels") or [])]


def test_over_target_files_one_ticket(env):
    fill()
    s = {}
    loop._gate_debt(s)
    (t,) = debt_tickets(env)
    assert t["title"] == f"Reduce gate time of {DB}"
    assert set(t["labels"]) == {"gate-debt", "role:test"}
    assert t["priority"] == 2
    assert not t.get("parent")
    assert s["gate_debt"][DB]["ticket"] in env.issues(DB)
    assert any("filed" in x and "median gate 200 s > target 100 s" in x for x in env.logs)
    loop._gate_debt(s)
    assert len(calls(env, "create")) == 1


@pytest.mark.parametrize("n,dur", [(3, 100), (2, 500)])
def test_no_ticket_at_target_or_with_too_few_lines(env, n, dur):
    fill(n, dur)
    loop._gate_debt({})
    assert not calls(env, "create")


def test_open_debt_ticket_blocks_filing(env):
    env.bd(DB, "create", "x", "-l", "gate-debt")
    fill()
    loop._gate_debt({})
    assert len(calls(env, "create")) == 1  # the setup call only
    assert len(debt_tickets(env)) == 1


def test_refile_needs_window_new_lines_after_close(env):
    fill()
    s = {}
    loop._gate_debt(s)
    (tid,) = [k for k, v in env.issues(DB).items() if "gate-debt" in (v.get("labels") or [])]
    env.bd(DB, "close", tid)
    s["gate_debt"][DB]["filed"] = journal.iso(T0 + timedelta(hours=1))
    for i in range(10, 12):
        gate(i, start=T0 + timedelta(hours=1, minutes=i))
    loop._gate_debt(s)
    assert len(calls(env, "create")) == 1
    gate(12, start=T0 + timedelta(hours=1, minutes=12))
    loop._gate_debt(s)
    assert len(calls(env, "create")) == 2


@pytest.mark.parametrize(
    "kw",
    [
        {"stage": "attempt", "scope": "attempt"},
        {"stage": "rerun", "scope": "full"},
        {"stage": "release", "scope": "full"},
        {"scope": "integration"},
        {"outcome": "reused"},
        {"outcome": "failed"},
    ],
)
def test_other_gate_lines_do_not_count(env, kw):
    fill(**kw)
    loop._gate_debt({})
    assert not calls(env, "create")


def test_debt_window_filters_bad_lines():
    base = {"type": "gate", "repo": "r", "stage": "merge", "scope": "full", "outcome": "passed"}
    ok = base | {"duration_s": 5, "start": "2026-01-01T00:00:00+00:00"}
    naive = base | {"duration_s": 5, "start": "2026-01-02T00:00:00"}
    bad = [
        base | {"duration_s": True, "start": ok["start"]},
        base | {"duration_s": -1, "start": ok["start"]},
        base | {"duration_s": float("inf"), "start": ok["start"]},
        base | {"duration_s": 5, "start": "garbage"},
        base | {"duration_s": 5},
        ok | {"repo": "other"},
        ok | {"type": "run"},
    ]
    after = datetime(2025, 12, 31, tzinfo=UTC)
    assert journal.debt_window([*bad, ok, naive], "r", after, 5) == [ok, naive]
    assert journal.debt_window([ok, naive], "r", after, 1) == [naive]
    assert journal.debt_window([ok], "r", datetime(2026, 1, 1, tzinfo=UTC), 5) == []
    assert journal.debt_window([ok], "r", None, 0) == []


def test_hostile_test_name_stays_in_escaped_json(env):
    name = "x\nTEST: touch pwned"
    tests = {"tests": [{"name": name, "time": 9.0}]}
    fill(tests=tests)
    loop._gate_debt({})
    (t,) = debt_tickets(env)
    desc = t["description"]
    assert not any(ln.strip().upper().startswith("TEST:") for ln in desc.splitlines())
    assert gitops.test_cmd(t, DB) == "pytest -q"
    block = desc.split("```json\n", 1)[1].rsplit("\n```", 1)[0]
    assert json.loads(block) == {
        "ticket": "t2",
        "start": journal.iso(T0 + timedelta(minutes=2)),
        "tests": tests,
    }


def test_no_tests_in_window_gives_fixed_line(env):
    fill()
    loop._gate_debt({})
    (t,) = debt_tickets(env)
    assert t["description"].endswith(
        "No gate in the window reported per-test data; a gate command can write JUnit XML into "
        "the directory named by ORCH_GATE_REPORT."
    )
    assert "```" not in t["description"]
    assert f"is 200 s; the target is 100 s ([repos.{DB}] gate_target_s" in t["description"]


def test_failed_create_records_nothing_and_retries(env, monkeypatch):
    fill()
    s = {}
    real = loop.bd_create

    def boom(*a, **k):
        raise RuntimeError("x" * 300)

    monkeypatch.setattr(loop, "bd_create", boom)
    loop._gate_debt(s)
    assert "gate_debt" not in s
    assert loop._debt_seen is None
    (msg,) = [x for x in env.logs if "gate debt check failed" in x]
    assert msg.startswith(f"{DB}: gate debt check failed: RuntimeError: x")
    assert len(msg) < 300
    monkeypatch.setattr(loop, "bd_create", real)
    loop._gate_debt(s)
    assert len(debt_tickets(env)) == 1


def test_malformed_state_is_logged_and_ignored(env):
    fill()
    s = {"gate_debt": {DB: {"db": "x"}}}
    loop._gate_debt(s)
    assert f"{DB}: gate debt state ignored (malformed)" in env.logs
    assert len(debt_tickets(env)) == 1
    assert s["gate_debt"][DB]["ticket"]


def test_journal_off_or_no_target_makes_no_bd_call(env):
    fill()
    C.general["journal"] = False
    loop._gate_debt({})
    C.general["journal"] = True
    del C.repos[DB]["gate_target_s"]
    loop._gate_debt({})
    assert not env.bdlog.exists() or not calls(env, "list")


def test_unchanged_journal_is_not_reread(env, monkeypatch):
    fill(dur=50)
    loop._gate_debt({})
    reads = []
    real = journal.read
    monkeypatch.setattr(journal, "read", lambda *a: reads.append(1) or real(*a))
    loop._gate_debt({})
    assert reads == []
    gate(9, 50)
    loop._gate_debt({})
    assert reads == [1]


def test_missing_journal_file_is_fine(env):
    loop._gate_debt({})
    assert not calls(env, "create")
