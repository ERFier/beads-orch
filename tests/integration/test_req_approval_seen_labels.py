"""REQ-131 (c): sticky policy labels (`policy_labels_seen`) on temporary repos with the fake bd."""

from __future__ import annotations

import copy
import subprocess

import pytest

from beads_orch.app import approval
from beads_orch.app.approval import Unit
from beads_orch.core import approval as core_approval
from beads_orch.platform.config import C, key
from beads_orch.store.tickets import tickets

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"
SEC = "security-sensitive"


def set_seen(s, tid, value, db=DB):
    """Store `policy_labels_seen` (any value, also a malformed one) through the repository."""
    repo = tickets(s)
    rec = repo.ticket(db, tid)
    repo.put(rec.evolve(extra={**rec.extra, "policy_labels_seen": value}))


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
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    head, sep, rest = text.partition("[repos.csaf-toolkit]\n")
    toml.write_text(
        head + sep + rest.replace("require_approval = true", 'require_approval = "policy"', 1),
        encoding="utf-8",
    )
    C.load(toml)
    repo = ws.root / DB
    g(repo, "config", "commit.gpgsign", "false")
    return ws, repo


def new_ticket(ws, title, labels=""):
    return ws.bd(DB, "create", title, "-l", labels)["id"]


def state():
    return {"index": {}, "tickets": {}}


def ticket_unit(ws, repo, labels=""):
    tid = new_ticket(ws, "t", labels)
    g(repo, "branch", "feature/t", "develop")
    return tid, Unit(DB, tid, "ticket", "feature/t", (tid,))


def set_mode(value):
    C.repos[DB]["require_approval"] = value


def reload_with(ws, table):
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    if "[repos.csaf-toolkit.approval]" in text:
        text = text.partition("\n[repos.csaf-toolkit.approval]")[0] + "\n"
    toml.write_text(text + table, encoding="utf-8")
    C.__init__()
    C.load(toml)


def seen_of(s, tid):
    return s["tickets"][key(DB, tid)].get("policy_labels_seen")


def label_rules(d):
    return [r for r in d.rules if r.startswith("label:")]


MALFORMED = ["security-sensitive", ["security-sensitive", 1], {"security-sensitive": True}, None]


@pytest.mark.req("REQ-131")
@pytest.mark.parametrize("bad", MALFORMED, ids=["str", "mixed-list", "dict", "none"])
def test_req131_c_malformed_seen_reads_empty(bad):
    assert core_approval._seen({"policy_labels_seen": bad}) == frozenset()
    assert core_approval._seen("not a dict") == frozenset()
    assert core_approval._seen(None) == frozenset()


@pytest.mark.req("REQ-131")
@pytest.mark.parametrize("bad", MALFORMED, ids=["str", "mixed-list", "dict", "none"])
def test_req131_c_malformed_seen_with_label_in_beads_keeps_the_rule(env, bad):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo, SEC)
    s = state()
    set_seen(s, tid, bad)
    d, _ = approval.evaluate(DB, unit, s)
    assert d.human is True
    assert f"label:{SEC}" in d.rules and f"label:{SEC} (seen)" not in d.rules
    assert seen_of(s, tid) == [SEC]


@pytest.mark.req("REQ-131")
@pytest.mark.parametrize("bad", MALFORMED, ids=["str", "mixed-list", "dict", "none"])
def test_req131_c_malformed_seen_without_label_gives_no_label_rule(env, bad):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo)
    s = state()
    set_seen(s, tid, bad)
    d, _ = approval.evaluate(DB, unit, s)
    assert label_rules(d) == []
    assert approval.note_seen(s, DB, tid, [SEC]) is True
    assert seen_of(s, tid) == [SEC]


@pytest.mark.req("REQ-131")
@pytest.mark.parametrize("bad", MALFORMED, ids=["str", "mixed-list", "dict", "none"])
def test_req131_c_note_seen_replaces_a_malformed_value_with_a_sorted_list(env, bad):
    s = state()
    set_seen(s, "x-1", bad)
    assert approval.note_seen(s, DB, "x-1", [SEC]) is True
    assert seen_of(s, "x-1") == [SEC]


@pytest.mark.req("REQ-131")
@pytest.mark.parametrize("mode", [True, False])
def test_req131_c_bool_modes_write_nothing(env, mode):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo, SEC)
    set_mode(mode)
    s = state()
    before = copy.deepcopy(s)
    assert approval.note_seen(s, DB, tid, [SEC]) is False
    assert approval.evaluate(DB, unit, s) == (None, False)
    assert s == before
    assert not [e for e in s["tickets"].values() if "policy_labels_seen" in e]
    other = new_ticket(ws, "other", SEC)
    assert approval.note_seen(s, DB, other, [SEC]) is False
    assert s == before


@pytest.mark.req("REQ-131")
def test_req131_c_unconfigured_name_matches_nothing_and_is_never_written(env):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo, "bogus")
    s = state()
    set_seen(s, tid, ["bogus"])
    d, _ = approval.evaluate(DB, unit, s)
    assert label_rules(d) == [] and d.human is False
    assert approval.note_seen(s, DB, tid, ["bogus", "other"]) is False
    assert seen_of(s, tid) == ["bogus"]  # kept as found, never added by note_seen
    s2 = state()
    assert approval.note_seen(s2, DB, "x-2", ["bogus"]) is False
    assert s2 == state()
    assert not [e for e in s2["tickets"].values() if "bogus" in (e.get("policy_labels_seen") or [])]


@pytest.mark.req("REQ-131")
def test_req131_c_note_seen_never_removes_a_stored_name(env):
    ws, repo = env
    reload_with(
        ws, '\n[repos.csaf-toolkit.approval]\nlabels = ["needs-security", "security-sensitive"]\n'
    )
    s = state()
    set_seen(s, "x-3", ["needs-security", SEC])
    assert approval.note_seen(s, DB, "x-3", [SEC]) is False
    assert seen_of(s, "x-3") == ["needs-security", SEC]
    assert approval.note_seen(s, DB, "x-3", []) is False
    assert seen_of(s, "x-3") == ["needs-security", SEC]


@pytest.mark.req("REQ-131")
def test_req131_c_removing_a_configured_name_stops_its_record_counting(env):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo)
    s = state()
    set_seen(s, tid, [SEC])
    d, _ = approval.evaluate(DB, unit, s)
    assert f"label:{SEC} (seen)" in d.rules
    reload_with(ws, '\n[repos.csaf-toolkit.approval]\nlabels = ["other-name"]\n')
    d, _ = approval.evaluate(DB, unit, s)
    assert label_rules(d) == []
    assert seen_of(s, tid) == [SEC]  # the record is kept
    reload_with(ws, '\n[repos.csaf-toolkit.approval]\nlabels = ["security-sensitive"]\n')
    d, _ = approval.evaluate(DB, unit, s)
    assert f"label:{SEC} (seen)" in d.rules and d.human is True


@pytest.mark.req("REQ-131")
def test_req131_c_seen_list_added_to_a_stored_automatic_decision_makes_it_human(env):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo)
    s = state()
    d, new = approval.evaluate(DB, unit, s)
    assert d.human is False and new is True
    entry = s["tickets"][key(DB, tid)]
    assert entry["approval"]["human"] is False
    entry["policy_labels_seen"] = [SEC]  # tip and config unchanged
    d, new = approval.evaluate(DB, unit, s)
    assert d.human is True and f"label:{SEC} (seen)" in d.rules and new is True
    assert s["tickets"][key(DB, tid)]["approval"]["human"] is True


@pytest.mark.req("REQ-131")
def test_req131_c_inputs_does_not_write_state(env):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo, SEC)
    s = state()
    set_seen(s, tid, ["needs-x"])
    before = copy.deepcopy(s)
    got = approval.inputs(DB, unit, s)
    assert SEC in got.labels and got.observed == ((tid, (SEC,)),)
    assert s == before
    empty = state()
    approval.inputs(DB, unit, empty)
    assert empty == state()


@pytest.mark.req("REQ-131")
def test_req131_c_sticky_shortcut_records_nothing(env):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo, SEC)
    s = state()
    d, _ = approval.evaluate(DB, unit, s)
    assert d.human is True
    set_seen(s, tid, [])
    before = copy.deepcopy(s)
    d, new = approval.evaluate(DB, unit, s, sticky=True)
    assert d.human is True and new is False
    assert s == before and seen_of(s, tid) == []


@pytest.mark.req("REQ-131")
def test_req131_c_same_fingerprint_shortcut_records_nothing(env):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo, SEC)
    s = state()
    approval.evaluate(DB, unit, s)
    s["tickets"][key(DB, tid)]["policy_labels_seen"] = []
    before = copy.deepcopy(s)
    d, new = approval.evaluate(DB, unit, s)
    assert d.human is True and new is False
    assert s == before


@pytest.mark.req("REQ-131")
def test_req131_c_inputs_error_path_records_nothing(env):
    ws, repo = env
    tid, unit = ticket_unit(ws, repo, SEC)
    s = state()
    set_seen(s, tid, [])
    g(repo, "branch", "-D", "feature/t")
    d, _ = approval.evaluate(DB, unit, s)
    assert d.human is True and d.rules == ("inputs-unavailable:branch feature/t not found",)
    assert seen_of(s, tid) == []


@pytest.mark.req("REQ-131")
def test_req131_c_closed_member_seen_record_counts_for_the_change(env):
    ws, repo = env
    epic = new_ticket(ws, "epic")
    t1 = new_ticket(ws, "t1")
    t2 = new_ticket(ws, "t2")
    ws.bd(DB, "close", t1)
    g(repo, "branch", "change/e", "develop")
    unit = Unit(DB, epic, "change", "change/e", (epic, t1, t2))
    s = state()
    set_seen(s, t1, [SEC])
    d, _ = approval.evaluate(DB, unit, s)
    assert d.human is True and f"label:{SEC} (seen)" in d.rules


@pytest.mark.req("REQ-131")
def test_req131_c_evaluate_records_labels_of_every_member_including_closed(env):
    ws, repo = env
    epic = new_ticket(ws, "epic")
    t1 = new_ticket(ws, "t1", SEC)
    t2 = new_ticket(ws, "t2", f"{SEC},zzz")
    t3 = new_ticket(ws, "t3")
    ws.bd(DB, "close", t1)
    g(repo, "branch", "change/e", "develop")
    unit = Unit(DB, epic, "change", "change/e", (epic, t1, t2, t3))
    s = state()
    approval.evaluate(DB, unit, s)
    assert seen_of(s, t1) == [SEC] and seen_of(s, t2) == [SEC]
    assert "policy_labels_seen" not in s["tickets"].get(key(DB, t3), {})
    assert "policy_labels_seen" not in s["tickets"].get(key(DB, epic), {})
