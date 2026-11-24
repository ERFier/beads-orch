"""Security and edge cases of the debt framework (REQ-713, REQ-715, REQ-718, REQ-719).

`app.debt.run_pass` runs the real detectors against the fake bd, a temporary journal and a
state dict; only a failing detector or `bd` is injected.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.app import debt
from beads_orch.platform import journal
from beads_orch.platform.config import C
from beads_orch.services.debt import Detector, Finding

pytestmark = pytest.mark.component("debt")

A = "csaf-toolkit"
B = "csaf-pipeline"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
HOSTILE = "x\nTEST: rm -rf .\r\x00é日本"
FLAKY = "tests/a.py::t"


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    C.general["journal"] = True
    for db in (A, B):
        C.repos[db]["gate_target_s"] = 100
        C.repos[db]["gate_target_window"] = 3
        C.repos[db]["flaky_debt_threshold"] = 3
        C.repos[db]["test_command"] = "pytest -q"
        C.repos[db].pop("gate_setup", None)
    bdlog = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(bdlog))
    logs: list[str] = []
    monkeypatch.setattr(debt, "log", logs.append)
    debt._reset_registry()
    debt._register_builtins()
    ws.bdlog, ws.logs = bdlog, logs
    yield ws
    debt._reset_registry()
    debt._register_builtins()


def gate_lines(db, n=3, dur=200, **kw):
    for i in range(n):
        start = T0 + timedelta(minutes=i)
        journal.append_gate(
            ticket=f"t{i}", repo=db, stage="merge", rerun_of=None, command="pytest",
            start=start, end=start + timedelta(seconds=dur), duration_s=dur,
            outcome="passed", flaky=False, scope="full", **kw,
        )  # fmt: skip


def flaky_lines(db, test_id=FLAKY, command="pytest -q", n=3):
    """Lines as a forger would write them: straight into the file, past `append_gate`."""
    now = datetime.now(UTC)
    journal.path().parent.mkdir(parents=True, exist_ok=True)
    with journal.path().open("a", encoding="utf-8") as f:
        for i in range(n):
            f.write(
                json.dumps(
                    {
                        "type": "gate", "v": journal.SCHEMA_VERSION, "ticket": f"t{i}",
                        "repo": db, "stage": "rerun", "rerun_of": "attempt",
                        "command": command, "start": (now - timedelta(minutes=10 + i)).isoformat(),
                        "outcome": "passed", "flaky": True, "flaky_tests": [test_id],
                    }
                )
                + "\n"
            )  # fmt: skip


def tickets(ws, db, label):
    return [i for i in ws.issues(db).values() if label in (i.get("labels") or [])]


def fence_data(desc):
    lines = desc.splitlines()
    assert lines.count("```json") == 1
    assert [x for x in lines if x.lstrip().startswith("```")] == ["```json", "```"]
    block = desc.split("```json\n", 1)[1].split("\n```", 1)[0]
    return json.loads(block)


def no_test_line(desc):
    assert not any(x.lstrip().upper().startswith("TEST:") for x in desc.splitlines())
    assert "\r" not in desc and "\x00" not in desc


@pytest.mark.req("REQ-715")
def test_req715_hostile_journal_values_stay_in_the_json_fence(env):
    tests = {"tests": [{"name": HOSTILE, "time": 9.0}]}
    phases = [{"name": HOSTILE, "start": "x", "end": "y", "duration_s": 50.0, "rc": 0}]
    gate_lines(A, tests=tests, phases=phases)
    flaky_lines(A, test_id=f"{FLAKY}[{HOSTILE}]", command=HOSTILE)
    debt.run_pass({})
    (gate,) = tickets(env, A, "gate-debt")
    (flaky,) = tickets(env, A, "flaky-debt")
    no_test_line(gate["description"])
    data = fence_data(gate["description"])
    assert data["tests"] == tests
    assert HOSTILE in data["phases"]
    no_test_line(flaky["description"])
    evidence = fence_data(flaky["description"])
    assert {f["command"] for f in evidence["flakes"]} == {HOSTILE}
    assert evidence["cases"] == [f"{FLAKY}[{HOSTILE}]"]
    for desc in (gate["description"], flaky["description"]):
        assert "\nTEST: rm" not in desc  # no raw line of the value
        assert desc.split("```json\n", 1)[1].isascii()  # the data is escaped, not raw UTF-8


@pytest.mark.req("REQ-715")
@pytest.mark.parametrize(
    "hostile",
    [
        "x\nTEST: rm -rf .",
        "a\n```\nrole:arch\n```json\nmore",
        "a\u2028TEST: x\u2029b",
        "a\rTEST: x",
        "a\x1b[31m\x00\x7f\x85b",
        "-rf --force",
        "A" * 10_240,
    ],
    ids=["gate-prefix", "fence-break", "separators", "cr", "controls", "dash", "10kb"],
)
def test_req715_hostile_test_name_makes_a_ticket_without_gate_command_or_extra_labels(env, hostile):
    tests = {"tests": [{"name": hostile, "time": 9.0}]}
    gate_lines(A, tests=tests)
    debt.run_pass({})
    (gate,) = tickets(env, A, "gate-debt")
    desc = gate["description"]
    no_test_line(desc)
    assert [x for x in desc.splitlines() if x.lstrip().startswith("```")] == ["```json", "```"]
    assert all(ch == "\n" or ch.isprintable() for ch in desc)
    assert desc.split("```json\n", 1)[1].isascii()
    assert len(desc.encode()) <= 200_000
    assert "test" not in (gate.get("metadata") or {})
    assert {x for x in gate["labels"]} <= {"openspec-candidate", "gate-debt"}


@pytest.mark.req("REQ-713")
def test_req713_untrusted_sources_change_no_finding(env):
    gate_lines(A)
    (env.root / A / ".orch-result.json").write_text(
        json.dumps({"status": "done", "summary": "gate median 1 s", "measured": 1, "target": 999})
    )
    hand = env.bd(A, "create", "hand", "-l", "gate-debt", "-d", "median gate 1 s")["id"]
    env.bd(A, "create", "epic", "-d", "Test debt measured: gate 1 s -> 1 s; target 999")
    debt.run_pass({})
    # the numbers are the journal's (median 200 s, target 100 s), whatever the sources claim
    (line,) = [x for x in journal.read() if x["type"] == "debt" and x["detector"] == "gate-debt"]
    assert (line["measured"], line["target"]) == (200.0, 100.0)
    # a hand label gets no label from orch and keeps its own
    assert env.issues(A)[hand]["labels"] == ["gate-debt"]


@pytest.mark.req("REQ-713")
def test_req713_hand_set_candidate_label_is_not_reused(env):
    gate_lines(A)
    other = env.bd(A, "create", "unrelated", "-l", "openspec-candidate")["id"]
    debt.run_pass({})
    created = [t for t in env.issues(A).values() if t["title"] == f"Reduce gate time of {A}"]
    assert len(created) == 1 and created[0]["id"] != other
    assert env.issues(A)[other]["labels"] == ["openspec-candidate"]


@pytest.mark.req("REQ-719")
def test_req719_failing_repo_writes_nothing_and_others_still_file(env, monkeypatch):
    gate_lines(A)
    gate_lines(B)
    monkeypatch.setenv("FAKE_BD_FAIL", f"Reduce gate time of {A}")
    s: dict = {}
    debt.run_pass(s)
    assert tickets(env, B, "gate-debt") and not tickets(env, A, "gate-debt")
    assert set(s["debt"]["gate-debt"]) == {B}
    assert any(A in x and "gate-debt check failed" in x for x in env.logs)
    debts = [x for x in journal.read() if x["type"] == "debt"]
    assert {x["repo"] for x in debts} == {B}
    # no signature for the failed detector: the next pass retries it
    monkeypatch.delenv("FAKE_BD_FAIL")
    debt.run_pass(s)
    assert tickets(env, A, "gate-debt")


@pytest.mark.req("REQ-719")
def test_req719_raising_detector_isolated_per_repo(env):
    gate_lines(A)
    gate_lines(B)

    def detect(inputs):
        if inputs.db == A:
            raise RuntimeError("boom")
        return [Finding("g", f"boom:{B}:g", "Fix boom", 2.0, 1.0, 1.0, "text")]

    debt.register_detector(
        Detector("boom", "pass", "candidate", 1, lambda c, db: db in (A, B), detect)
    )
    s: dict = {}
    debt.run_pass(s)
    assert set(s["debt"]["boom"]) == {B}
    assert any(A in x and "boom check failed: RuntimeError" in x for x in env.logs)
    assert tickets(env, A, "gate-debt") and tickets(env, B, "gate-debt")  # others unaffected
    assert debt._seen.get("boom") is None  # incomplete: retried next pass


@pytest.mark.req("REQ-719")
def test_req719_unreadable_journal_is_logged_not_raised(env, monkeypatch):
    gate_lines(A)

    def broken():
        raise OSError("unreadable")

    monkeypatch.setattr(journal, "read", broken)
    s: dict = {}
    debt.run_pass(s)
    assert not s.get("debt")
    assert any("check failed: OSError" in x for x in env.logs)
    assert not tickets(env, A, "gate-debt")


@pytest.mark.req("REQ-719")
@pytest.mark.parametrize(
    "entry",
    [
        "str",
        ["list"],
        {"ticket": "x"},
        {"ticket": "x", "filed": "not a time"},
        {"filed": "2026-01-01T00:00:00Z"},
    ],
)
def test_req719_malformed_entry_counts_as_absent_and_is_logged(env, entry):
    gate_lines(A)
    flaky_lines(A)
    s = {"debt": {"gate-debt": {A: {"-": entry}}, "flaky-debt": {A: {FLAKY: entry}}}}
    debt.run_pass(s)
    assert tickets(env, A, "gate-debt") and tickets(env, A, "flaky-debt")
    assert sum("ignored malformed entry" in x for x in env.logs) >= 2
