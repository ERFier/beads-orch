"""approval.inputs, policy and mode on temporary git repos with the fake bd (ADR-0024)."""

from __future__ import annotations

import copy
import subprocess

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import approval
from beads_orch.app.approval import Unit
from beads_orch.core.approval import FileStat, InputsError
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


def new_ticket(ws, title, labels=""):
    return ws.bd(DB, "create", title, "-l", labels)["id"]


def test_ticket_branch_files_and_labels(env):
    ws, repo = env
    tid = new_ticket(ws, "t", "security-sensitive,x")
    g(repo, "checkout", "-q", "-b", "feature/t")
    commit(repo, "README.md", "".join(f"l{i}\n" for i in range(12)))
    commit(repo, "src/x.py", "x = 1\n")
    unit = Unit(DB, tid, "ticket", "feature/t", (tid,))
    got = approval.inputs(DB, unit, {})
    assert got.tip == g(repo, "rev-parse", "feature/t")
    assert got.merge_base == g(repo, "rev-parse", "develop")
    assert got.files == (FileStat("README.md", 12, False), FileStat("src/x.py", 1, False))
    assert got.labels == {"security-sensitive", "x"}
    assert (got.review_rounds, got.sendbacks, got.flaky) == (0, 0, False)


def test_integration_branch_union_and_base_not_in_diff(env):
    ws, repo = env
    g(repo, "checkout", "-q", "-b", "change/e", "develop")
    for n in "abc":
        g(repo, "checkout", "-q", "-b", f"feature/{n}", "change/e")
        commit(repo, f"{n}.py", "1\n")
        g(repo, "checkout", "-q", "change/e")
        g(repo, "merge", "-q", "--no-ff", "-m", f"merge {n}", f"feature/{n}")
    g(repo, "checkout", "-q", "develop")
    commit(repo, "base.txt", "b\n")
    g(repo, "checkout", "-q", "change/e")
    g(repo, "merge", "-q", "--no-ff", "-m", "sync", "develop")
    epic = new_ticket(ws, "epic")
    unit = Unit(DB, epic, "change", "change/e", (epic,))
    got = approval.inputs(DB, unit, {})
    assert [f.path for f in got.files] == ["a.py", "b.py", "c.py"]


def test_change_labels_and_counters(env):
    ws, repo = env
    epic = new_ticket(ws, "epic", "e")
    t1 = new_ticket(ws, "t1", "a")
    t2 = new_ticket(ws, "t2", "b,a")
    other = new_ticket(ws, "other", "zzz")
    ws.bd(DB, "close", t1)
    g(repo, "branch", "change/e", "develop")
    unit = Unit(DB, epic, "change", "change/e", (epic, t1, t2))
    s = {
        "tickets": {
            key(DB, t1): {"review_rounds": 2, "sendbacks": 1, "flaky_gates": 1},
            key(DB, t2): {"review_rounds": 3, "sendbacks": True},
            key(DB, epic): "not a dict",
            key(DB, other): {"review_rounds": 50},
        }
    }
    got = approval.inputs(DB, unit, s)
    assert got.labels == {"e", "a", "b"}
    assert (got.review_rounds, got.sendbacks, got.flaky) == (5, 1, True)
    assert got.files == ()
    assert set(s["tickets"]) == {key(DB, x) for x in (t1, t2, epic, other)}


def test_req681_conflict_and_gate_sendbacks_score_as_two(env):
    ws, repo = env
    t = new_ticket(ws, "t")
    g(repo, "branch", "feature/t", "develop")
    unit = Unit(DB, t, "ticket", "feature/t", (t,))
    s = {"tickets": {key(DB, t): {"sendbacks": 1, "conflict_sendbacks": 1}}}
    got = approval.inputs(DB, unit, s)
    assert got.sendbacks == 2
    d = approval.decide(got, approval.policy(DB))
    assert dict(d.contributions) == {"send-backs": 20}


def test_bad_counters_count_zero_and_no_entry_created(env):
    ws, repo = env
    t1 = new_ticket(ws, "t1")
    g(repo, "branch", "feature/t", "develop")
    unit = Unit(DB, t1, "ticket", "feature/t", (t1,))
    for bad in (True, -1, "2", 1.5, None):
        s = {"tickets": {key(DB, t1): {"review_rounds": bad, "sendbacks": bad, "flaky_gates": bad}}}
        got = approval.inputs(DB, unit, s)
        assert (got.review_rounds, got.sendbacks, got.flaky) == (0, 0, False)
    for s in ({}, {"tickets": []}):
        approval.inputs(DB, unit, s)
        assert s in ({}, {"tickets": []})


def test_missing_branch(env):
    ws, repo = env
    t1 = new_ticket(ws, "t1")
    unit = Unit(DB, t1, "ticket", "feature/nope", (t1,))
    with pytest.raises(InputsError, match="^branch feature/nope not found$"):
        approval.inputs(DB, unit, {})


def test_missing_base_is_merge_base_failure(env):
    ws, repo = env
    t1 = new_ticket(ws, "t1")
    g(repo, "branch", "feature/t", "develop")
    g(repo, "branch", "-m", "develop", "elsewhere")
    unit = Unit(DB, t1, "ticket", "feature/t", (t1,))
    with pytest.raises(InputsError, match="^git merge-base failed$"):
        approval.inputs(DB, unit, {})


def test_bd_failure(env, monkeypatch):
    ws, repo = env
    t1 = new_ticket(ws, "t1")
    g(repo, "branch", "feature/t", "develop")
    monkeypatch.setenv("FAKE_BD_FAIL", "show")
    unit = Unit(DB, t1, "ticket", "feature/t", (t1,))
    with pytest.raises(InputsError, match="^bd failed$"):
        approval.inputs(DB, unit, {})
    monkeypatch.setenv("FAKE_BD_FAIL", "list")
    unit = Unit(DB, t1, "change", "feature/t", (t1,))
    with pytest.raises(InputsError, match="^bd failed$"):
        approval.inputs(DB, unit, {})


def test_git_failures_become_inputs_errors(env, monkeypatch):
    ws, repo = env
    t1 = new_ticket(ws, "t1")
    g(repo, "branch", "feature/t", "develop")
    unit = Unit(DB, t1, "ticket", "feature/t", (t1,))
    real = approval.git

    def failing(word, exc):
        def fake(*args, **kw):
            if args[0] == word:
                raise exc
            return real(*args, **kw)

        return fake

    monkeypatch.setattr(approval, "git", failing("diff", subprocess.TimeoutExpired("git", 60)))
    with pytest.raises(InputsError, match="^git diff failed$"):
        approval.inputs(DB, unit, {})
    monkeypatch.setattr(approval, "git", failing("rev-parse", OSError("boom")))
    with pytest.raises(InputsError, match="^branch feature/t not found$"):
        approval.inputs(DB, unit, {})


def test_git_calls_are_fixed_argument_lists(env, monkeypatch):
    ws, repo = env
    t1 = new_ticket(ws, "t1")
    g(repo, "branch", "feature/t", "develop")
    calls = []
    real = approval.git

    def spy(*args, **kw):
        calls.append((args, kw))
        return real(*args, **kw)

    monkeypatch.setattr(approval, "git", spy)
    approval.inputs(DB, Unit(DB, t1, "ticket", "feature/t", (t1,)), {})
    tip = g(repo, "rev-parse", "feature/t")
    base = g(repo, "rev-parse", "develop")
    assert [a for a, _ in calls] == [
        ("rev-parse", "--verify", "refs/heads/feature/t^{commit}"),
        ("merge-base", "refs/heads/develop", tip),
        ("diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", base, tip),
    ]
    assert all(kw["timeout"] == 60 and kw["cwd"] == repo for _, kw in calls)


def test_non_hex_output_is_rejected(env, monkeypatch):
    ws, repo = env
    t1 = new_ticket(ws, "t1")
    g(repo, "branch", "feature/t", "develop")
    unit = Unit(DB, t1, "ticket", "feature/t", (t1,))
    real = approval.git

    def fake(*args, **kw):
        r = real(*args, **kw)
        if args[0] == "merge-base":
            r.stdout = "not-hex\n"
        return r

    monkeypatch.setattr(approval, "git", fake)
    with pytest.raises(InputsError, match="^git merge-base failed$"):
        approval.inputs(DB, unit, {})

    def fake_tip(*args, **kw):
        r = real(*args, **kw)
        if args[0] == "rev-parse":
            r.stdout = ""
        return r

    monkeypatch.setattr(approval, "git", fake_tip)
    with pytest.raises(InputsError, match="^branch feature/t not found$"):
        approval.inputs(DB, unit, {})


def test_policy_defaults_and_config_files(env):
    ws, repo = env
    p = approval.policy(DB)
    assert (p.threshold, p.labels, p.paths, p.max_diff_lines) == (
        40,
        ("security-sensitive",),
        (),
        400,
    )
    assert p.config_files == ("orch.toml",)
    assert approval.mode(DB) is C.repos[DB].get("require_approval", True)
    C.path = repo / "cfg" / "orch.toml"
    assert approval.policy(DB).config_files == ("orch.toml", "cfg/orch.toml")
    C.path = repo / "orch.toml"
    assert approval.policy(DB).config_files == ("orch.toml",)


def test_policy_contract_dirs_and_overrides(env):
    ws, repo = env
    C.repos[DB]["adr_dir"] = "./docs/adr/"
    C.repos[DB]["schemas_dir"] = "schemas"
    C.repos[DB]["security_dir"] = ""
    C.repos[DB]["approval"] = {"threshold": 10, "paths": ["a/*"], "labels": []}
    p = approval.policy(DB)
    assert p.contract_dirs == (("adr-dir", "docs/adr"), ("schemas-dir", "schemas"))
    assert (p.threshold, p.paths, p.labels) == (10, ("a/*",), ())


def test_mode_values(env):
    C.repos[DB]["require_approval"] = "policy"
    assert approval.mode(DB) == "policy"
    del C.repos[DB]["require_approval"]
    assert approval.mode(DB) is True


def test_bd_returning_nothing_or_odd_rows_is_bd_failed(env, monkeypatch):
    ws, repo = env
    t1 = new_ticket(ws, "t1")
    g(repo, "branch", "feature/t", "develop")
    ticket = Unit(DB, t1, "ticket", "feature/t", (t1,))
    change = Unit(DB, t1, "change", "feature/t", (t1,))
    for shown in (None, [], "x"):
        monkeypatch.setattr(beads, "bd", lambda db, *a, _s=shown, **kw: _s)
        with pytest.raises(InputsError, match="^bd failed$"):
            approval.inputs(DB, ticket, {})
    monkeypatch.setattr(approval, "all_issues", lambda db: [{"id": "other", "labels": []}])
    with pytest.raises(InputsError, match="^bd failed$"):
        approval.inputs(DB, change, {})


def _policy_unit(env, labels, state_entry=None):
    ws, repo = env
    C.repos[DB]["require_approval"] = "policy"
    tid = new_ticket(ws, "t", labels)
    g(repo, "branch", "feature/t", "develop")
    unit = Unit(DB, tid, "ticket", "feature/t", (tid,))
    s = {} if state_entry is None else {"tickets": {key(DB, tid): state_entry}}
    return tid, unit, s


def test_observed_from_beads_labels(env):
    tid, unit, s = _policy_unit(env, "security-sensitive,x")
    got = approval.inputs(DB, unit, s)
    assert got.labels == {"security-sensitive", "x"}
    assert got.seen_only == frozenset()
    assert got.observed == ((tid, ("security-sensitive",)),)
    assert s == {}


def test_seen_only_when_beads_lacks_the_label(env):
    tid, unit, s = _policy_unit(env, "", {"policy_labels_seen": ["security-sensitive"]})
    got = approval.inputs(DB, unit, s)
    assert "security-sensitive" in got.labels
    assert got.seen_only == {"security-sensitive"}
    assert got.observed == ()


@pytest.mark.parametrize(
    "bad",
    ["security-sensitive", ["security-sensitive", 1], {"security-sensitive": True}, None],
)
def test_malformed_seen_never_counts_fewer_labels(env, bad):
    tid, unit, s = _policy_unit(env, "security-sensitive", {"policy_labels_seen": bad})
    got = approval.inputs(DB, unit, s)
    assert "security-sensitive" in got.labels
    assert got.seen_only == frozenset()


def test_change_observed_per_ticket(env):
    ws, repo = env
    C.repos[DB]["require_approval"] = "policy"
    epic = new_ticket(ws, "epic")
    a = new_ticket(ws, "a")
    b = new_ticket(ws, "b", "security-sensitive")
    g(repo, "branch", "change/e", "develop")
    unit = Unit(DB, epic, "change", "change/e", (epic, a, b))
    s = {"tickets": {key(DB, a): {"policy_labels_seen": ["security-sensitive"]}}}
    before = copy.deepcopy(s)
    got = approval.inputs(DB, unit, s)
    assert got.observed == ((b, ("security-sensitive",)),)
    assert got.seen_only == frozenset()
    assert s == before


def test_inputs_writes_no_state(env):
    tid, unit, _ = _policy_unit(env, "security-sensitive")
    for s in ({}, {"tickets": []}, {"tickets": {}}):
        before = copy.deepcopy(s)
        approval.inputs(DB, unit, s)
        assert s == before
    s = {}
    approval.inputs(DB, unit, s)
    assert "tickets" not in s


def test_inputs_new_fields_have_defaults():
    got = approval.Inputs("t", "m", frozenset(), (), 0, 0, False)
    assert got.seen_only == frozenset()
    assert got.observed == ()
