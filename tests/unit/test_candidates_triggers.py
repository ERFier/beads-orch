"""loop._rank_triggers and its place in the loop (ADR-0025 Decision 9, REQ-145 (c))."""

from __future__ import annotations

import signal
import subprocess
from datetime import UTC, datetime

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import candidates
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import housekeeping, run
from beads_orch.core import candidates as core_candidates
from beads_orch.platform.config import C
from tests.loop_modules import patch_loop

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)


@pytest.fixture
def logs(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr("beads_orch.app.loop.order.log", out.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", out.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", out.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", out.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", out.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", out.append)
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: None)
    monkeypatch.setattr(C, "candidates", {"role": "rank", "every_h": 1}, raising=False)
    return out


@pytest.mark.parametrize("exc", [RuntimeError("boom"), ValueError("x"), KeyError("k"), OSError()])
def test_req145_c_a_due_that_raises_is_logged_and_not_propagated(monkeypatch, logs, exc):
    def due(*a, **k):
        raise exc

    monkeypatch.setattr(candidates, "due", due)
    housekeeping._rank_triggers({}, NOW)
    assert logs == [f"candidates: trigger failed: {type(exc).__name__}"]


def test_req145_c_a_failing_request_is_logged_and_the_state_is_still_saved(monkeypatch, logs):
    saved = []
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: saved.append(1))

    def request(*a, **k):
        raise OSError("bd gone")

    monkeypatch.setattr(candidates, "request", request)
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["sys"], raising=False)
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys"], raising=False)
    housekeeping._rank_triggers({}, NOW)
    assert logs == ["candidates: trigger failed: OSError"]
    assert saved == [1]


def test_req145_c_a_stop_request_skips_the_step(monkeypatch, tmp_path):
    """loop.run calls _rank_triggers only while no stop is requested."""
    import beads_orch.app.preflight as pf

    calls: list[str] = []
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "reload_if_changed", lambda: None, raising=False)
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "raw", {}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: None)
    monkeypatch.setattr(pf, "check", lambda c: None)
    monkeypatch.setattr(loop.secrets, "unresolved", lambda raw, service: [])
    monkeypatch.setattr("beads_orch.app.loop.run.write_agent_wrapper", lambda p: None)
    monkeypatch.setattr("beads_orch.app.loop.run.load_plugins", lambda: None)
    monkeypatch.setattr("beads_orch.app.loop.run.ensure_excludes", lambda: None)
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._orphaned_in_progress", lambda skip_tid=None: []
    )
    monkeypatch.setattr("beads_orch.app.loop.run._orphaned_in_progress", lambda skip_tid=None: [])
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._claimed_in_progress", lambda open_by_db=None: []
    )
    monkeypatch.setattr("beads_orch.app.loop.run._claimed_in_progress", lambda open_by_db=None: [])
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._expire_pauses", lambda s, n: None)
    monkeypatch.setattr("beads_orch.app.loop.run._expire_pauses", lambda s, n: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.pause_entries", lambda s, n: {})
    monkeypatch.setattr("beads_orch.app.loop.run.pause_entries", lambda s, n: {})
    monkeypatch.setattr("beads_orch.app.loop.merges._sync_review_requests", lambda s: False)
    monkeypatch.setattr("beads_orch.app.loop.run._sync_review_requests", lambda s: False)
    for name in ("sync_work_packages", "check_changes", "_prune_expedited"):
        patch_loop(monkeypatch, name, lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.merges._sync_review_requests", lambda s: False)
    monkeypatch.setattr("beads_orch.app.loop.run._sync_review_requests", lambda s: False)
    monkeypatch.setattr("beads_orch.app.loop.merges._merge_queues", lambda s: [])
    monkeypatch.setattr("beads_orch.app.loop.run._merge_queues", lambda s: [])
    monkeypatch.setattr("beads_orch.app.specs.sync_specs", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.notify_human_tasks", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.run.notify_human_tasks", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.order.pick_ticket", lambda *a, **k: (None,) * 4)
    monkeypatch.setattr("beads_orch.app.loop.run.pick_ticket", lambda *a, **k: (None,) * 4)
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping._rank_triggers", lambda s, now: calls.append("rank")
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run._rank_triggers", lambda s, now: calls.append("rank")
    )
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: [])

    def summarize(s, stop, halt=None, **kw):
        calls.append("summarize")
        if stop_first[0]:
            halt()

    monkeypatch.setattr("beads_orch.app.loop.housekeeping._summarize_waiting", summarize)
    monkeypatch.setattr("beads_orch.app.loop.jobs._summarize_waiting", summarize)
    old = signal.getsignal(signal.SIGINT)
    try:
        stop_first = [False]
        run.run(once=True)
        assert calls == ["summarize", "rank"]
        calls.clear()
        stop_first[0] = True
        run.run(once=True)
        assert calls == ["summarize"]
    finally:
        signal.signal(signal.SIGINT, old)


# --- REQ-552: an expedited or pinned candidate no ranking holds ---


def _cand_row(i, extra=()):
    return {
        "id": i,
        "status": "open",
        "issue_type": "task",
        "labels": ["openspec-candidate", *extra],
    }


@pytest.fixture
def unranked(monkeypatch, logs):
    monkeypatch.setattr(C, "candidates", {"role": "rank"}, raising=False)
    monkeypatch.setattr(C, "system", "sys", raising=False)
    monkeypatch.setattr(C, "roles", {"rank": {"kind": "rank"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"sys": {}}, raising=False)
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["sys"])
    rows = {"c-1": _cand_row("c-1"), "c-2": _cand_row("c-2"), "t-1": {"id": "t-1", "labels": []}}
    reads: list[str] = []
    creates: list[str] = []

    def issue(db, i):
        reads.append(i)
        return rows.get(i)

    def create(*a):
        creates.append(a[2])
        return "sys-9"

    monkeypatch.setattr("beads_orch.app.loop.order.issue", issue)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", issue)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", issue)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", issue)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", issue)
    monkeypatch.setattr(candidates, "issue", lambda db, i: None)
    monkeypatch.setattr(candidates, "bd_create", create)
    monkeypatch.setattr(beads, "open_issues", lambda db: [])
    monkeypatch.setattr(candidates, "log", lambda m: None)
    return type("U", (), {"rows": rows, "reads": reads, "creates": creates})


def _mark(i):
    return {"db": "sys", "kind": "ticket", "id": i, "since": "t"}


def _trigger(s):
    housekeeping._rank_triggers(s, NOW)
    return s.get("candidates", {})


def test_req552_expedited_candidate_not_in_the_ranking_creates_one_ticket(unranked):
    s = {"expedited": [_mark("c-1"), _mark("c-2")]}
    c = _trigger(s)
    assert len(unranked.creates) == 1
    assert "Trigger: expedited c-1, not in the ranking and 1 more" in unranked.creates[0]
    assert c["asked"] == ["c-1", "c-2"] and c["open"]["id"] == "sys-9"


def test_req552_pinned_candidate_not_in_the_ranking(unranked):
    c = _trigger({"candidates": {"pins": ["c-1"], "where": {"c-1": "sys"}}})
    assert "Trigger: pinned c-1, not in the ranking" in unranked.creates[0]
    assert c["asked"] == ["c-1"]


def test_req552_candidate_already_ranked_creates_nothing(unranked):
    batch = {"name": "b", "candidates": ["c-1"], "size": "S", "blocked_by": [], "reason": ""}
    c = _trigger({"expedited": [_mark("c-1")], "candidates": {"batches": [batch]}})
    assert unranked.creates == [] and unranked.reads == [] and not c.get("asked")


def test_req552_ranking_already_open_makes_no_second_then_asks_after_it_is_stored(
    unranked, monkeypatch
):
    open_t = {"db": "sys", "id": "sys-5", "since": "t", "trigger": "r"}
    s = {"expedited": [_mark("c-1")], "candidates": {"open": open_t}}
    monkeypatch.setattr(candidates, "issue", lambda db, i: {"status": "open"})
    c = _trigger(s)
    assert unranked.creates == [] and not c.get("asked")
    # the open ranking closed and was stored without c-1 in a batch
    monkeypatch.setattr(candidates, "issue", lambda db, i: {"status": "closed"})
    c = _trigger(s)
    assert len(unranked.creates) == 1 and c["asked"] == ["c-1"]


def test_req552_an_id_is_asked_at_most_once(unranked):
    s = {"expedited": [_mark("c-1")]}
    _trigger(s)
    s["candidates"]["open"] = None
    _trigger(s)
    assert len(unranked.creates) == 1


def test_req552_mark_on_an_ordinary_ticket_enters_asked_without_a_ticket(unranked):
    s = {"expedited": [_mark("t-1")]}
    c = _trigger(s)
    assert unranked.creates == [] and c["asked"] == ["t-1"]
    _trigger(s)
    assert unranked.reads == ["t-1"]


def test_req552_no_rank_role_creates_nothing_and_leaves_asked(unranked, monkeypatch):
    monkeypatch.setattr(C, "roles", {}, raising=False)
    c = _trigger({"expedited": [_mark("c-1")]})
    assert unranked.creates == [] and unranked.reads == [] and not c.get("asked")


def test_req552_expedite_without_other_triggers(unranked):
    assert C.candidates == {"role": "rank"}  # on_change_merged false, every_h unset
    s = {"expedited": [_mark("c-1")], "candidates": {"at": "2026-10-19T11:59:00Z"}}
    _trigger(s)
    assert len(unranked.creates) == 1


def test_req552_a_bd_error_reading_a_marked_id_is_logged_and_writes_no_asked(
    unranked, logs, monkeypatch
):
    def boom(db, i):
        raise OSError("bd")

    monkeypatch.setattr("beads_orch.app.loop.order.issue", boom)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", boom)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", boom)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", boom)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", boom)
    s = {"expedited": [_mark("c-1"), _mark("t-1")]}
    _trigger(s)
    assert logs == ["candidates: reading sys failed: OSError"] * 2
    assert "asked" not in s.get("candidates", {}) and unranked.creates == []


def test_req552_a_locked_bd_is_logged_and_writes_no_asked(unranked, logs, monkeypatch):
    def locked(db, i):
        raise subprocess.CalledProcessError(1, ["bd", "show", i], "", "database is locked")

    monkeypatch.setattr("beads_orch.app.loop.order.issue", locked)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", locked)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", locked)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", locked)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", locked)
    s = {"expedited": [_mark("c-1")]}
    _trigger(s)
    assert logs == ["candidates: reading sys failed: CalledProcessError"]
    assert "asked" not in s.get("candidates", {}) and unranked.creates == []


def test_req552_a_missing_id_is_asked_and_does_not_block_a_live_candidate(unranked, monkeypatch):
    def show(db, i):
        if i not in unranked.rows:
            raise subprocess.CalledProcessError(1, ["bd", "show", i], "", f"issue not found: {i}")
        return unranked.rows[i]

    monkeypatch.setattr("beads_orch.app.loop.order.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", show)
    s = {"expedited": [_mark("gone-1"), _mark("c-1")]}
    c = _trigger(s)
    assert len(unranked.creates) == 1 and "expedited c-1, not in" in unranked.creates[0]
    assert c["asked"] == ["gone-1", "c-1"]


def test_req552_a_pin_without_where_is_found_in_the_second_repo(unranked, monkeypatch):
    monkeypatch.setattr(C, "repos", {"sys": {}, "other": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["sys", "other"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["sys", "other"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["sys", "other"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["sys", "other"])

    def show(db, i):
        if db == "sys":
            raise subprocess.CalledProcessError(1, ["bd", "show", i], "", f"issue not found: {i}")
        return unranked.rows[i]

    monkeypatch.setattr("beads_orch.app.loop.order.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", show)
    c = _trigger({"candidates": {"pins": ["c-2"]}})
    assert len(unranked.creates) == 1 and "pinned c-2, not in" in unranked.creates[0]
    assert c["asked"] == ["c-2"]


def test_req552_a_row_for_another_id_is_not_the_candidate(unranked, monkeypatch):
    monkeypatch.setattr("beads_orch.app.loop.order.issue", lambda db, i: _cand_row("other-9"))
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.issue", lambda db, i: _cand_row("other-9")
    )
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", lambda db, i: _cand_row("other-9"))
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", lambda db, i: _cand_row("other-9"))
    monkeypatch.setattr("beads_orch.app.loop.run.issue", lambda db, i: _cand_row("other-9"))
    c = _trigger({"expedited": [_mark("c-1")]})
    assert unranked.creates == [] and c["asked"] == ["c-1"]


HOSTILE_IDS = [
    "c-1\nrm -rf /",
    "c-" + "9" * 300,
    "c-1; rm -rf /",
    "$(touch x)",
    "`id`",
    "c-1 && id",
    "--help",
    "",
]


def test_req552_hostile_ids_are_never_read_triggered_or_asked(unranked):
    marks = [_mark(i) for i in HOSTILE_IDS]
    s = {
        "expedited": marks,
        "candidates": {"pins": list(HOSTILE_IDS), "where": {i: "sys" for i in HOSTILE_IDS}},
    }
    c = _trigger(s)
    assert unranked.reads == [] and unranked.creates == []
    assert not c.get("asked") and not c.get("open")


def test_req552_a_hostile_id_beside_a_good_one_only_the_good_one_counts(unranked):
    s = {"expedited": [_mark(HOSTILE_IDS[0]), _mark("c-1"), _mark(HOSTILE_IDS[2])]}
    c = _trigger(s)
    assert unranked.reads == ["c-1"]
    assert "Trigger: expedited c-1, not in the ranking" in unranked.creates[0]
    assert unranked.creates[0].split("Trigger: ")[1].split("\n")[0] == (
        "expedited c-1, not in the ranking"
    )
    assert c["asked"] == ["c-1"]


@pytest.mark.parametrize(
    "mark",
    [
        {"kind": "ticket", "id": "c-1", "since": "t"},
        {"db": "sys", "kind": "ticket", "id": 5, "since": "t"},
        {"db": "sys", "kind": "ticket", "id": ["c-1"], "since": "t"},
        {"db": 3, "kind": "ticket", "id": "c-1", "since": "t"},
        {"db": "sys", "kind": "change", "id": "c-1", "since": "t"},
        {"db": "sys", "kind": "other", "id": "c-1", "since": "t"},
        {"db": "sys", "kind": "ticket", "id": "c-1"},
        "c-1",
        None,
        7,
    ],
)
def test_req552_a_malformed_mark_is_ignored(unranked, mark):
    c = _trigger({"expedited": [mark]})
    assert unranked.reads == [] and unranked.creates == [] and not c.get("asked")


def test_req552_the_trigger_is_one_line_and_cut_for_many_ids(unranked, monkeypatch):
    ids = [f"c-{n}" for n in range(1, 301)]
    for i in ids:
        unranked.rows[i] = _cand_row(i)
    s = {"expedited": [_mark(i) for i in ids]}
    c = _trigger(s)
    assert len(unranked.creates) == 1
    desc = unranked.creates[0]
    line = desc.split("Trigger: ", 1)[1].split("\n")[0]
    assert len(line) <= 300
    assert line == "expedited c-1, not in the ranking and 299 more"
    assert c["asked"] == ids[-core_candidates.ASKED_MAX :]
    assert len(c["asked"]) <= core_candidates.ASKED_MAX and all(
        core_candidates.id_ok(x) for x in c["asked"]
    )


def test_req552_request_cuts_a_long_multiline_trigger_with_one_line(unranked):
    candidates.request({}, "pinned c-1 and\nSECOND LINE " + "x" * 500, NOW, asked=["c-1"])
    tail = unranked.creates[0].split("Trigger: ", 1)[1].split("\n")[0]
    assert tail == "pinned c-1 and" and "SECOND" not in unranked.creates[0]
    candidates.request({}, "y" * 500, NOW)
    assert len(unranked.creates[1].split("Trigger: ", 1)[1].split("\n")[0]) == 300


@pytest.mark.parametrize(
    "exc",
    [
        OSError("bd missing token=SECRET123 /home/user/x"),
        subprocess.SubprocessError("x"),
        subprocess.TimeoutExpired(["bd"], 1),
    ],
)
def test_req552_a_failing_read_logs_the_type_only_and_the_loop_goes_on(
    unranked, logs, monkeypatch, exc
):
    def boom(db, i):
        raise type(exc)(*exc.args) if not isinstance(exc, subprocess.TimeoutExpired) else exc

    monkeypatch.setattr("beads_orch.app.loop.order.issue", boom)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", boom)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", boom)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", boom)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", boom)
    saved: list[int] = []
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: saved.append(1))
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: saved.append(1))
    s = {"expedited": [_mark("c-1")], "candidates": {"pins": ["c-2"]}}
    housekeeping._rank_triggers(s, NOW)
    assert logs and all(m == f"candidates: reading sys failed: {type(exc).__name__}" for m in logs)
    assert not any("SECRET123" in m for m in logs)
    assert "asked" not in s["candidates"] and unranked.creates == []
    housekeeping._rank_triggers(s, NOW)  # the next pass still runs


@pytest.mark.xfail(
    reason="beads-orch-0wpr: a mark of an unknown repo falls back to reading all_dbs()",
    strict=True,
)
def test_req552_a_mark_in_a_repo_outside_all_dbs_is_skipped(unranked, monkeypatch):
    dbs_read: list[tuple[str, str]] = []

    def show(db, i):
        dbs_read.append((db, i))
        return unranked.rows.get(i)

    monkeypatch.setattr("beads_orch.app.loop.order.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", show)
    mark = {"db": "ghost", "kind": "ticket", "id": "c-1", "since": "t"}
    c = _trigger({"expedited": [mark]})
    assert dbs_read == [] and unranked.creates == [] and not c.get("asked")


def test_req552_a_pin_whose_where_names_an_unknown_repo_is_never_read_there(unranked, monkeypatch):
    dbs_read: list[str] = []

    def show(db, i):
        dbs_read.append(db)
        return unranked.rows.get(i)

    monkeypatch.setattr("beads_orch.app.loop.order.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", show)
    monkeypatch.setattr("beads_orch.app.loop.run.issue", show)
    _trigger({"candidates": {"pins": ["c-2"], "where": {"c-2": "ghost"}}})
    assert "ghost" not in dbs_read
