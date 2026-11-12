"""process_rank runs a bug step and a final step in one lease (ADR-0109, REQ-541/542/546).

`run_agent` and `bd` are stubbed; the snapshot is a temporary folder.
"""

from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import pytest

from beads_orch.app import candidates
from beads_orch.app import candidates as app_candidates
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import rank
from beads_orch.core import candidates as core_candidates
from tests.unit.test_candidates_input import bug, row, world  # noqa: F401 - the fixture

OK = {"kind": "ok", "tool": "tool"}
BUG_RES = {"status": "done", "fold": [{"bug": "x-7", "candidate": "x-1", "reason": "same area"}]}
FINAL_RES = {"status": "done", "batches": [{"name": "a", "candidates": ["x-1"], "size": "S"}]}
STEPS = {
    "**bug folder**": "bugs",
    "**candidate shortlister**": "shortlist",
    "**candidate ranker**": "final",
}


class Run:
    """Stubs the processor edges; `results` maps a step to (ok, res, meta) or an exception."""

    def __init__(self, world_, monkeypatch, tmp_path):
        self.w = world_[0]
        self.snap = tmp_path / "snap"
        self.snap.mkdir()
        self.calls: list[SimpleNamespace] = []
        self.fails: list[str] = []
        self.logs: list[str] = []
        self.results: dict[str, object] = {
            "bugs": (True, BUG_RES, OK),
            "shortlist": (True, {"status": "done", "shortlist": []}, OK),
            "final": (True, FINAL_RES, OK),
        }
        mp = monkeypatch
        mp.setattr("beads_orch.app.kinds.common._select_tool", lambda *a, **k: "tool")
        mp.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a, **k: "tool")
        mp.setattr("beads_orch.app.kinds.work.claimed", lambda *a: True)
        mp.setattr("beads_orch.app.kinds.review.claimed", lambda *a: True)
        mp.setattr("beads_orch.app.kinds.plan.claimed", lambda *a: True)
        mp.setattr("beads_orch.app.kinds.answer.claimed", lambda *a: True)
        mp.setattr("beads_orch.app.kinds.rank.claimed", lambda *a: True)
        mp.setattr("beads_orch.app.kinds.delegate.claimed", lambda *a: True)
        mp.setattr("beads_orch.app.kinds.work.save_state", lambda s: None)
        mp.setattr("beads_orch.app.kinds.rank.save_state", lambda s: None)
        mp.setattr(
            "beads_orch.app.kinds.plan.snapshot_lease",
            lambda dbs: contextlib.nullcontext(self.snap),
        )
        mp.setattr(
            "beads_orch.app.kinds.answer.snapshot_lease",
            lambda dbs: contextlib.nullcontext(self.snap),
        )
        mp.setattr(
            "beads_orch.app.kinds.rank.snapshot_lease",
            lambda dbs: contextlib.nullcontext(self.snap),
        )
        mp.setattr("beads_orch.app.kinds.plan.all_dbs", lambda: ["x"])
        mp.setattr("beads_orch.app.kinds.answer.all_dbs", lambda: ["x"])
        mp.setattr("beads_orch.app.kinds.rank.all_dbs", lambda: ["x"])
        mp.setattr(
            "beads_orch.app.kinds.common.result_path", lambda snap: self.snap / ".orch-result.json"
        )
        mp.setattr(
            "beads_orch.app.kinds.work.result_path", lambda snap: self.snap / ".orch-result.json"
        )
        mp.setattr(
            "beads_orch.app.kinds.review.result_path", lambda snap: self.snap / ".orch-result.json"
        )
        mp.setattr(
            "beads_orch.app.kinds.plan.result_path", lambda snap: self.snap / ".orch-result.json"
        )
        mp.setattr(
            "beads_orch.app.kinds.answer.result_path", lambda snap: self.snap / ".orch-result.json"
        )
        mp.setattr(
            "beads_orch.app.kinds.rank.result_path", lambda snap: self.snap / ".orch-result.json"
        )
        mp.setattr(
            "beads_orch.app.kinds.summary.result_path", lambda snap: self.snap / ".orch-result.json"
        )
        mp.setattr("beads_orch.app.kinds.common.render", self.render)
        mp.setattr("beads_orch.app.kinds.rank.render", self.render)
        mp.setattr("beads_orch.app.kinds.summary.render", self.render)
        mp.setattr(kinds, "note_run", lambda rec, meta: rec)
        mp.setattr("beads_orch.app.kinds.common.handle_unavailable", lambda *a, **k: False)
        mp.setattr("beads_orch.app.kinds.work.handle_unavailable", lambda *a, **k: False)
        mp.setattr("beads_orch.app.kinds.review.handle_unavailable", lambda *a, **k: False)
        mp.setattr("beads_orch.app.kinds.plan.handle_unavailable", lambda *a, **k: False)
        mp.setattr("beads_orch.app.kinds.answer.handle_unavailable", lambda *a, **k: False)
        mp.setattr("beads_orch.app.kinds.rank.handle_unavailable", lambda *a, **k: False)
        mp.setattr(rank, "_rank_fail", lambda db, tid, why: self.fails.append(why))
        mp.setattr("beads_orch.app.kinds.work.bd_close", lambda *a: None)
        mp.setattr("beads_orch.app.kinds.review.bd_close", lambda *a: None)
        mp.setattr("beads_orch.app.kinds.plan.bd_close", lambda *a: None)
        mp.setattr("beads_orch.app.kinds.rank.bd_close", lambda *a: None)
        mp.setattr("beads_orch.app.kinds.common.notify_event", lambda *a, **k: None)
        mp.setattr("beads_orch.app.kinds.rank.notify_event", lambda *a, **k: None)
        mp.setattr("beads_orch.app.kinds.rank.ticket_text", lambda db, tid: tid)
        mp.setattr("beads_orch.app.kinds.common.log", self.logs.append)
        mp.setattr("beads_orch.app.kinds.work.log", self.logs.append)
        mp.setattr("beads_orch.app.kinds.review.log", self.logs.append)
        mp.setattr("beads_orch.app.kinds.plan.log", self.logs.append)
        mp.setattr("beads_orch.app.kinds.answer.log", self.logs.append)
        mp.setattr("beads_orch.app.kinds.rank.log", self.logs.append)
        mp.setattr("beads_orch.app.kinds.delegate.log", self.logs.append)
        mp.setattr("beads_orch.app.kinds.summary.log", self.logs.append)
        mp.setattr("beads_orch.app.kinds.common.run_agent", self.run_agent)
        mp.setattr("beads_orch.app.kinds.work.run_agent", self.run_agent)
        mp.setattr("beads_orch.app.kinds.review.run_agent", self.run_agent)
        mp.setattr("beads_orch.app.kinds.plan.run_agent", self.run_agent)
        mp.setattr("beads_orch.app.kinds.answer.run_agent", self.run_agent)
        mp.setattr("beads_orch.app.kinds.rank.run_agent", self.run_agent)
        mp.setattr("beads_orch.app.kinds.summary.run_agent", self.run_agent)
        mp.setattr(app_candidates, "open_ticket", lambda s: None)
        mp.setattr(app_candidates, "log", self.logs.append)
        mp.setattr(kinds.C, "candidates", {"autonomy": 0}, raising=False)
        self.template = 100

    def render(self, rc, db, snap=None, **kw):
        marker = {
            "ranker-bugs.md": "**bug folder**",
            "ranker-shortlist.md": "**candidate shortlister**",
        }.get(rc.get("prompt"), "**candidate ranker**")
        return marker + "T" * self.template + kw["RANK_INPUT"]

    def run_agent(self, db, tool, prompt, cwd, tid, *a, step=None, **k):
        marker = next(m for m in STEPS if prompt.startswith(m))
        assert STEPS[marker] == step
        self.calls.append(
            SimpleNamespace(
                step=step,
                prompt=prompt,
                details=(self.snap / ".orch-rank").is_dir(),
                files=[f.read_text() for f in sorted((self.snap / ".orch-rank").glob("*.json"))],
                role=a,
                k=k,
            )
        )
        (self.snap / ".orch-result.json").write_text("{}")
        out = self.results[step]
        if isinstance(out, BaseException):
            raise out
        return out

    def go(self, s=None):
        s = {"candidates": {"v": 1}} if s is None else s
        rank.process_rank("x", {"id": "x-9"}, "ranker", {"prompt": "ranker.md"}, s)
        return s

    @property
    def steps(self):
        return [c.step for c in self.calls]


@pytest.fixture
def run(world, monkeypatch, tmp_path):  # noqa: F811 - the imported fixture
    return Run(world, monkeypatch, tmp_path)


def _rows(run, *rows):
    run.w.rows = list(rows)


def test_req541_candidates_and_bugs_run_the_bug_folder_first(run):
    _rows(run, row(1), row(2), row(3), bug(7), bug(8), bug(9), bug(10))
    s = run.go()
    assert run.steps == ["bugs", "final"]
    assert run.calls[0].prompt.startswith("**bug folder**")
    assert run.calls[1].prompt.startswith("**candidate ranker**")
    assert run.calls[0].details and run.calls[1].details
    assert run.fails == []
    stored = s["candidates"]
    assert stored["batches"][0]["bugs"] == ["x-7"]
    assert stored["ticket"] == "x-9"
    # the final step sees the folded bug in the summary of its candidate
    assert '"x-7"' in run.calls[1].prompt


def test_req541_no_bugs_run_only_the_final_step(run):
    _rows(run, row(1), row(2), row(3))
    s = run.go()
    assert run.steps == ["final"]
    assert s["candidates"]["batches"][0]["name"] == "a"
    assert "bug_step" not in s["candidates"]


def test_req541_bug_step_tool_failure_stops_the_ticket(run):
    _rows(run, row(1), bug(7))
    run.results["bugs"] = (False, None, {"kind": "tool", "tool": "tool"})
    previous = {"v": 1, "at": "t", "db": "x", "ticket": "x-1", "batches": []}
    s = run.go({"candidates": dict(previous), "tickets": {}})
    assert run.steps == ["bugs"]
    assert run.fails == ["environment/tool failure in tool"]
    assert s["candidates"]["at"] == "t" and s["candidates"]["ticket"] == "x-1"


def test_req541_bug_step_without_valid_entry_still_runs_the_final_step(run):
    _rows(run, row(1), bug(7))
    run.results["bugs"] = (
        True,
        {"status": "done", "fold": [{"bug": "x-404", "candidate": "x-1"}]},
        OK,
    )
    s = run.go()
    assert run.steps == ["bugs", "final"]
    assert any("dropped fold #1" in m for m in run.logs)
    stored = s["candidates"]
    assert "bug_step" not in stored
    assert stored["batches"][0].get("bugs") is None
    assert stored["bug_batches"] == [] and stored["triage"] == [] and stored["overlaps"] == []


@pytest.mark.parametrize("size", [core_candidates.RANK_STEP_MAX + 10, 48_000])
def test_req542_oversized_custom_template_starts_no_agent(run, size):
    _rows(run, row(1))
    run.template = size
    run.go()
    assert run.calls == []
    (why,) = run.fails
    assert why.startswith("rank final prompt is ") and "over the limit 51200" in why
    assert "shorten prompts/ranker.md" in why


def test_req542_oversized_bug_template_names_the_bug_prompt(run):
    _rows(run, row(1), bug(7))
    run.template = 60_000
    run.go()
    assert run.calls == []
    assert "shorten prompts/ranker-bugs.md" in run.fails[0] and "rank bugs prompt" in run.fails[0]


def test_req546_nothing_changed_reuses_the_bug_step(run):
    _rows(run, row(1), bug(7))
    first = run.go()
    assert run.steps == ["bugs", "final"]
    entry = first["candidates"]["bug_step"]
    assert set(entry) == {"digest", "at", "ticket", "result"} and len(entry["digest"]) == 64
    run.calls.clear()
    second = run.go(first)
    assert run.steps == ["final"]
    assert "candidates: bug step unchanged, reused" in run.logs
    assert second["candidates"]["batches"][0]["bugs"] == first["candidates"]["batches"][0]["bugs"]
    assert second["candidates"]["bug_step"] == entry


def test_req546_one_bug_changed_runs_and_replaces_the_bug_step(run):
    _rows(run, row(1), bug(7))
    s = run.go()
    old = s["candidates"]["bug_step"]
    run.calls.clear()
    run.w.rows = [row(1), bug(7, title="a new title")]
    run.go(s)
    assert run.steps == ["bugs", "final"]
    new = s["candidates"]["bug_step"]
    assert new["digest"] != old["digest"]


def test_req546_failed_bug_step_keeps_the_stored_entry(run):
    _rows(run, row(1), bug(7))
    s = run.go()
    old = json.loads(json.dumps(s["candidates"]["bug_step"]))
    run.calls.clear()
    run.w.rows = [row(1), bug(7, title="a new title")]
    run.results["bugs"] = (True, {"status": "done", "fold": []}, OK)
    run.go(s)
    assert run.steps == ["bugs", "final"]
    assert s["candidates"]["bug_step"] == old


@pytest.mark.parametrize("fail_step", ["bugs", "final"])
def test_req544_rank_folder_and_result_file_are_gone_after_each_step(run, fail_step):
    _rows(run, row(1), bug(7))
    boom = RuntimeError("agent crashed")
    run.results[fail_step] = boom
    with pytest.raises(RuntimeError, match="agent crashed"):
        run.go()
    assert run.steps[-1] == fail_step
    assert not (run.snap / ".orch-rank").exists()
    assert not (run.snap / ".orch-result.json").exists()


def test_req544_both_steps_leave_nothing_behind(run):
    _rows(run, row(1), bug(7))
    run.go()
    assert [c.details for c in run.calls] == [True, True]
    assert not (run.snap / ".orch-rank").exists()
    assert not (run.snap / ".orch-result.json").exists()


def test_req544_unwritable_detail_files_start_no_agent(run, monkeypatch):
    _rows(run, row(1), bug(7))

    def broken(root, details):
        raise PermissionError("read-only slot")

    monkeypatch.setattr(app_candidates, "write_details", broken)
    run.go()
    assert run.calls == []
    assert run.fails == ["rank input unavailable: detail files"]


def test_req544_undeletable_rank_folder_ends_the_ticket_without_a_next_step(run, monkeypatch):
    _rows(run, row(1), bug(7))
    real = candidates.clear_details

    def clear(root):
        if run.calls:  # the cleanup after the agent ran, not the one before it
            raise PermissionError("locked")
        real(root)

    monkeypatch.setattr(app_candidates, "clear_details", clear)
    run.go()
    assert run.steps == ["bugs"]
    assert run.fails == ["rank input unavailable: detail files"]


def _input_of(call):
    return json.loads(call.prompt.split("T" * 100, 1)[1])


def test_shortlist_step_gives_the_final_step_full_summaries_of_a_few(run):
    """86 candidates, 3 pinned, 1 blocked: the final step sees the shortlist, pins first."""
    n = 86
    _rows(run, *[row(i, priority=1) for i in range(1, n + 1)])
    run.w.details = {
        f"x-{i}": {"title": f"Full title of candidate {i}", "description": "goal " * 20}
        for i in range(1, n + 1)
    }
    run.w.details["x-7"]["dependencies"] = [
        {"id": "x-900", "dependency_type": "blocks", "status": "open", "title": "b"}
    ]
    pins = ["x-80", "x-81", "x-82"]
    run.results["shortlist"] = (
        True,
        {"status": "done", "shortlist": ["x-5", "x-404", "x-7", "x-6", "x-5"]},
        OK,
    )
    run.results["final"] = (
        True,
        {"status": "done", "batches": [{"name": "a", "candidates": ["x-5"], "size": "S"}]},
        OK,
    )
    s = run.go({"candidates": {"v": 1, "pins": pins}})
    assert run.steps == ["shortlist", "final"]
    short_rows = _input_of(run.calls[0])["candidates"]
    assert len(short_rows) == n and next(r for r in short_rows if r["id"] == "x-7")["blocked"]
    final = _input_of(run.calls[1])
    shown = final["candidates"]
    assert len(shown) <= core_candidates.SHORTLIST_MAX
    assert [c["id"] for c in shown][:5] == pins + ["x-5", "x-6"]
    assert all(c["title"] == f"Full title of candidate {c['id'][2:]}" for c in shown)
    omitted = {o["id"] for o in final["omitted"]}
    assert "x-7" not in omitted and "x-8" in omitted and "x-5" not in omitted
    assert any("dropped shortlist entry #2 x-404: not an open candidate" in m for m in run.logs)
    assert any("dropped shortlist entry #3 x-7: blocked" in m for m in run.logs)
    assert all(len(c.prompt.encode()) <= core_candidates.RANK_STEP_MAX for c in run.calls)
    stored = s["candidates"]["batches"]
    assert [b["name"] for b in stored] == ["a", "shortlist-rest"]
    assert stored[1]["candidates"] == pins + ["x-6"]


def test_shortlist_step_failure_falls_back_to_priority_order(run):
    _rows(run, *[row(i) for i in range(1, 31)])
    run.results["shortlist"] = (False, None, {"kind": "agent", "tool": "tool"})
    run.go()
    assert run.steps == ["shortlist", "final"]
    assert len(_input_of(run.calls[1])["candidates"]) == core_candidates.SHORTLIST_MAX
    assert any("shortlist step failed: agent" in m for m in run.logs)
    assert any("priority order used" in m for m in run.logs)


def test_shortlist_step_sees_candidates_beyond_the_final_detail_cap(run):
    """Candidate 101 and later get shortlist rows; a blocked one there never reaches `omitted`."""
    n = core_candidates.CANDIDATES_MAX + 5
    _rows(run, *[row(i, priority=1) for i in range(1, n + 1)])
    run.w.details = {f"x-{i}": {"title": f"Title {i}"} for i in range(1, n + 1)}
    late, blocked = f"x-{n}", f"x-{n - 1}"
    run.w.details[blocked]["dependencies"] = [
        {"id": "x-900", "dependency_type": "blocks", "status": "open", "title": "b"}
    ]
    run.results["shortlist"] = (True, {"status": "done", "shortlist": [late, blocked]}, OK)
    run.go()
    assert run.steps == ["shortlist", "final"]
    short_rows = {r["id"]: r for r in _input_of(run.calls[0])["candidates"]}
    assert len(short_rows) == n and short_rows[blocked]["blocked"]
    final = _input_of(run.calls[1])
    assert [c["id"] for c in final["candidates"]][0] == late
    assert blocked not in {o["id"] for o in final["omitted"]}
    assert any(f"dropped shortlist entry #2 {blocked}: blocked" in m for m in run.logs)


@pytest.mark.parametrize("fallback", [False, True])
def test_blocked_pinned_and_expedited_pass_only_the_shortlist_step(run, fallback):
    """A blocked forced id stays in the shortlist input, never in the final input or a batch."""
    _rows(run, *[row(i, priority=1) for i in range(1, 31)])
    run.w.details = {f"x-{i}": {"title": f"Full title of candidate {i}"} for i in range(1, 31)}
    for i in (3, 4):
        run.w.details[f"x-{i}"]["dependencies"] = [
            {"id": "x-900", "dependency_type": "blocks", "status": "open", "title": "b"}
        ]
    run.results["shortlist"] = (
        (False, None, {"kind": "agent", "tool": "tool"})
        if fallback
        else (True, {"status": "done", "shortlist": ["x-10", "x-3", "x-4"]}, OK)
    )
    run.results["final"] = (
        True,
        {"status": "done", "batches": [{"name": "a", "candidates": ["x-3", "x-20"], "size": "S"}]},
        OK,
    )
    exp = [{"db": "x", "kind": "ticket", "id": "x-3", "since": "t"}]
    s = run.go({"expedited": exp, "candidates": {"v": 1, "pins": ["x-20", "x-4"]}})
    assert run.steps == ["shortlist", "final"]
    short = {r["id"]: r for r in _input_of(run.calls[0])["candidates"]}
    assert short["x-3"]["blocked"] and short["x-4"]["blocked"]
    final = run.calls[1]
    ids = [c["id"] for c in _input_of(final)["candidates"]]
    assert ids[0] == "x-20"
    assert not {"x-3", "x-4"} & set(ids)
    assert not any('"x-3"' in f or '"x-4"' in f for f in final.files)
    stored = [x for b in s["candidates"]["batches"] for x in b["candidates"]]
    assert "x-3" not in stored and "x-4" not in stored
    assert any("dropped pinned x-3 from the final step: blocked" in m for m in run.logs)
    assert any("dropped pinned x-4 from the final step: blocked" in m for m in run.logs)
