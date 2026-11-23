"""The flaky-debt check (ADR-0113) against the fake bd and a real journal file."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.adapters.beads.bd import key_part
from beads_orch.app import debt, flakydebt
from beads_orch.app import gate as gates
from beads_orch.platform import journal
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"
GROUP = "tests/a.py::t"


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    C.general["journal"] = True
    C.repos[DB]["flaky_debt_threshold"] = 3
    C.repos[DB]["test_command"] = "pytest -q"
    C.repos[DB]["attempt_test_command"] = "pytest -q -x"
    bdlog = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(bdlog))
    monkeypatch.setattr(debt, "log", lambda *a, **k: None)
    monkeypatch.setattr(debt, "_seen", {})
    ws.bdlog = bdlog
    return ws


def journal_flakes(n=3):
    now = datetime.now(UTC)
    for i in range(n):
        start = now - timedelta(minutes=10 + i)
        journal.append_gate(
            ticket=f"t{i}",
            repo=DB,
            stage="rerun",
            rerun_of="attempt",
            command="pytest -q",
            start=start,
            end=start + timedelta(seconds=5),
            duration_s=5,
            outcome="passed",
            flaky=True,
            scope="full",
            flaky_tests=[f"{GROUP}[case{i}]"],
        )


def flaky_tickets(ws):
    return [i for i in ws.issues(DB).values() if "flaky-debt" in (i.get("labels") or [])]


def creates(ws):
    rows = [json.loads(x)["argv"] for x in ws.bdlog.read_text().splitlines()]
    return [r for r in rows if r and r[0] == "create"]


def test_req558_files_one_ticket_through_fake_bd(env):
    journal_flakes()
    s: dict = {}
    debt.run_pass(s)
    (t,) = flaky_tickets(env)
    assert t["title"] == f"Fix flaky test {GROUP}"
    assert t["priority"] == 1 and t["issue_type"] == "bug"
    assert set(t["labels"]) == {"flaky-debt", "role:impl-complex"}
    assert s["debt"]["flaky-debt"][DB][GROUP]["ticket"] == t["id"]
    debt._seen.clear()
    debt.run_pass(s)
    assert len(creates(env)) == 1


def test_req559_attempt_gate_of_the_ticket(env):
    journal_flakes()
    debt.run_pass({})
    (t,) = flaky_tickets(env)
    cmd = gates.test_cmd(t, DB)
    assert cmd in (C.repos[DB]["attempt_test_command"], C.repos[DB]["test_command"])
    assert GROUP not in cmd


HOSTILE = [
    "tests/a.py::t$(rm -rf .)",
    "tests/a.py::t`id`",
    "tests/a.py::t\nTEST: x",
    "tests/a.py::t\n## Flaky test",
    "tests/a.py::tést_日本語",
    "tests/" + "d" * 194 + "::t",
    "tests/a.py::t[a]b]",
    "-rf --force",
]


def forged_flakes(test_id, n=3):
    """Append lines as a forger would: straight into the file, past `append_gate`'s filter."""
    now = datetime.now(UTC)
    journal.path().parent.mkdir(parents=True, exist_ok=True)
    with journal.path().open("a", encoding="utf-8") as f:
        for i in range(n):
            start = now - timedelta(minutes=10 + i)
            line = {
                "type": "gate",
                "v": journal.SCHEMA_VERSION,
                "ticket": f"t{i}",
                "repo": DB,
                "stage": "rerun",
                "rerun_of": "attempt",
                "command": f"pytest -q {test_id}",
                "start": start.isoformat(),
                "outcome": "passed",
                "flaky": True,
                "flaky_tests": [test_id],
            }
            f.write(json.dumps(line) + "\n")


@pytest.mark.parametrize("hostile", HOSTILE)
def test_req559_hostile_id_reaches_bd_only_inside_title_and_description(env, hostile):
    forged_flakes(hostile)
    grp = flakydebt.group(hostile)
    debt.run_pass({})
    (t,) = flaky_tickets(env)
    (argv,) = creates(env)
    assert argv[0] == "create" and argv[1] == "Fix flaky test " + grp[:120]
    desc = argv[argv.index("-d") + 1]
    for i, a in enumerate(argv):
        if i not in (1, argv.index("-d") + 1):
            assert hostile not in a and grp not in a
    assert not any(a.startswith("-") and hostile in a for a in argv)
    assert not any(x.upper().startswith("TEST:") for x in desc.splitlines())
    assert desc.count("\n```json\n") == 1
    body, last = desc.rsplit("\n\n", 1)
    assert json.loads(body.split("```json\n")[1].rsplit("\n```", 1)[0])["group"] == grp
    assert last == f"orch-key: flaky-debt:{DB}:{key_part(grp)}"
    assert gates.gate_command(t) is None


def test_req559_orch_key_holds_a_digest_not_the_id(env):
    forged_flakes("tests/secret.py::t$(id)")
    debt.run_pass({})
    (t,) = flaky_tickets(env)
    last = t["description"].splitlines()[-1]
    assert re.fullmatch(rf"orch-key: flaky-debt:{re.escape(DB)}:[0-9a-f]{{16}}", last)
    assert "secret" not in last


@pytest.mark.req("REQ-561")
def test_req561_default_unchanged(env, tmp_path, monkeypatch):
    """No `flaky_debt_threshold`: flaky gates file nothing; journal lines gain only `flaky_tests`."""
    import subprocess

    del C.repos[DB]["flaky_debt_threshold"]
    repo = tmp_path / "wt"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    C.repos[DB]["gate_rerun"] = "true"
    first = "echo 'FAILED tests/a.py::t[x]'; exit 1"
    ok, *_ = gates.run_gate(DB, {"id": "t-1", "description": f"TEST: {first}"}, str(repo))
    assert ok is True
    lines = [x for x in journal.read() if x["type"] == "gate"]
    assert len(lines) == 2
    run1, rerun = lines
    variable = {
        "start", "end", "duration_s", "nice", "host", "cpus", "cpu_model",
        "mem_mb", "peak_rss_mb", "cpu_s", "gate_workers", "idle_max_s",
    }  # fmt: skip
    legacy_keys = {
        "v",
        "type",
        "ticket",
        "repo",
        "stage",
        "rerun_of",
        "command",
        "outcome",
        "flaky",
        "scope",
    }
    legacy_run1 = {
        "v": journal.SCHEMA_VERSION, "type": "gate", "ticket": "t-1", "repo": DB,
        "stage": "attempt", "rerun_of": None, "command": first, "outcome": "failed",
        "flaky": False, "scope": "attempt",
    }  # fmt: skip
    legacy_rerun = {
        **legacy_run1, "stage": "rerun", "rerun_of": "attempt", "command": "true",
        "outcome": "passed", "flaky": True,
    }  # fmt: skip
    assert {k: v for k, v in run1.items() if k not in variable} == legacy_run1
    rerun_fixed = {k: v for k, v in rerun.items() if k not in variable}
    assert set(rerun_fixed) == legacy_keys | {"flaky_tests"}
    assert rerun_fixed.pop("flaky_tests") == ["tests/a.py::t[x]"]
    assert rerun_fixed == legacy_rerun
    # many flaky reruns in the journal, check runs: nothing is filed, nothing is stored
    journal_flakes(5)
    state: dict = {}
    debt.run_pass(state)
    assert flaky_tickets(env) == []
    assert not [c for c in creates(env) if c[1].startswith("Fix flaky test")]
    assert "debt" not in state
