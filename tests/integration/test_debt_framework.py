"""The debt registry, pass trigger, filing and state (ADR-0166) against the fake bd."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.app import debt
from beads_orch.platform import journal
from beads_orch.platform.config import C
from beads_orch.services.debt import Detector, Finding

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    C.general["journal"] = True
    bdlog = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(bdlog))
    logs: list[str] = []
    monkeypatch.setattr(debt, "log", logs.append)
    debt._reset_registry()
    ws.bdlog = bdlog
    ws.logs = logs
    yield ws
    debt._reset_registry()
    debt._register_builtins()


def finding(n, **kw):
    return Finding(
        group=f"g{n}", key=f"dbg:{DB}:g{n}", title=f"Fix g{n}", measured=2.0 * n,
        target=1.0, rank=float(n), text=f"text {n}", role=kw.pop("role", None), **kw,
    )  # fmt: skip


def register(env, findings, *, output="candidate", cap=3, notify=None):
    calls: list[object] = []

    def detect(inputs):
        calls.append(inputs)
        return list(findings)

    d = Detector("dbg", "pass", output, cap, lambda cfg, db: db == DB, detect, notify)
    debt.register_detector(d)
    return d, calls


def touch_journal():
    now = datetime.now(UTC)
    journal.append_debt(
        repo=DB, detector="x", group="-", ticket="t", outcome="filed",
        measured=None, target=None, start=now,
    )  # fmt: skip


def tickets(ws):
    return [i for i in ws.issues(DB).values() if "dbg" in (i.get("labels") or [])]


def test_register_rejects_a_duplicate(env):
    register(env, [])
    with pytest.raises(ValueError):
        register(env, [])
    assert [d.name for d in debt.detectors("pass")] == ["dbg"]
    assert debt.detectors("change-merge") == []


def test_req714_nothing_changed(env):
    _, calls = register(env, [finding(1)])
    touch_journal()
    debt.run_pass({})
    debt.run_pass({})
    assert len(calls) == 1


def test_req714_held_back_by_cap(env):
    _, calls = register(env, [finding(1), finding(2)], cap=1)
    touch_journal()
    s: dict = {}
    debt.run_pass(s)
    debt.run_pass(s)
    assert len(calls) == 2


def test_req714_two_detectors_do_not_start_each_other(env):
    calls: list[str] = []
    for name in ("a", "b"):

        def detect(inputs, name=name):
            calls.append(name)
            return [finding(1 if name == "a" else 2)]

        debt.register_detector(
            Detector(name, "pass", "candidate", 1, lambda cfg, db: db == DB, detect, None)
        )
    touch_journal()
    s: dict = {}
    for _ in range(4):
        debt.run_pass(s)
    assert sorted(calls) == ["a", "b"]


def test_req717_cap_reached(env):
    register(env, [finding(n) for n in range(1, 6)], cap=3)
    touch_journal()
    s: dict = {}
    debt.run_pass(s)
    assert len(tickets(env)) == 3
    debt.run_pass(s)
    assert len(tickets(env)) == 5
    assert {i["title"] for i in tickets(env)} == {f"Fix g{n}" for n in range(1, 6)}


@pytest.mark.req("REQ-715")
def test_req715_candidate_labels(env):
    register(env, [finding(1)], output="candidate")
    touch_journal()
    debt.run_pass({})
    (t,) = tickets(env)
    assert set(t["labels"]) == {"openspec-candidate", "dbg"}
    assert t["issue_type"] == "task" and t["priority"] == 1


@pytest.mark.req("REQ-716")
def test_req716_ticket_labels(env):
    register(env, [finding(1, role="impl-complex", priority=3)], output="ticket")
    touch_journal()
    debt.run_pass({})
    (t,) = tickets(env)
    assert set(t["labels"]) == {"dbg", "role:impl-complex"}
    assert t["priority"] == 3


def test_req720_journal_line_and_state(env):
    register(env, [finding(1)])
    touch_journal()
    s: dict = {}
    debt.run_pass(s)
    (t,) = tickets(env)
    (line,) = [x for x in journal.read() if x["type"] == "debt" and x["detector"] == "dbg"]
    assert line["stage"] == "debt" and line["outcome"] == "filed"
    assert (line["repo"], line["group"], line["ticket"]) == (DB, "g1", t["id"])
    assert (line["measured"], line["target"]) == (2.0, 1.0)
    assert debt.read_entry(s, "dbg", DB, "g1")["ticket"] == t["id"]
    long = journal.append_debt(
        repo=DB, detector="dbg", group="x" * 300, ticket="t", outcome="reused",
        measured=None, target=None, start=datetime.now(UTC),
    )  # fmt: skip
    assert long and len(journal.read()[-1]["group"]) == 200


def test_req720_journal_off(env):
    _, calls = register(env, [finding(1)])
    touch_journal()
    C.general["journal"] = False
    debt.run_pass({})
    assert calls == [] and tickets(env) == []


def test_notify_only_on_created(env, monkeypatch):
    events: list[str] = []
    monkeypatch.setattr(debt, "notify_event", lambda name, *a, **k: events.append(name))
    register(env, [finding(1)], notify="flaky-debt")
    touch_journal()
    s: dict = {}
    debt.run_pass(s)
    debt._seen.clear()
    debt.run_pass(s)
    assert events == ["flaky-debt"]


def test_req719_bd_fails(env, monkeypatch):
    _, calls = register(env, [finding(1)])
    touch_journal()
    s: dict = {}
    monkeypatch.setenv("FAKE_BD_FAIL", "create")
    debt.run_pass(s)
    assert any(x.startswith(f"{DB}: dbg check failed: ") for x in env.logs)
    assert "debt" not in s or not s["debt"].get("dbg", {}).get(DB)
    monkeypatch.delenv("FAKE_BD_FAIL")
    debt.run_pass(s)
    assert len(calls) == 2 and len(tickets(env)) == 1


def test_req719_malformed_entry_counts_as_absent(env):
    s = {"debt": {"dbg": {DB: {"g1": {"ticket": 5, "filed": "nope"}}}}}
    assert debt.read_entry(s, "dbg", DB, "g1") is None
    assert debt._entries(s, "dbg", DB) == {}
    assert any(x.startswith("debt: ignored malformed entry of dbg") for x in env.logs)


def old_state():
    t = datetime.now(UTC) - timedelta(days=1)
    return {
        "gate_debt": {"app": {"ticket": "g-1", "filed": journal.iso(t)}},
        "flaky_debt": {"app": {"a::t": {"ticket": "f-1", "filed": "2026-11-01T10:00:00Z"},
                               "b::t": {"ticket": "f-2", "filed": "2026-11-02T10:00:00Z"}}},
    }  # fmt: skip


def test_req718_upgrade(env):
    s = old_state()
    before = json.dumps({k: s[k] for k in ("gate_debt", "flaky_debt")}, sort_keys=True)
    assert debt.migrate_state(s) == 3
    assert "debt_migrated" in s
    assert env.logs[-1] == "debt: migrated 3 entries"
    assert set(s["debt"]["flaky-debt"]["app"]) == {"a::t", "b::t"}
    assert s["debt"]["gate-debt"]["app"]["-"]["ticket"] == "g-1"
    assert json.dumps({k: s[k] for k in ("gate_debt", "flaky_debt")}, sort_keys=True) == before


def test_req718_no_refiling_after_upgrade(env):
    s = old_state()
    debt.migrate_state(s)
    entry = debt.read_entry(s, "gate-debt", "app", "-")
    assert entry == s["gate_debt"]["app"]
    assert debt.read_entry(s, "flaky-debt", "app", "a::t")["filed"] == "2026-11-01T10:00:00Z"


def test_req718_migrated_once(env):
    s = old_state()
    s["debt_migrated"] = "2026-11-09T00:00:00Z"
    assert debt.migrate_state(s) == 0
    assert "debt" not in s


def test_req718_malformed_old_entry_skipped(env):
    s = {"gate_debt": {"app": "x"}, "flaky_debt": {"app": {"a": {"ticket": "f"}}}}
    assert debt.migrate_state(s) == 0
    assert s["debt_migrated"] and len(env.logs) == 3


def _metrics_debt(ws, *args):
    import subprocess
    import sys

    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "metrics", "--debt", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r.returncode, r.stdout + r.stderr


def _journal_lines(ws, entries):
    d = ws.sys / ".orchestra"
    d.mkdir(exist_ok=True)
    text = "".join(json.dumps(e) + "\n" for e in entries)
    (d / "runs.jsonl").write_text(text, encoding="utf-8")


def _debt_line(outcome, ticket, measured, target, start):
    return {
        "v": 1, "type": "debt", "stage": "debt", "repo": "app", "detector": "gate-debt",
        "group": "-", "ticket": ticket, "outcome": outcome, "measured": measured,
        "target": target, "start": start,
    }  # fmt: skip


def test_req720_metrics_after_two_filings(env, tmp_path):
    _journal_lines(
        env,
        [
            _debt_line("filed", "app-1", 3.0, 1.0, "2026-11-09T10:00:00+00:00"),
            _debt_line("reused", "app-2", 2.0, 1.5, "2026-11-09T11:00:00+00:00"),
        ],
    )
    rc, out = _metrics_debt(env)
    assert rc == 0
    assert out.split("\n")[0].split() == [
        "repo", "detector", "filed", "reused", "measured", "target", "ticket"
    ]  # fmt: skip
    assert out.split("\n")[1].split() == ["app", "gate-debt", "1", "1", "2.0", "1.5", "app-2"]
    d = tmp_path / "csv"
    rc, out = _metrics_debt(env, "--csv", str(d))
    assert rc == 0 and sorted(p.name for p in d.iterdir()) == ["metrics-debt.csv"]
    import csv

    with open(d / "metrics-debt.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[1] == ["app", "gate-debt", "1", "1", "2.0", "1.5", "app-2"]


def test_req720_no_debt_lines_is_an_empty_table(env):
    _journal_lines(env, [{"v": 1, "type": "gate", "repo": "app", "ticket": "app-1"}])
    rc, out = _metrics_debt(env)
    assert rc == 0
    assert out.strip().split() == [
        "repo",
        "detector",
        "filed",
        "reused",
        "measured",
        "target",
        "ticket",
    ]
