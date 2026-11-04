"""process_rank runs a bug step and a final step in one lease (ADR-0109, REQ-541/542/546).

`run_agent` and `bd` are stubbed; the snapshot is a temporary folder.
"""

from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import pytest

from beads_orch import candidates, kinds
from tests.unit.test_candidates_input import bug, row, world  # noqa: F401 - the fixture

OK = {"kind": "ok", "tool": "tool"}
BUG_RES = {"status": "done", "fold": [{"bug": "x-7", "candidate": "x-1", "reason": "same area"}]}
FINAL_RES = {"status": "done", "batches": [{"name": "a", "candidates": ["x-1"], "size": "S"}]}
STEPS = {"**bug folder**": "bugs", "**candidate ranker**": "final"}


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
            "final": (True, FINAL_RES, OK),
        }
        mp = monkeypatch
        mp.setattr(kinds, "_select_tool", lambda *a, **k: "tool")
        mp.setattr(kinds, "claimed", lambda *a: True)
        mp.setattr(kinds, "save_state", lambda s: None)
        mp.setattr(kinds, "snapshot_lease", lambda dbs: contextlib.nullcontext(self.snap))
        mp.setattr(kinds, "all_dbs", lambda: ["x"])
        mp.setattr(kinds, "result_path", lambda snap: self.snap / ".orch-result.json")
        mp.setattr(kinds, "render", self.render)
        mp.setattr(kinds, "note_run", lambda st, meta: None)
        mp.setattr(kinds, "handle_unavailable", lambda *a, **k: False)
        mp.setattr(kinds, "tstate", lambda s, db, tid: {"attempts": 0, "history": []})
        mp.setattr(kinds, "_rank_fail", lambda db, tid, why: self.fails.append(why))
        mp.setattr(kinds, "bd_close", lambda *a: None)
        mp.setattr(kinds, "notify_event", lambda *a, **k: None)
        mp.setattr(kinds, "ticket_text", lambda db, tid: tid)
        mp.setattr(kinds, "log", self.logs.append)
        mp.setattr(kinds, "run_agent", self.run_agent)
        mp.setattr(kinds.candidates, "open_ticket", lambda s: None)
        mp.setattr(kinds.candidates, "log", self.logs.append)
        mp.setattr(kinds.C, "candidates", {"autonomy": 0}, raising=False)
        self.template = 100

    def render(self, rc, db, snap=None, **kw):
        marker = (
            "**bug folder**" if rc.get("prompt") == "ranker-bugs.md" else "**candidate ranker**"
        )
        return marker + "T" * self.template + kw["RANK_INPUT"]

    def run_agent(self, db, tool, prompt, cwd, tid, *a, step=None, **k):
        marker = next(m for m in STEPS if prompt.startswith(m))
        assert STEPS[marker] == step
        self.calls.append(
            SimpleNamespace(
                step=step, prompt=prompt, details=(self.snap / ".orch-rank").is_dir(), role=a, k=k
            )
        )
        (self.snap / ".orch-result.json").write_text("{}")
        out = self.results[step]
        if isinstance(out, BaseException):
            raise out
        return out

    def go(self, s=None):
        s = {"candidates": {"v": 1}} if s is None else s
        kinds.process_rank("x", {"id": "x-9"}, "ranker", {"prompt": "ranker.md"}, s)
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


@pytest.mark.parametrize("size", [candidates.RANK_STEP_MAX + 10, 48_000])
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

    monkeypatch.setattr(kinds.candidates, "write_details", broken)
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

    monkeypatch.setattr(kinds.candidates, "clear_details", clear)
    run.go()
    assert run.steps == ["bugs"]
    assert run.fails == ["rank input unavailable: detail files"]
