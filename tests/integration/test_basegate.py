"""The base gate (ADR-0175 Decisions 3 and 4) on a temporary git repo with real gate commands.

The tracker calls of the bug are replaced by recorders; the merges, the worktree, the gate run
and the journal are real.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import basegate, gitops
from beads_orch.app.gitops import C
from beads_orch.platform import journal
from beads_orch.store.state import _State, load_state
from beads_orch.store.tickets import tickets
from tests.integration.test_gate_scope import env, g, merge_ticket, ran  # noqa: F401

pytestmark = pytest.mark.component("change")


@pytest.fixture
def bg(env, tmp_path, monkeypatch):  # noqa: F811
    env.monkeypatch = monkeypatch
    env.s = _State(env.s)  # a real copy: save_state refreshes its base like a merge job's
    env.s._base = {}
    (tmp_path / "data").mkdir(exist_ok=True)
    monkeypatch.setattr(C, "general", {"journal": True}, raising=False)
    env.cmds["standalone_test_command"] = f"echo standalone >> {env.marker}"
    env.cmds["base_gate_every"] = 2
    env.cmds["test_command"] = f"pwd >> {env.marker}; echo full >> {env.marker}"
    env.logs = []
    env.open = []
    env.bugs = []
    monkeypatch.setattr(basegate, "log", env.logs.append)
    monkeypatch.setattr(basegate, "base_of", lambda db: "develop")
    monkeypatch.setattr(basegate, "open_issues", lambda db: env.open)
    monkeypatch.setattr(basegate, "has_label", lambda db, x, lb: lb in x["labels"])

    def create(db, key, title, desc, lbls, prio=2, **kw):
        env.bugs.append((title, desc, lbls, prio, kw))
        return "bug-1"

    monkeypatch.setattr(basegate, "ensure_ticket", create)
    return env


def standalone_merges(e, n=2):
    for tid in ("t2", "t3")[:n]:
        if tid == "t3":
            g(e.repo, "checkout", "-q", "-b", "feature/t3", "develop")
            (e.repo / "t3.py").write_text("ticket\n")
            g(e.repo, "add", "t3.py")
            g(e.repo, "commit", "-qm", "t3")
            g(e.repo, "checkout", "-q", "human")
            tickets(e.s).put(tickets(e.s).ticket("db", "t3").evolve(branch="feature/t3"))
        merge_ticket(e, tid, "develop")


def refs(e):
    return g(e.repo, "for-each-ref", "--format=%(refname) %(objectname)")


def count(e):
    return load_state().get("base_gate", {}).get("db", {}).get("count")


@pytest.mark.req("REQ-749")
def test_req749_standalone_merges_start_the_base_gate_in_a_removed_detached_worktree(bg):
    g(bg.repo, "tag", "v0.0.1")
    standalone_merges(bg)
    assert count(bg) == 2 and ran(bg) == ["standalone", "standalone"]
    before = refs(bg)
    basegate.run_due()
    out = ran(bg)
    assert out[-1] == "full" and out[-2] != str(bg.repo)
    assert not Path(out[-2]).exists()
    assert "worktree " + out[-2] not in g(bg.repo, "worktree", "list", "--porcelain")
    lines = [x for x in journal.read() if x["type"] == "gate" and x["stage"] == "base"]
    assert [(x["ticket"], x["scope"]) for x in lines] == [("base:db", "full")]
    assert before == refs(bg) and count(bg) == 0  # moves no branch, no tag


@pytest.mark.req("REQ-749")
def test_req749_a_change_merge_full_gate_resets_the_count(bg):
    now = g(bg.repo, "rev-parse", "develop")
    basegate._atomic(lambda d: [basegate.count(d, "db", f"a{i}", now) for i in range(7)] and None)
    merge_ticket(bg, "t1", "feature/x")
    assert gitops.do_merge("db", "epic", bg.s) == (True, "", "")
    e = load_state()["base_gate"]["db"]
    assert e["count"] == 0 and e["since"] == []


@pytest.mark.req("REQ-749")
def test_req749_a_merge_landing_after_the_tested_commit_stays_counted(bg):
    now = g(bg.repo, "rev-parse", "develop")
    basegate._atomic(lambda d: basegate.count(d, "db", "a", now))
    g(bg.repo, "checkout", "-q", "-b", "later", "develop")
    (bg.repo / "later.py").write_text("later\n")
    g(bg.repo, "add", "later.py")
    g(bg.repo, "commit", "-qm", "later")  # a merge the tested commit does not contain
    sha = g(bg.repo, "rev-parse", "HEAD")
    g(bg.repo, "checkout", "-q", "human")
    basegate._atomic(lambda d: basegate.count(d, "db", "late", sha))
    merge_ticket(bg, "t1", "feature/x")
    assert gitops.do_merge("db", "epic", bg.s) == (True, "", "")
    e = load_state()["base_gate"]["db"]
    assert e["since"] == ["late"] and e["count"] == 1


@pytest.mark.req("REQ-750")
def test_req750_failure_files_one_p1_bug_and_resets_the_count(bg):
    bg.cmds["test_command"] = "echo 'FAILED tests/unit/test_a.py::test_x - boom'; exit 1"
    standalone_merges(bg)
    basegate.run_due()
    [(title, desc, labels, prio, kw)] = bg.bugs
    sha = g(bg.repo, "rev-parse", "develop")
    assert title == f"Full gate fails on develop at {sha[:12]}"
    assert (labels, prio, kw) == (["base-gate"], 1, {"itype": "bug"})
    assert sha in desc and "tests/unit/test_a.py::test_x" in desc
    assert '"t2"' in desc and '"t3"' in desc
    assert count(bg) == 0
    basegate.run_due()  # nothing is due any more
    assert len(bg.bugs) == 1


@pytest.mark.req("REQ-750")
def test_req750_an_open_base_gate_issue_files_no_second_bug(bg):
    bg.cmds["test_command"] = "exit 1"
    bg.open = [{"id": "open-7", "labels": ["base-gate"]}]
    standalone_merges(bg)
    basegate.run_due()
    assert bg.bugs == [] and "base gate failed again; open bug open-7" in bg.logs


@pytest.mark.req("REQ-750")
def test_req750_an_env_outcome_files_nothing(bg):
    standalone_merges(bg)
    bg.cmds["gate_setup"] = "false"
    basegate.run_due()
    assert bg.bugs == [] and any("(env)" in x for x in bg.logs) and count(bg) == 0


@pytest.mark.req("REQ-750")
def test_req750_an_error_of_the_base_gate_is_logged_and_the_merges_go_on(bg, monkeypatch):
    standalone_merges(bg)

    def boom(db):
        raise RuntimeError("no worktree")

    monkeypatch.setattr(basegate, "vcs", boom)
    basegate.run_due()  # does not raise
    assert any("base gate error: RuntimeError" in x for x in bg.logs)
    g(bg.repo, "checkout", "-q", "-b", "feature/t4", "develop")
    (bg.repo / "t4.py").write_text("x\n")
    g(bg.repo, "add", "t4.py")
    g(bg.repo, "commit", "-qm", "t4")
    g(bg.repo, "checkout", "-q", "human")
    tickets(bg.s).put(tickets(bg.s).ticket("db", "t4").evolve(branch="feature/t4"))
    merge_ticket(bg, "t4", "develop")
    assert count(bg) == 3


@pytest.mark.req("REQ-749")
def test_req749_a_merge_during_the_running_gate_stays_counted(bg):
    standalone_merges(bg)
    bg.cmds["test_command"] = "true"
    real = basegate._gate

    def gate_and_merge(db, path, since):
        basegate.count_saved(db, "t9", "f" * 40)  # a standalone merge lands while the gate runs
        return real(db, path, since)

    bg.monkeypatch.setattr(basegate, "_gate", gate_and_merge)
    basegate.run_due()
    e = load_state()["base_gate"]["db"]
    assert (e["count"], e["since"]) == (1, ["t9"])


@pytest.mark.req("REQ-749")
def test_req749_concurrent_updates_of_different_repos_both_survive(bg):
    bg.monkeypatch.setattr(C, "repos", {"db": bg.cmds, "other": bg.cmds}, raising=False)
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as pool:
        list(
            pool.map(lambda i: basegate.count_saved("db" if i % 2 else "other", f"t{i}"), range(20))
        )
    sec = load_state()["base_gate"]
    assert (sec["db"]["count"], sec["other"]["count"]) == (10, 10)


@pytest.mark.req("REQ-750")
def test_req750_a_failed_filing_is_kept_and_retried_without_a_second_gate(bg):
    bg.cmds["test_command"] = "echo 'FAILED tests/unit/test_a.py::test_x - boom'; exit 1"
    standalone_merges(bg)
    fail = [True]
    real = basegate.ensure_ticket

    def flaky(*a, **kw):
        if fail.pop() if fail else False:
            raise RuntimeError("tracker down")
        return real(*a, **kw)

    bg.monkeypatch.setattr(basegate, "ensure_ticket", flaky)
    basegate.run_due()
    assert bg.bugs == [] and count(bg) == 0
    assert any("base gate error: RuntimeError" in x for x in bg.logs)
    assert basegate.due_dbs() == ["db"]  # the filing is still due
    basegate.run_due()
    [(title, desc, *_)] = bg.bugs
    assert "tests/unit/test_a.py::test_x" in desc and '"t2"' in desc and '"t3"' in desc
    assert basegate.due_dbs() == []


@pytest.mark.req("REQ-750")
def test_req750_the_bug_names_tests_only_the_first_run_reported(bg):
    m = bg.repo.parent / "first.flag"
    bg.cmds["test_command"] = (
        f"if [ ! -e {m} ]; then touch {m}; echo 'FAILED tests/unit/test_a.py::test_x - b'; fi; "
        "exit 1"
    )
    bg.cmds["gate_rerun"] = "echo rerun broke; exit 1"
    standalone_merges(bg)
    basegate.run_due()
    [(_, desc, *_)] = bg.bugs
    assert "tests/unit/test_a.py::test_x" in desc


@pytest.mark.req("REQ-749")
def test_req749_the_changed_baseline_is_the_last_commit_even_after_a_failure(bg):
    bg.cmds["test_command"] = "exit 1"
    standalone_merges(bg)
    basegate.run_due()
    first = g(bg.repo, "rev-parse", "develop")
    seen = []
    real = basegate._gate
    bg.monkeypatch.setattr(
        basegate, "_gate", lambda db, path, since: (seen.append(since), real(db, path, since))[1]
    )
    for n in (4, 5):
        g(bg.repo, "checkout", "-q", "-b", f"feature/t{n}", "develop")
        (bg.repo / f"t{n}.py").write_text("x\n")
        g(bg.repo, "add", ".")
        g(bg.repo, "commit", "-qm", f"t{n}")
        g(bg.repo, "checkout", "-q", "human")
        tickets(bg.s).put(tickets(bg.s).ticket("db", f"t{n}").evolve(branch=f"feature/t{n}"))
        merge_ticket(bg, f"t{n}", "develop")
    basegate.run_due()
    assert seen == [first]


def _run_with_last(bg, commit):
    """One `_run_one` with `commit` as the stored baseline: (changed_base, changed paths)."""
    seen = []
    real = gate_adapter.gate_files

    def spy(*a, **kw):
        f = real(*a, **kw)
        data = Path(f.changed).read_bytes() if f.changed else b""
        seen.append((kw["changed_base"], data))
        return f

    bg.monkeypatch.setattr(gate_adapter, "gate_files", spy)
    state = {"base_gate": {"db": {"last": {"commit": commit}}}}
    basegate._run_one(state, "db")
    return seen


@pytest.mark.req("REQ-170")
def test_req170_a_stored_baseline_that_is_no_object_id_is_not_used_as_a_git_argument(bg):
    [(base, data)] = _run_with_last(bg, "--output=pwned")
    assert base is None and data == b"*\0"  # as for a first run
    assert not list(bg.repo.rglob("pwned*"))
    assert [x for x in bg.logs if "not an object id" in x and "--output" not in x]


@pytest.mark.req("REQ-170")
def test_req170_a_valid_stored_baseline_gives_the_changed_paths_file(bg):
    old = g(bg.repo, "rev-parse", "develop")
    g(bg.repo, "checkout", "-q", "develop")
    (bg.repo / "newfile.py").write_text("x\n")
    g(bg.repo, "add", "newfile.py")
    g(bg.repo, "commit", "-qm", "later")
    g(bg.repo, "checkout", "-q", "human")
    assert len(old) == 40
    assert _run_with_last(bg, old) == [(old, b"newfile.py\0")]


@pytest.mark.req("REQ-170")
def test_req170_a_64_hex_object_id_is_accepted(bg):
    oid = "a" * 64
    [(base, _)] = _run_with_last(bg, oid)
    assert base == oid


HOSTILE_BASE = "feat/$(touch${IFS}pwned);`touch${IFS}pwned2`"


def remotes_and_tags(e):
    cfg = subprocess.run(
        ["git", "config", "--get-regexp", "^remote\\."], cwd=e.repo, capture_output=True, text=True
    )
    return g(e.repo, "remote"), g(e.repo, "tag"), cfg.stdout


@pytest.mark.req("REQ-750")
def test_req750_hostile_base_and_ticket_ids_reach_only_one_argument(bg, monkeypatch, tmp_path):
    from beads_orch.adapters.beads import bd as beads_bd
    from beads_orch.platform import util

    g(bg.repo, "branch", HOSTILE_BASE, "develop")
    standalone_merges(bg)
    hostile_id = "t9; touch pwned $(touch pwned)"
    basegate._atomic(lambda d: basegate.count(d, "db", hostile_id, "f" * 40))
    bg.cmds["test_command"] = "echo 'FAILED tests/unit/test_a.py::test_x'; exit 1"
    monkeypatch.setattr(basegate, "base_of", lambda db: HOSTILE_BASE)
    # the real ticket-creation adapter; only its process boundary (bd) is an offline recorder
    monkeypatch.setattr(basegate, "ensure_ticket", beads_bd.ensure_ticket)
    bd_calls = []

    def fake_bd(db, *args, js=False, check=True, fresh=False):
        bd_calls.append(list(args))
        return {"id": "bug-9"} if args and args[0] == "create" else []

    monkeypatch.setattr(beads_bd, "bd", fake_bd)
    calls = []
    real = util.sh

    def spy(cmd, *a, **k):
        calls.append(list(cmd))
        return real(cmd, *a, **k)

    monkeypatch.setattr(util, "sh", spy)
    basegate.run_due()
    [create] = [a for a in bd_calls if a[0] == "create"]
    title, desc = create[1], create[create.index("-d") + 1]
    assert title == f"Full gate fails on {HOSTILE_BASE} at {title.rsplit(' ', 1)[1]}"
    assert create.count(title) == 1 and create.count(desc) == 1  # one argument each
    assert HOSTILE_BASE in desc and hostile_id not in desc  # REQ-95 (k): not a valid id
    assert not any(hostile_id in x for x in create)
    assert not any(hostile_id in x for a in bd_calls if a is not create for x in a)
    shell = list(C.gate_shell)
    for argv in calls:  # never split or run through the gate shell
        assert not any(hostile_id in part for part in argv)
        if argv[: len(shell)] == shell:
            assert not any("touch" in part for part in argv[len(shell) :])
    assert any(HOSTILE_BASE in part for argv in calls for part in argv)
    assert not list(tmp_path.glob("**/pwned*")) and not (Path.cwd() / "pwned").exists()


@pytest.mark.req("REQ-750")
def test_req750_a_timeout_files_a_bug_and_resets_the_count(bg):
    bg.cmds["test_command"] = "echo 'FAILED tests/unit/test_a.py::test_x'; sleep 30"
    bg.cmds["gate_rerun"] = "exit 1"
    C.general["timeout_s"] = 1
    standalone_merges(bg)
    basegate.run_due()
    [(title, desc, labels, prio, kw)] = bg.bugs
    assert (labels, prio) == (["base-gate"], 1) and count(bg) == 0


def _raising_gate(bg, seen):
    def boom(db, path, since):
        seen.append(path)
        raise RuntimeError("gate blew up")

    bg.monkeypatch.setattr(basegate, "_gate", boom)


@pytest.mark.req("REQ-750")
def test_req750_the_worktree_is_removed_when_the_gate_raises(bg):
    standalone_merges(bg)
    seen = []
    _raising_gate(bg, seen)
    basegate.run_due()  # does not raise
    [path] = seen
    assert not Path(path).exists()
    assert "worktree " + str(path) not in g(bg.repo, "worktree", "list", "--porcelain")
    assert bg.bugs == [] and any("base gate error: RuntimeError" in x for x in bg.logs)


@pytest.mark.req("REQ-750")
@pytest.mark.parametrize("outcome", ["pass", "fail", "env", "raise"])
def test_req750_no_ref_tag_or_remote_changes_in_any_outcome(bg, outcome):
    g(bg.repo, "tag", "v0.0.1")
    standalone_merges(bg)
    if outcome == "fail":
        bg.cmds["test_command"] = "exit 1"
    elif outcome == "env":
        bg.cmds["gate_setup"] = "false"
    elif outcome == "raise":
        _raising_gate(bg, [])
    before, others = refs(bg), remotes_and_tags(bg)
    basegate.run_due()
    assert refs(bg) == before and remotes_and_tags(bg) == others
    assert g(bg.repo, "status", "--porcelain") == ""


@pytest.mark.req("REQ-749")
def test_req749_a_rewritten_base_runs_one_gate_and_drops_its_counted_merges(bg):
    g(bg.repo, "checkout", "-q", "develop")
    before = g(bg.repo, "rev-parse", "develop")
    g(bg.repo, "checkout", "-q", "human")
    standalone_merges(bg)
    g(bg.repo, "checkout", "-q", "develop")
    g(bg.repo, "reset", "--hard", before)  # a human rewinds the base: the merges are gone from it
    g(bg.repo, "checkout", "-q", "human")
    assert count(bg) == 2
    basegate.run_due()
    assert count(bg) == 0
    basegate.run_due()  # not due any more: no second gate
    assert bg.marker.read_text().splitlines().count("full") == 1


@pytest.mark.req("REQ-749")
def test_req749_a_malformed_counter_section_is_cleared_by_one_base_gate(bg):
    basegate._atomic(
        lambda d: d.setdefault("base_gate", {}).update(
            {"db": {"count": 2, "since": ["t2", "t3"], "commits": ["f" * 40]}}
        )
    )
    basegate.run_due()
    assert count(bg) == 0 and load_state()["base_gate"]["db"]["since"] == []
    assert bg.marker.read_text().splitlines().count("full") == 1
