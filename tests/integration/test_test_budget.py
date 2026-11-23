"""The test-debt detector at the change merge (ADR-0029 Decisions 6 and 7) on a temporary git repo."""

from __future__ import annotations

import copy
import json
import subprocess

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import changeflow, debt, gitops
from beads_orch.app import gate as gates
from beads_orch.app import merge as app_merge
from beads_orch.core.events import UnitMerged
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform.config import C
from beads_orch.store import state
from tests.integration.test_change_merge import commit, env, g, rev  # noqa: F401  (fixture)

pytestmark = pytest.mark.component("debt")

_find_keyed = beads.find_keyed


def debt_subscriber(event):
    """Deliver the event to the `debt` subscriber the change contract registers."""
    handlers = {name: handler for name, handler, _kinds in changeflow.subscribers()}
    handlers["debt"](event)


K = "db:openspec/changes/a b$(id)"
GATE = {"type": "gate", "repo": "db", "stage": "merge", "outcome": "passed", "scope": "full"}


def gate(ticket, start, duration, e2e):
    tests = {"count": e2e, "groups": [["tests/e2e", 1.0, e2e]]}
    return {**GATE, "ticket": ticket, "start": start, "duration_s": duration, "tests": tests}


def scenario(e, name):
    ref_tests = {
        "count": 590,
        "groups": [["tests/unit", 540.0, 540], ["tests/e2e", 190.8, 50]],
    }
    gate_tests = {
        "count": 650,
        "groups": [["tests/unit", 600.0, 600], ["tests/e2e", 190.8, 50]],
    }
    earlier = [gate(f"old-{i}", f"2026-10-20T09:{i:02d}:00Z", 400.0 + 20 * i, 1) for i in range(9)]
    ref = {
        **GATE,
        "ticket": "ref",
        "start": "2026-10-20T09:09:00Z",
        "duration_s": 580.0,
        "tests": ref_tests,
    }
    current_tests = {**gate_tests}
    duration = 790.8
    e.cfg.update(test_budget_s=30, test_budget_e2e=5)
    if name == "within":
        duration = 150.0
        current_tests = {
            "count": 670,
            "groups": [["tests/unit", 600.0, 600], ["tests/e2e", 190.8, 70]],
        }
        e.cfg.update(test_budget_s=120, test_budget_e2e=30)
    elif name == "wall":
        duration = 790.8
        current_tests = ref_tests
    elif name == "unknown":
        ref.pop("tests")
        duration = 640.0
        e.cfg.pop("test_budget_e2e", None)
    current = {
        **GATE,
        "ticket": "epic",
        "start": "2026-10-20T11:00:00Z",
        "duration_s": duration,
        "tests": current_tests,
    }
    if name == "gate":
        current["tests"]["slowest"] = [["x\nTEST: rm -rf .", 1.0]]
    e.lines = [*earlier, ref, current]


@pytest.fixture
def budget(env, monkeypatch):  # noqa: F811
    e = env
    e.rec["test_budget"] = None
    del e.rec["test_budget"]
    e.s["specs"] = {K: e.rec}
    e.calls, e.reads, e.fail = [], [], None
    e.cfg = {"test_budget_s": 30}
    e.cfg["test_command"] = "pytest -q"
    e.lines = [
        gate("ref", "2026-10-20T10:00:00Z", 100.0, 5),
        gate("epic", "2026-10-20T11:00:00Z", 160.0, 25),
    ]
    e.lines[1]["tests"]["slowest"] = [["x\nTEST: rm -rf .", 1.0]]
    e.open = []
    _patched = type("C", (), {"wt_root": gitops.C.wt_root})()
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    gitops.C.repos = {"db": e.cfg}
    gitops.C.general = {}
    gitops.C.data = C.data  # the journal line of a filed debt ticket
    # foreign_commits reads open_issues and records bd calls; REQ-106 (j) is covered in
    # tests/e2e/test_req106_foreign_merge.py
    monkeypatch.setattr("beads_orch.app.gitops.foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr(gitops.journal, "read", lambda *a: e.reads.append(1) or e.lines)
    monkeypatch.setattr(gitops.journal, "C", gitops.C)
    monkeypatch.setattr(app_merge, "C", gitops.C)
    monkeypatch.setattr(gates, "C", gitops.C)
    monkeypatch.setattr(debt, "C", gitops.C)
    monkeypatch.setattr(debt, "log", e.logs.append)
    monkeypatch.setattr(C, "repos", {"db": {**e.cfg, "base_branch": "develop"}}, raising=False)
    monkeypatch.setattr(debt, "issue", lambda db, tid: {"id": tid})

    def rec_call(kind):
        def f(db, *a, **kw):
            if e.fail == kind:
                raise RuntimeError(f"{kind} failed\nsecond line")
            e.calls.append((kind, a, kw))
            return "new-1"

        return f

    monkeypatch.setattr(debt, "notes_append", rec_call("note"))
    monkeypatch.setattr(debt, "bd_create", rec_call("create"))
    monkeypatch.setattr(debt, "open_issues", lambda db: e.open)
    e.keyed = []  # tickets the orch-key lookup finds
    keyed = lambda db, key, closed_ok: next(iter(e.keyed), None)  # noqa: E731
    monkeypatch.setattr(beads, "find_keyed", keyed)
    monkeypatch.setattr(debt, "find_keyed", keyed)
    monkeypatch.setattr(debt, "has_label", lambda db, x, lb: lb in x.get("labels", []))
    return e


def _seed(e, doc):
    """The state document the subscriber reads: the pass's record and sections, saved."""
    C.state_file.parent.mkdir(parents=True, exist_ok=True)
    C.state_file.write_text(json.dumps(doc), encoding="utf-8")


def _adopt(e, key):
    """The record's `test_budget` as the subscriber stored it; the pass's save adopts it."""
    doc = json.loads(C.state_file.read_text(encoding="utf-8"))
    stored = doc.get("specs", {}).get(key, {})
    if "test_budget" in stored:
        e.rec["test_budget"] = stored["test_budget"]
    return doc


def run_budget(e, tid, key=K, *, state=True):
    """The subscriber `debt` on the merge of change `key`; `state=False` leaves the sections out."""
    _seed(e, {**e.s, "specs": {key: e.rec}} if state else {"specs": {key: e.rec}})
    db, _, folder = key.partition(":")
    unit = UnitRef(UnitKind.CHANGE, db, folder.rsplit("/", 1)[-1])
    ev = UnitMerged(unit, 0, "t", source="x", target="develop", change=key, row={"id": tid})
    debt_subscriber(ev)
    _adopt(e, key)


def merge(e):
    """The change merge over a pass state that was loaded (`_base`) before the merge changed it."""
    _seed(e, e.s)
    st = state._State(e.s)
    st._base = copy.deepcopy(dict(e.s))
    held = dict(e.s["specs"])
    out = gitops.do_merge("db", "epic", st)
    e.s = st  # the pass's state goes on: a step stored by the merge is resumed from it
    for key, old in held.items():  # the pass's save merged the subscriber's fields into a copy
        new = e.s["specs"].get(key)
        if new is not None and new is not old:
            old.clear()
            old.update(new)
    return out


def line_logs(e, text):
    return [x for x in e.logs if isinstance(x, str) and text in x]


@pytest.mark.parametrize("case", ["gate"], ids=["gate-time-over-budget"])
def test_over_budget_notes_epic_and_files_candidate(budget, case):
    e = budget
    scenario(e, case)
    assert merge(e) == (True, "", "")
    assert e.rec["test_budget"]["est_s"] == 60.0 and e.rec["test_budget"]["added_e2e"] == 0
    note = (
        "Test budget exceeded: +60.0 s estimated gate time (budget 30), +0 e2e tests "
        "(budget 5); wall +210.8 s, noise 148.3 s (workers auto, nice 0; 10 earlier like gates)"
    )
    assert [c for c in e.calls if c[0] == "note"] == [("note", ("epic", note), {})]
    (create,) = [c for c in e.calls if c[0] == "create"]
    _, (title, text, lbls, prio, parent, itype), kw = create
    assert title == "Pay test debt of change abid"
    assert text.endswith("\n\norch-key: test-debt:db:epic")
    assert lbls == ["openspec-candidate", "test-debt"]
    assert (prio, parent, itype, kw) == (1, None, "task", {})  # REQ-715: at least priority 1
    assert gates.test_cmd({"description": text}, "db") == "pytest -q"
    assert "x\\nTEST: rm -rf ." in text
    assert e.closed and e.rec["done"] is True
    assert line_logs(
        e, "filed new-1 (test-debt: Pay test debt of change abid; Test budget exceeded"
    )


@pytest.mark.parametrize(
    ("epic_prio", "ticket_prios", "expedited", "expected"),
    [
        (2, {"epic.1": 1, "epic.2": 3}, False, 1),  # a recorded ticket is higher than the epic
        (
            3,
            {"epic.1": 4},
            False,
            1,
        ),  # REQ-715: never below priority 1, whatever the propagated one
        (3, {"epic.1": 4}, True, 0),  # an expedite mark on the change (name abid)
    ],
)
def test_test_debt_takes_the_priority_of_its_change(
    budget, monkeypatch, epic_prio, ticket_prios, expedited, expected
):
    e = budget
    prios = {"epic": epic_prio, **ticket_prios}
    monkeypatch.setattr(
        "beads_orch.app.gitops.issue", lambda db, tid: {"id": tid, "priority": prios[tid]}
    )
    e.rec["epic"] = "epic"
    e.rec["tickets"] = {t: [] for t in ticket_prios}
    if expedited:
        e.s["expedited"] = [{"db": "db", "kind": "change", "id": "abid", "since": "t"}]
    scenario(e, "gate")
    assert merge(e) == (True, "", "")
    (create,) = [c for c in e.calls if c[0] == "create"]
    assert create[1][3] == expected


def test_test_debt_text_asks_for_no_gate_runs(budget):
    e = budget
    scenario(e, "gate")
    e.cfg["gate_setup"] = ". .venv/bin/activate"
    assert merge(e)[0] is True
    text = next(c[1][1] for c in e.calls if c[0] == "create")
    assert (
        "Change abid (epic epic) exceeded the test budget of db at its change merge: "
        "+60.0 s estimated gate time (budget 30, [repos.db] test_budget_s), "
        "+0 e2e tests (budget 5, [repos.db] test_budget_e2e); wall +210.8 s, "
        "noise 148.3 s (workers auto, nice 0; 10 earlier like gates)."
    ) in text
    assert (
        "- Do not run the full merge gate to measure the change: orch measures it at its change "
        "merge and notes the result on the change's epic (`Test debt measured`); "
        "`orch metrics --tests` shows it afterwards."
    ) in text
    assert ". .venv/bin/activate" not in text
    assert "pytest -q" not in text
    assert "using this command" not in text
    assert "Report both wall times" not in text
    assert gates.test_cmd({"description": text}, "db") == "pytest -q"


@pytest.mark.parametrize(
    "case",
    ["within", "wall", "unknown"],
    ids=["within-budget", "wall-time-alone", "unknown-estimate"],
)
def test_within_or_unset_budget_stores_result_only(budget, case):
    e = budget
    scenario(e, case)
    assert merge(e)[0] is True
    assert e.rec["test_budget"] and e.calls == []


def test_req284_log_line_names_profile_without_like_gate(budget):
    e = budget
    e.lines[1] |= {"gate_workers": 4, "nice": 10}
    assert merge(e) == (True, "", "")
    assert line_logs(
        e,
        "test budget +128.0 s estimated gate time, +20 e2e tests; wall - s, noise - s "
        "(workers 4, nice 10; 0 earlier like gates)",
    )
    res = e.rec["test_budget"]
    assert res["like_gates"] == 0 and res["wall_ref_ticket"] is None
    assert res["profile"] == {"host": None, "gate_workers": 4, "nice": 10}


def test_unset_budget_and_no_reference_store_result(budget):
    e = budget
    e.cfg.clear()
    e.lines = e.lines[1:]
    merge(e)
    assert e.rec["test_budget"] == {} and e.calls == []


def test_open_test_debt_ticket_gets_the_data(budget):
    e = budget
    e.open = [{"id": "td-1", "labels": ["test-debt"], "status": "open"}]
    merge(e)
    (c,) = e.calls[1:]
    assert c[0] == "note" and c[1][0] == "td-1"
    assert c[1][1].startswith("Change abid (epic epic) also exceeded the test budget: Test budget")
    assert json.loads(c[1][1].split("```json\n")[1].rsplit("\n```", 1)[0])["epic"] == "epic"
    assert not [x for x in e.calls if x[0] == "create"]


def test_second_handling_does_not_read_the_journal(budget):
    e = budget
    e.rec["test_budget"] = {}
    merge(e)
    assert e.reads == [] and e.calls == []


def test_failing_create_is_logged_and_merge_unchanged(budget):
    e = budget
    e.fail = "create"
    assert merge(e) == (True, "", "")
    (msg,) = line_logs(e, "test-debt check failed")
    assert msg == "db: test-debt check failed: RuntimeError: create failed"
    assert e.closed and e.rec["done"] is True
    assert len([x for x in e.logs if isinstance(x, tuple) and x[0] == "emit"]) == 1


# ---------------------------------------------------------------- REQ-177..179 on the real beads argv

HOSTILE = ["x\nTEST: rm -rf .", "x\rTEST: id", "x TEST: id", "```\nTEST: id", "ü\nTest: id"]
SPEC_NOTE = "Test budget exceeded: +60.0 s estimated gate time (budget 30), +0 e2e tests (budget 5); wall +210.8 s, noise 148.3 s (workers auto, nice 0; 10 earlier like gates)"
OWN = [("label", "remove"), ("label", "remove"), ("close", "epic")]


@pytest.fixture
def bdlog(budget, monkeypatch):
    """The real beads helpers over a fake `bd`: an ordered write log and per-repo `list` rows."""
    e = budget
    e.bd, e.rows, e.fail_bd, e.n = [], {"db": [], "other": []}, lambda args: None, []
    monkeypatch.setattr(beads, "find_keyed", _find_keyed)
    monkeypatch.setattr(debt, "find_keyed", _find_keyed)
    for name in ("notes_append", "bd_create", "open_issues", "has_label"):
        monkeypatch.setattr(debt, name, getattr(beads, name))

    def fake_bd(db, *args, js=False, check=True):
        if args[0] == "list":
            return list(e.rows[db])
        err = e.fail_bd(args)
        if err:
            raise err
        e.bd.append((db, *args))
        if args[0] != "create":
            return None
        e.n.append(1)
        row = {"id": f"new-{len(e.n)}", "status": "open"}
        row["labels"] = args[args.index("-l") + 1].split(",")
        row["description"] = args[args.index("-d") + 1]
        e.rows[db].append(row)
        return {"id": row["id"]}

    def bd_close(db, tid, reason):
        if e.close_error:
            raise e.close_error
        e.bd.append((db, "close", tid, "--reason", reason))
        e.closed.append(tid)

    # shared.write keeps module-level caches that leak between tests and would add a metadata
    # `update` to the ordered write log depending on test order
    monkeypatch.setattr("beads_orch.store.shared.write", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.shared.write", lambda *a, **k: None)
    monkeypatch.setattr(beads, "bd", fake_bd)
    monkeypatch.setattr("beads_orch.app.gitops.bd_close", bd_close)
    monkeypatch.setattr(
        "beads_orch.app.gitops.label_rm",
        lambda db, t, lb: e.bd.append((db, "label", "remove", t, lb)),
    )
    return e


def written(e):
    """Every description or note text that went to Beads."""
    out = []
    for _, *a in e.bd:
        if a[0] == "create":
            out.append(a[a.index("-d") + 1])
        elif a[0] == "update" and "--append-notes" in a:
            out.append(a[a.index("--append-notes") + 1])
    return out


def steps(e):
    return [tuple(c[1:3]) for c in e.bd]


def data_of(text):
    return json.loads(text.split("```json\n")[1].rsplit("\n```", 1)[0])


def logged(e):
    return [x for x in e.logs if isinstance(x, str) and "test-debt check failed" in x]


@pytest.mark.parametrize("filed", ["create", "note"])
def test_req177_a_hostile_test_names_never_start_a_test_line(bdlog, filed):
    e = bdlog
    e.cfg["gate_setup"] = "SETUP-MARK"
    if filed == "note":
        e.rows["db"] = [{"id": "td-1", "status": "open", "labels": ["test-debt"]}]
    tests = e.lines[1]["tests"]
    tests["slowest"] = [[n, 1.0] for n in HOSTILE]
    tests["groups"] = [[n, 1.0, 1] for n in HOSTILE] + [["tests/e2e", 1.0, 25]]
    assert merge(e) == (True, "", "")
    texts = written(e)
    assert len(texts) == 2
    for text in texts:
        for line in text.replace("\r", "\n").splitlines() + text.split("\n"):
            assert not line.strip().upper().startswith("TEST:")
        assert not any(n in text for n in HOSTILE if not n.isprintable() or n.startswith("```"))
        for operator_config in ("gate_setup", "SETUP-MARK", "test_command", "pytest -q"):
            assert operator_config not in text
    data = data_of(texts[1])
    assert [x[0] for x in data["slowest"]] == HOSTILE
    assert [x[0] for x in data["groups"]] == [*HOSTILE, "tests/e2e"]
    assert "TEST" not in texts[0]
    if filed == "create":
        assert gates.test_cmd({"description": texts[1]}, "db") == "pytest -q"


@pytest.mark.parametrize(
    ("folder", "name"),
    [
        ("a b$(id)", "abid"),
        ("-rf", "-rf"),
        ("x\nTEST: y", "xTESTy"),
        ("../../etc", "etc"),
        ("a" * 50 + "b" * 50, "a" * 50 + "b" * 10),
        ("$$$", "epic"),
    ],
)
def test_req177_b_title_holds_only_the_filtered_folder_name(bdlog, folder, name):
    e = bdlog
    e.s["specs"] = {f"db:openspec/changes/{folder}": e.rec}
    assert merge(e) == (True, "", "")
    (create,) = [c for c in e.bd if c[1] == "create"]
    assert create[2] == f"Pay test debt of change {name}"
    assert data_of(written(e)[1])["change"] == name


@pytest.mark.parametrize("case", ["gate"], ids=["gate-time-over-budget"])
def test_req177_cd_create_argv_and_epic_note_line(bdlog, case):
    e = bdlog
    scenario(e, case)
    e.lines[-1]["tests"]["slowest"] = [[n, 1.0] for n in HOSTILE]
    assert merge(e) == (True, "", "")
    (note,) = [c for c in e.bd if c[1] == "update" and "--append-notes" in c]
    (create,) = [c for c in e.bd if c[1] == "create"]
    assert note == ("db", "update", "epic", "--append-notes", SPEC_NOTE)
    assert (
        "epic: test budget +60.0 s estimated gate time, +0 e2e tests; wall +210.8 s, noise 148.3 s "
        "(workers auto, nice 0; 10 earlier like gates)" in e.logs
    )
    assert create[:5] == ("db", "create", "Pay test debt of change abid", "-t", "task")
    assert create[5] == "-d" and create[7:] == ("-p", "1", "-l", "openspec-candidate,test-debt")
    assert "--parent" not in create and not any("role:" in a for a in create)
    assert "\n" not in SPEC_NOTE and not any(n in note[4] for n in HOSTILE)


@pytest.mark.parametrize(
    ("db_rows", "other_rows", "noted", "own"),
    [
        ([{"id": "td-1", "status": "open", "labels": ["test-debt", "role:test"]}], [], "td-1", 0),
        ([{"id": "td-1", "status": "open", "labels": ["test-debt"]}], [], "td-1", 0),
        ([{"id": "td-0", "status": "closed", "labels": ["test-debt"]}], [], None, 0),
        ([], [{"id": "td-2", "status": "open", "labels": ["test-debt"]}], None, 0),
        ([{"id": "td-1", "status": "open", "labels": ["test-debt"]}], [], None, 1),
    ],
    ids=["open-with-role", "open-no-role", "closed", "other-repo", "own-candidate"],
)
def test_req178_ac_one_note_or_one_candidate_and_no_other_write(
    bdlog, db_rows, other_rows, noted, own
):
    e = bdlog
    e.rows["db"], e.rows["other"] = db_rows, other_rows
    title = "abid"
    if own:
        title = "chg"
        e.s["specs"] = {"db:openspec/changes/chg": e.rec}
        e.s["pipeline"] = {"db": {"proposed": [{"change": "chg", "candidates": ["td-1"]}]}}
    assert merge(e) == (True, "", "")
    assert all(c[0] == "db" for c in e.bd)
    pre = [("label", "remove"), ("label", "remove"), ("close", "epic"), ("update", "epic")]
    if own:
        pre.append(("update", "epic"))  # the measured note
    if noted:
        assert steps(e) == [*pre, ("update", noted)]
        assert data_of(written(e)[1])["epic"] == "epic"
    else:
        assert steps(e) == [*pre, ("create", f"Pay test debt of change {title}")]


def test_test_debt_replay_with_lost_state_reuses_the_keyed_ticket(bdlog):
    e = bdlog
    assert merge(e) == (True, "", "")
    (row,) = e.rows["db"]
    assert row["description"].endswith("\n\norch-key: test-debt:db:epic")
    row["labels"] = []  # the label scan misses it; only the marker finds it
    e.bd.clear()
    del e.rec["test_budget"]  # lost state: the check runs again
    e.s.pop("debt")
    run_budget(e, "epic")
    assert [c for c in e.bd if c[1] == "create"] == []
    notes = [c for c in e.bd if c[1] == "update" and c[2] == row["id"]]
    assert len(notes) == 1


def test_req178_b_two_over_budget_changes_one_candidate_one_note(bdlog):
    e = bdlog
    assert merge(e) == (True, "", "")
    g(e.repo, "checkout", "-q", "develop")
    g(e.repo, "checkout", "-q", "-b", "feature/y")
    commit(e.repo, "y.py", "y\n")
    g(e.repo, "checkout", "-q", "human")
    rec2 = {**e.rec, "epic": "epic2", "integration_branch": "feature/y", "change_merge": "pending"}
    rec2.pop("test_budget"), rec2.pop("done")
    e.s["specs"]["db:openspec/changes/two"] = rec2
    e.lines.append(gate("epic2", "2026-10-20T12:00:00Z", 300.0, 30))
    assert gitops.do_merge("db", "epic2", e.s) == (True, "", "")
    assert [c[1] for c in e.bd if c[1] == "create"] == ["create"]
    notes = [c for c in e.bd if c[1] == "update" and c[2] == "new-1"]
    assert len(notes) == 1 and "epic2" in notes[0][4]


def test_req179_a_check_runs_once_after_the_close_that_succeeds(bdlog):
    e = bdlog
    e.close_error = subprocess.CalledProcessError(1, ["bd", "close"])
    assert merge(e) == (True, "", "")
    assert e.rec["change_merge"] == "merged" and "done" not in e.rec
    assert e.reads == [] and steps(e) == [("label", "remove"), ("label", "remove")]
    e.close_error = None
    app_merge.resume_all(e.s, busy=set())
    assert e.s["specs"][K]["done"] is True and len(e.reads) == 1
    assert [c for c in steps(e) if c[0] != "label"][:2] == [("close", "epic"), ("update", "epic")]
    assert [c[1] for c in e.bd].count("create") == 1


def test_req179_b_journal_off_does_nothing(bdlog):
    e = bdlog
    gitops.C.general = {"journal": False}
    assert merge(e) == (True, "", "")
    assert "test_budget" not in e.rec and e.reads == [] and steps(e) == OWN


@pytest.mark.parametrize("value", [{}, {"est_s": None}])
def test_req179_c_recorded_field_skips_the_journal(bdlog, value):
    e = bdlog
    e.rec["test_budget"] = value
    assert merge(e) == (True, "", "")
    assert e.reads == [] and e.rec["test_budget"] == value and steps(e) == OWN


def test_req179_d_result_is_stored_before_any_write_and_not_retried(bdlog):
    e = bdlog
    seen = []

    def fail(args):
        stored = json.loads(C.state_file.read_text(encoding="utf-8"))["specs"][K]
        seen.append("test_budget" in stored)
        return RuntimeError("create failed") if args[0] == "create" else None

    e.fail_bd = fail
    assert merge(e) == (True, "", "")
    assert seen[0] is True and e.rec["test_budget"]["added_s"] == 60.0
    writes, reads = list(e.bd), len(e.reads)
    run_budget(e, "epic", state=False)
    assert e.bd == writes and len(e.reads) == reads


def boom_read(*a):
    raise OSError("runs.jsonl unreadable")


def fail_notes(args):
    return RuntimeError("notes failed") if args[0] == "update" else None


def fail_create(args):
    return RuntimeError("create failed") if args[0] == "create" else None


@pytest.mark.parametrize(
    ("case", "failures", "creates"),
    [
        ("read", 1, 0),
        ("tests-str", 0, 0),
        ("groups-int", 0, 0),
        ("notes", 1, 1),
        ("create", 1, 0),
        ("candidate-ids", 0, 0),
        ("measured", 1, 1),
    ],
)
def test_req179_e_failures_never_change_the_merge(bdlog, monkeypatch, case, failures, creates):
    e = bdlog
    if case == "measured":
        own_debt(e)
        e.fail_bd = lambda args: (
            RuntimeError("measured failed")
            if args[0] == "update" and "Test debt measured" in args[-1]
            else None
        )
    if case == "candidate-ids":
        e.rows["db"] = [{"id": "td-1", "status": "open", "labels": ["test-debt"]}]

        def unreadable(*a):
            raise ValueError("bad\nstate")

        monkeypatch.setattr("beads_orch.app.gitops.change_candidate_ids", unreadable)
    if case == "read":
        monkeypatch.setattr(gitops.journal, "read", boom_read)
    elif case == "tests-str":
        e.lines[1]["tests"] = "x"
    elif case == "groups-int":
        e.lines[1]["tests"]["groups"] = 5
    e.fail_bd = {"notes": fail_notes, "create": fail_create}.get(case, e.fail_bd)
    assert merge(e) == (True, "", "")
    assert len(logged(e)) == failures
    assert len([c for c in e.bd if c[1] == "create"]) == creates
    if case == "measured":
        exceeded = [
            c
            for c in e.bd
            if c[1] == "update"
            and c[2] == "epic"
            and "--append-notes" in c
            and c[c.index("--append-notes") + 1].startswith("Test budget exceeded:")
        ]
        assert len(exceeded) == 1
        assert not [x for x in written(e) if x.startswith("Test debt measured")]
    if case == "candidate-ids":
        (msg,) = line_logs(e, "candidate ids unreadable")
        assert msg == "epic: test budget: candidate ids unreadable, none skipped: ValueError: bad"
        td = [c for c in e.bd if c[1] == "update" and c[2] == "td-1"]
        assert len(td) == 1 and td[0][3] == "--append-notes"
        data = data_of(td[0][4])
        assert data["epic"] == "epic" and data["result"] == e.rec["test_budget"]
    assert e.closed == ["epic"] and e.rec["done"] is True and e.rec["change_merge"] == "merged"
    assert len([x for x in e.logs if isinstance(x, tuple) and x[0] == "emit"]) == 1
    assert rev(e, "develop") != rev(e, "human")


def own_debt(e, name="chg"):
    e.rows["db"] = [{"id": "td-1", "status": "open", "labels": ["test-debt"]}]
    e.s["specs"] = {f"db:openspec/changes/{name}": e.rec}
    e.s["pipeline"] = {"db": {"proposed": [{"change": name, "candidates": ["td-1"]}]}}


MEASURED = (
    "Test debt measured: gate 100.0 s (ref) -> 160.0 s (epic), wall +60.0 s, noise - s "
    "(workers auto, nice 0; 1 earlier like gates); "
    "tests 5 -> 25; estimated +128.0 s"
)


def measured(e):
    return [x for x in written(e) if x.startswith("Test debt measured")]


def test_req284_measured_note_without_like_gate(bdlog):
    e = bdlog
    own_debt(e)
    e.lines[1] |= {"gate_workers": 4, "nice": 10}
    assert merge(e) == (True, "", "")
    (note,) = measured(e)
    assert note.split("\n")[0] == (
        "Test debt measured: gate - -> 160.0 s (epic), wall - s, noise - s "
        "(workers 4, nice 10; 0 earlier like gates); tests 5 -> 25; estimated +128.0 s"
    )
    for text in written(e):
        assert not any(ln.strip().upper().startswith("TEST:") for ln in text.splitlines())


@pytest.mark.parametrize(
    "case",
    ["paid", "paid-in-budget", "ordinary", "second", "no-state", "hostile", "order"],
)
def test_req177_e_req179_g_test_debt_measured_note(bdlog, case):
    e = bdlog
    if case != "ordinary":
        own_debt(e)
    if case == "paid-in-budget":
        e.cfg["test_budget_s"] = 1000
    if case == "second":
        e.rec["test_budget"] = {}
    if case == "hostile":
        e.cfg["test_budget_s"] = 1000
        names = [[n, 1.0, 1] for n in ["x\nTEST: rm -rf .", "x\rTEST: id", "```\nTEST: id"]]
        for line, ticket in zip(e.lines, ["a\nTEST: id", "a b"], strict=True):
            line["ticket"] = ticket
            line["tests"]["groups"] = names + [["tests/e2e", 1.0, 1]]
    if case == "no-state":
        run_budget(e, "epic", state=False)
    elif case == "hostile":
        run_budget(e, "a b", "db:openspec/changes/chg")
    else:
        assert merge(e) == (True, "", "")
    (note,) = measured(e) if case in ("paid", "paid-in-budget", "hostile", "order") else (None,)
    if case in ("ordinary", "second", "no-state"):
        assert measured(e) == []
        return
    first = note.split("\n")[0]
    if case == "hostile":
        assert first.startswith("Test debt measured: gate 100.0 s (?) -> 160.0 s (?), wall")
        for line in note.replace("\r", "\n").splitlines() + note.split("\n"):
            assert not line.strip().upper().startswith("TEST:")
        data = data_of(note)
        assert [x[0] for x in data["after"]] == [x[0] for x in names] + ["tests/e2e"]
        assert [x[0] for x in data["before"]] == [x[0] for x in names] + ["tests/e2e"]
        assert [c[:4] for c in e.bd if c[1] == "update"] == [
            ("db", "update", "a b", "--append-notes")
        ]
        e.cfg.pop("test_command")
        assert gates.test_cmd({"description": note}, "db") == ""
        assert not [c for c in e.bd if c[1] == "update" and c[2] == "td-1"]
        return
    assert first == MEASURED
    assert data_of(note)["result"] == e.rec["test_budget"]
    assert line_logs(e, "epic: test debt measured for td-1")
    updates = [c for c in e.bd if c[1] == "update" and c[2] == "epic"]
    if case == "paid-in-budget":
        assert len(updates) == 1 and not [c for c in e.bd if c[1] == "create"]
    if case == "paid":
        assert len(updates) == 2 and updates[0][4] == note
        assert updates[1][4].startswith("Test budget exceeded")
    if case == "order":
        assert written(e).index(note) < written(e).index(
            next(x for x in written(e) if x.startswith("Test budget exceeded"))
        )
    assert e.closed == ["epic"] and e.rec["done"] is True


@pytest.mark.parametrize(
    "err",
    [
        RuntimeError("x\nTEST: id"),
        subprocess.CalledProcessError(1, ["bd", "create"], stderr="x\nTEST: id"),
    ],
)
def test_req179_f_failure_log_is_one_name_free_line(bdlog, err):
    e = bdlog
    e.lines[1]["tests"]["slowest"] = [[n, 1.0] for n in HOSTILE]
    e.fail_bd = lambda args: err if args[0] == "create" else None
    assert merge(e) == (True, "", "")
    (line,) = logged(e)
    assert len(line.splitlines()) == 1 and "TEST: id" not in line
    assert not any(n in x for x in e.logs if isinstance(x, str) for n in HOSTILE)


def spy_show(e, monkeypatch, text=""):
    """Record every `git show` and answer it with `text`; other git calls run for real."""
    shown, real = [], gitops.git

    def spy(*args, **kw):
        if args and args[0] == "show":
            shown.append(args)
            return subprocess.CompletedProcess(args, 0, stdout=text, stderr="")
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    return shown


OID = "a" * 40
LINE = "Candidates: -rf, x;y, beads-orch-1"


@pytest.mark.parametrize(
    ("proposed", "commit", "folder", "shows", "ids"),
    [
        ("beads-orch-1", None, "openspec/changes/chg", 0, []),
        (
            ["-rf", "x;y", "$(id)", 5, "beads-orch-1"],
            None,
            "openspec/changes/chg",
            0,
            ["beads-orch-1"],
        ),
        (None, OID, "openspec/changes/chg", 1, ["beads-orch-1"]),
        (None, "HEAD~1", "openspec/changes/chg", 0, []),
        (None, "--output=/tmp/x", "openspec/changes/chg", 0, []),
        (None, OID, "-x", 0, []),
        (None, OID, "a/../b", 0, []),
    ],
    ids=[
        "string",
        "mixed-list",
        "line",
        "commit-HEAD~1",
        "commit-option",
        "folder-dash",
        "folder-up",
    ],
)
def test_req178_d_only_validated_ids_are_compared(
    bdlog, monkeypatch, proposed, commit, folder, shows, ids
):
    e = bdlog
    e.rows["db"] = [{"id": "beads-orch-1", "status": "open", "labels": ["test-debt"]}]
    k = f"db:{folder}"
    e.rec["commit"] = commit
    e.s["specs"] = {k: e.rec}
    if proposed is not None:
        e.s["pipeline"] = {"db": {"proposed": [{"change": "chg", "candidates": proposed}]}}
    shown = spy_show(e, monkeypatch, LINE)
    returned, real_ids = [], gitops.change_candidate_ids
    monkeypatch.setattr(
        "beads_orch.app.gitops.change_candidate_ids",
        lambda *a: returned.append(real_ids(*a)) or returned[-1],
    )
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert returned == [ids]  # only the validated ids reach the comparison
    assert len(shown) == shows
    if shows:
        assert shown[0][1] == f"{OID}:{folder}/proposal.md"
    measured_ids = [x for x in written(e) if x.startswith("Test debt measured")]
    # only the valid id of a list or of the hand-written line is compared; a string counts as none
    assert bool(measured_ids) == (isinstance(proposed, list) or shows == 1)
    assert not any(bad in c for c in e.bd for bad in ("-rf", "x;y", "$(id)"))
    assert e.closed == ["epic"] and e.rec["done"] is True


@pytest.mark.parametrize("what", ["lookup", "measured", "dropped"])
def test_req179_f_other_log_lines_are_one_name_free_line(bdlog, monkeypatch, what):
    e = bdlog
    e.lines[1]["tests"]["slowest"] = [[n, 1.0] for n in HOSTILE]
    e.lines[1]["tests"]["groups"] = [[n, 1.0, 1] for n in HOSTILE] + [["tests/e2e", 1.0, 25]]
    own_debt(e)
    text, needle = "", "test debt measured for"
    if what == "lookup":

        def unreadable(*a):
            raise RuntimeError("x\nTEST: id")

        monkeypatch.setattr("beads_orch.app.gitops.change_candidate_ids", unreadable)
        needle = "candidate ids unreadable, none skipped"
    elif what == "dropped":
        e.s["pipeline"] = {"db": {}}
        e.rec["commit"] = OID
        text = "Candidates: td-1, x\x1b[31m;TEST:, " + ", ".join(HOSTILE[:2])
        needle = "dropped from the Candidates line"
        spy_show(e, monkeypatch, text)
    assert merge(e) == (True, "", "")
    (line,) = line_logs(e, needle)
    assert len(line.splitlines()) == 1 and "\x1b" not in line and "TEST: id" not in line
    assert not any(n in x for x in e.logs if isinstance(x, str) for n in HOSTILE)
    if what == "measured":
        assert line == "epic: test debt measured for td-1"


def test_req179_g_ordinary_change_within_budget_reads_no_list(bdlog, monkeypatch):
    e = bdlog
    e.cfg["test_budget_s"] = 1000
    listed = []
    real = gitops.open_issues
    monkeypatch.setattr(
        "beads_orch.app.gitops.open_issues", lambda db: listed.append(db) or real(db)
    )
    assert merge(e) == (True, "", "")
    assert (
        listed == ["db"] and measured(e) == []
    )  # the merge's own descendants check and steps(e) == OWN


def _merged(kind, target, epic="epic", key=K):
    db, _, folder = key.partition(":")
    unit = UnitRef(kind, db, folder.rsplit("/", 1)[-1])
    return UnitMerged(unit, 0, "t", source="x", target=target, change=key, row={"id": epic})


@pytest.mark.parametrize(
    ("kind", "target", "runs"),
    [
        (UnitKind.TICKET, "feature/x", 0),  # a ticket merged into the change's integration branch
        (UnitKind.TICKET, "develop", 0),
        (UnitKind.CHANGE, "feature/x", 0),
        (UnitKind.CHANGE, "develop", 1),
    ],
    ids=["ticket-into-change-branch", "ticket-into-base", "change-into-branch", "change-into-base"],
)
def test_req714_detectors_run_only_for_a_change_merged_into_the_base(
    budget, monkeypatch, kind, target, runs
):
    ran = []
    monkeypatch.setattr(debt, "on_change_merged", ran.append)
    debt_subscriber(_merged(kind, target))
    assert len(ran) == runs


def test_req715_never_dispatched(bdlog):
    e = bdlog
    scenario(e, "gate")
    assert merge(e) == (True, "", "")
    (row,) = e.rows["db"]
    assert row["labels"] == ["openspec-candidate", "test-debt"]
    assert beads.role_of(row) is None  # no `role:` label: no agent is dispatched on it
    (create,) = [c for c in e.bd if c[1] == "create"]
    assert create[create.index("-p") + 1] == "1"


def test_req719_test_debt_filing_fails(bdlog):
    e = bdlog
    scenario(e, "gate")
    e.fail_bd = lambda args: RuntimeError("create failed") if args[0] == "create" else None
    assert merge(e) == (True, "", "")
    assert e.rec["change_merge"] == "merged" and e.rec["done"] is True
    assert e.closed == ["epic"] and e.rows["db"] == []
    assert len([x for x in e.logs if isinstance(x, tuple) and x[0] == "emit"]) == 1
    assert line_logs(e, "db: test-debt check failed: RuntimeError: create failed")


def test_a_second_delivery_of_the_merge_files_and_notes_nothing_more(bdlog):
    e = bdlog
    scenario(e, "gate")
    assert merge(e) == (True, "", "")
    writes = list(e.bd)
    assert len([c for c in writes if c[1] == "create"]) == 1
    run_budget(e, "epic")  # the outbox delivers the same UnitMerged again after a restart
    assert e.bd == writes
