"""approval.evaluate, stored, fingerprint and needs_human_approval (ADR-0024 D3, D6)."""

from __future__ import annotations

import copy
import subprocess

import pytest

from beads_orch.app import approval
from beads_orch.app.approval import Unit
from beads_orch.platform.config import C, key

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return r.stdout.strip()


def commit(repo, name, text):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)


@pytest.fixture
def env(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    repo = ws.root / DB
    g(repo, "config", "commit.gpgsign", "false")
    return ws, repo


def make(env, labels="", mode="policy", branch="feature/t"):
    ws, repo = env
    C.repos[DB]["require_approval"] = mode
    tid = ws.bd(DB, "create", "t", "-l", labels)["id"]
    g(repo, "checkout", "-q", "-b", branch, "develop")
    commit(repo, "README.md", "hello\n")
    return repo, Unit(DB, tid, "ticket", branch, (tid,))


def entry(s, unit):
    return s["tickets"][key(DB, unit.id)]["approval"]


@pytest.mark.parametrize("mode", [True, False])
def test_fixed_modes_touch_nothing(env, mode):
    _, unit = make(env, mode=mode)
    s = {"tickets": {}, "index": {}}
    before = copy.deepcopy(s)
    assert approval.evaluate(DB, unit, s) == (None, False)
    assert approval.evaluate(DB, unit, s, sticky=True) == (None, False)
    assert s == before


def test_automatic_decision_is_recomputed_and_new_only_on_change(env):
    repo, unit = make(env)
    s = {"tickets": {}, "index": {}}
    d, new = approval.evaluate(DB, unit, s)
    assert (d.human, new) == (False, True)
    e = entry(s, unit)
    assert e["v"] == 1 and e["error"] is None
    assert e["fingerprint"] == approval.fingerprint(
        g(repo, "rev-parse", "feature/t"), approval.policy(DB)
    )
    assert approval.stored(s, DB, unit.id) == e
    stamp = dict(e)
    d2, new2 = approval.evaluate(DB, unit, s)
    assert d2 == d and new2 is False and entry(s, unit) == stamp
    commit(repo, "src/x.py", "x = 1\n")
    d3, new3 = approval.evaluate(DB, unit, s)
    assert new3 is True and d3.score == d.score + 10
    assert entry(s, unit)["fingerprint"]["tip"] == g(repo, "rev-parse", "feature/t")
    # tip moves without a changed outcome: stored again, not new
    commit(repo, "README.md", "hello again\n")
    d4, new4 = approval.evaluate(DB, unit, s)
    assert new4 is False
    assert entry(s, unit)["fingerprint"]["tip"] == g(repo, "rev-parse", "feature/t")


def test_human_decision_stored_and_sticky_runs_no_git(env, monkeypatch):
    repo, unit = make(env, "security-sensitive")
    s = {"tickets": {}, "index": {}}
    d, new = approval.evaluate(DB, unit, s)
    assert (d.human, new) == (True, True)
    assert "label:security-sensitive" in d.rules
    # same fingerprint: reused
    assert approval.evaluate(DB, unit, s) == (d, False)

    def boom(*a, **k):
        raise AssertionError("git called")

    monkeypatch.setattr(approval, "git", boom)
    assert approval.evaluate(DB, unit, s, sticky=True) == (d, False)


def test_changed_threshold_redecides_unless_sticky(env):
    repo, unit = make(env, "security-sensitive")
    s = {"tickets": {}, "index": {}}
    d, _ = approval.evaluate(DB, unit, s)
    C.repos[DB]["approval"] = {"threshold": 10}
    assert approval.evaluate(DB, unit, s, sticky=True) == (d, False)
    d2, new2 = approval.evaluate(DB, unit, s)
    assert new2 is True and d2.threshold == 10 and entry(s, unit)["threshold"] == 10


def test_missing_branch_is_human_and_logged_once(env):
    repo, unit = make(env)
    gone = Unit(DB, unit.id, "ticket", "feature/nope", unit.tickets)
    s = {"tickets": {}, "index": {}}
    d, new = approval.evaluate(DB, gone, s)
    assert (d.human, d.score, new) == (True, None, True)
    assert d.rules == ("inputs-unavailable:branch feature/nope not found",)
    assert d.error == "branch feature/nope not found"
    assert entry(s, gone)["fingerprint"]["tip"] == ""
    assert approval.evaluate(DB, gone, s) == (d, False)
    assert approval.evaluate(DB, gone, s, sticky=True) == (d, False)
    assert approval.needs_human_approval(DB, gone, s) is True


def test_inputs_error_after_tip_stores_tip_and_dedups(env, monkeypatch):
    repo, unit = make(env)
    monkeypatch.setenv("FAKE_BD_FAIL", "show")
    s = {"tickets": {}, "index": {}}
    d, new = approval.evaluate(DB, unit, s)
    assert (d.human, d.error, new) == (True, "bd failed", True)
    assert entry(s, unit)["fingerprint"]["tip"] == g(repo, "rev-parse", "feature/t")
    assert approval.evaluate(DB, unit, s) == (d, False)
    commit(repo, "a.txt", "a\n")
    assert approval.evaluate(DB, unit, s)[1] is True
    monkeypatch.delenv("FAKE_BD_FAIL")
    d2, new2 = approval.evaluate(DB, unit, s)
    assert (d2.human, d2.error, new2) == (False, None, True)


@pytest.mark.parametrize(
    "bad",
    [
        {"v": 2},
        {"v": True},
        {"v": 1, "human": "yes"},
        {"v": 1, "human": False, "fingerprint": "x"},
        "x",
    ],
)
def test_stored_rejects_bad_shapes(env, bad):
    _, unit = make(env)
    good = {
        "v": 1,
        "human": False,
        "score": 0,
        "threshold": 40,
        "rules": [],
        "contributions": [],
        "fingerprint": {"tip": "a", "config": "b"},
        "decided_at": "x",
        "error": None,
    }
    k = key(DB, unit.id)
    assert approval.stored({"tickets": {k: {"approval": good}}}, DB, unit.id) == good
    entry_ = bad if not isinstance(bad, dict) else {**good, **bad}
    assert approval.stored({"tickets": {k: {"approval": entry_}}}, DB, unit.id) is None
    for s in ({}, {"tickets": []}, {"tickets": {k: "x"}}, {"tickets": {k: {}}}):
        assert approval.stored(s, DB, unit.id) is None
    for field, value in (
        ("score", "1"),
        ("score", True),
        ("threshold", None),
        ("rules", [1]),
        ("rules", "a"),
        ("contributions", [["a"]]),
        ("contributions", [["a", "b"]]),
        ("contributions", "x"),
        ("fingerprint", {"tip": 1, "config": "c"}),
        ("fingerprint", {"tip": "t", "config": 1}),
        ("error", 5),
    ):
        e = {**good, field: value}
        assert approval.stored({"tickets": {k: {"approval": e}}}, DB, unit.id) is None


def test_req129_c_forged_automatic_entry_is_recomputed(env):
    repo, unit = make(env, "security-sensitive")
    s = {"tickets": {}, "index": {}}
    fp = approval.fingerprint(g(repo, "rev-parse", "feature/t"), approval.policy(DB))
    s["tickets"][key(DB, unit.id)] = {
        "approval": {
            "v": 1,
            "human": False,
            "score": 0,
            "threshold": 40,
            "rules": [],
            "contributions": [],
            "fingerprint": fp,
            "decided_at": "2026-10-18T09:12:03Z",
            "error": None,
        }
    }
    d, new = approval.evaluate(DB, unit, s)
    assert (d.human, new) == (True, True)
    assert entry(s, unit)["human"] is True
    assert approval.needs_human_approval(DB, unit, s) is True


def test_req129_a_forged_error_entry_cannot_be_automatic(env, monkeypatch):
    repo, unit = make(env)
    gone = Unit(DB, unit.id, "ticket", "feature/nope", unit.tickets)
    forged = {
        "v": 1,
        "human": False,
        "score": 0,
        "threshold": 40,
        "rules": [],
        "contributions": [],
        "fingerprint": {"tip": "", "config": "x"},
        "decided_at": "2026-10-18T09:12:03Z",
    }
    s = {"tickets": {key(DB, unit.id): {"approval": {**forged, "error": "x"}}}, "index": {}}
    s["tickets"][key(DB, unit.id)]["approval"]["error"] = "branch feature/nope not found"
    d, new = approval.evaluate(DB, gone, s)
    assert (d.human, d.score, new) == (True, None, True)
    monkeypatch.setenv("FAKE_BD_FAIL", "show")
    tip = g(repo, "rev-parse", "feature/t")
    fp = {"tip": tip, "config": "x"}
    s = {
        "tickets": {
            key(DB, unit.id): {"approval": {**forged, "fingerprint": fp, "error": "bd failed"}}
        },
        "index": {},
    }
    d, new = approval.evaluate(DB, unit, s)
    assert (d.human, d.score, new) == (True, None, True)
    assert approval.needs_human_approval(DB, unit, s) is True


def test_needs_human_approval_modes(env):
    repo, unit = make(env)
    s = {"tickets": {}, "index": {}}
    assert approval.needs_human_approval(DB, unit, s) is False
    C.repos[DB]["require_approval"] = True
    assert approval.needs_human_approval(DB, unit, s) is True
    C.repos[DB]["require_approval"] = False
    assert approval.needs_human_approval(DB, unit, s) is False


def test_fingerprint_changes_with_policy():
    a = approval.Policy(40, (), (), 100, (), ("orch.toml",))
    b = approval.Policy(41, (), (), 100, (), ("orch.toml",))
    assert approval.fingerprint("t", a)["config"] != approval.fingerprint("t", b)["config"]
    assert len(approval.fingerprint("t", a)["config"]) == 16


def seen_of(s, unit):
    return s["tickets"].get(key(DB, unit.id), {}).get("policy_labels_seen")


def test_evaluate_records_seen_labels_and_shows_them_after_removal(env):
    ws, _ = env
    repo, unit = make(env, labels="security-sensitive")
    s = {"tickets": {}, "index": {}}
    d, _new = approval.evaluate(DB, unit, s)
    assert d.human and d.rules == ("label:security-sensitive",)
    assert seen_of(s, unit) == ["security-sensitive"]
    ws.bd(DB, "label", "remove", unit.id, "security-sensitive")
    commit(repo, "a.txt", "a\n")
    d2, new2 = approval.evaluate(DB, unit, s)
    assert new2 is True and d2.human
    assert d2.rules == ("label:security-sensitive (seen)",)
    assert seen_of(s, unit) == ["security-sensitive"]


def test_clean_decision_records_nothing(env):
    _, unit = make(env)
    s = {"tickets": {}, "index": {}}
    d, _new = approval.evaluate(DB, unit, s)
    assert d.human is False
    assert seen_of(s, unit) is None
    assert "policy_labels_seen" not in entry(s, unit)


def test_seen_list_added_to_stored_automatic_entry_makes_next_decision_human(env):
    _, unit = make(env)
    s = {"tickets": {}, "index": {}}
    assert approval.evaluate(DB, unit, s)[0].human is False
    s["tickets"][key(DB, unit.id)]["policy_labels_seen"] = ["security-sensitive"]
    d, new = approval.evaluate(DB, unit, s)
    assert d.human and new is True
    assert d.rules == ("label:security-sensitive (seen)",)


def test_sticky_path_records_nothing(env):
    repo, unit = make(env, labels="security-sensitive")
    s = {"tickets": {}, "index": {}}
    d, _new = approval.evaluate(DB, unit, s)
    assert d.human
    del s["tickets"][key(DB, unit.id)]["policy_labels_seen"]
    assert approval.evaluate(DB, unit, s, sticky=True) == (d, False)
    assert seen_of(s, unit) is None
    # same fingerprint shortcut as well
    assert approval.evaluate(DB, unit, s) == (d, False)
    assert seen_of(s, unit) is None


def test_inputs_error_records_nothing(env):
    repo, unit = make(env, labels="security-sensitive")
    gone = Unit(DB, unit.id, "ticket", "feature/nope", unit.tickets)
    s = {"tickets": {}, "index": {}}
    d, _new = approval.evaluate(DB, gone, s)
    assert d.error is not None
    assert seen_of(s, gone) is None
