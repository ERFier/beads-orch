"""Snapshot slots of concurrent reader runs: own paths, own result file, slot reuse (REQ-269, PD4)."""

from __future__ import annotations

import contextlib
import json
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import kinds, pool
from beads_orch.adapters import agents as adapters_agents
from beads_orch.app import agents, specs
from beads_orch.app.agents import Part, result_path
from beads_orch.core.units import QuestionRecord
from beads_orch.platform.config import C

JOIN = 15


def g(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


@pytest.fixture
def two_slots(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("one\n")
    g(repo, "add", "README.md")
    g(repo, "commit", "-q", "-m", "init")
    monkeypatch.setattr(C, "snap", tmp_path / "snap", raising=False)
    # prompt fitting reads the real config object (Decision 7)
    for key, value in (("tools", {}), ("general", {}), ("repos", {"repo": {}})):
        monkeypatch.setattr(C, key, value, raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops._max_slots", lambda: 2)
    monkeypatch.setattr(kinds, "all_dbs", lambda: ["repo"])
    return tmp_path / "snap"


def _stub_processor_edges(monkeypatch, seen, answers):
    """Stub everything around `run_agent`; the prompt records its SNAPSHOT and RESULT_PATH."""
    both_running = threading.Barrier(2, timeout=JOIN)  # released only when both runs overlap

    def render(rc, db, refs=(), snap=None, **kw):
        return f"SNAPSHOT={snap}\nRESULT={kw['RESULT_PATH']}"

    def run_agent(db, tool, prompt, cwd, tid, *a, **k):
        seen[tid] = {"cwd": Path(cwd), "prompt": prompt, "env_result": result_path(cwd)}
        rf = result_path(cwd)
        rf.write_text(json.dumps({"status": "done", "answer": f"answer of {tid}"}))
        both_running.wait()
        got = json.loads(rf.read_text())  # read back after the other run wrote its own
        answers[tid] = got
        return True, got, {"kind": "ok", "tool": "t"}

    monkeypatch.setattr(kinds, "render", render)
    # test-seam update required by Decision 7 of prompt-budget: the prompt is built from parts
    monkeypatch.setattr(
        kinds,
        "render_parts",
        lambda rc, db, refs=(), snap=None, **kw: [
            Part("", "role-prompt", render(rc, db, snap=snap, **kw))
        ],
    )
    monkeypatch.setattr(kinds, "ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")])
    monkeypatch.setattr(kinds, "run_agent", run_agent)
    monkeypatch.setattr(kinds, "_select_tool", lambda *a, **k: "t")
    monkeypatch.setattr(kinds, "set_status", lambda *a, **k: None)
    monkeypatch.setattr(kinds, "claimed", lambda *a, **k: True)
    monkeypatch.setattr(kinds, "handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr(kinds, "note_run", lambda rec, meta: rec)
    monkeypatch.setattr(kinds, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(kinds, "ticket_context", lambda *a, **k: "")
    monkeypatch.setattr(kinds, "q_format", lambda q: "question")


def test_req269_answer_and_rank_at_once_use_their_own_slot(two_slots, monkeypatch):
    seen: dict[str, dict] = {}
    answers: dict[str, dict] = {}
    recorded: list[tuple[str, str]] = []
    ranked: list[dict] = []
    _stub_processor_edges(monkeypatch, seen, answers)
    monkeypatch.setattr(
        kinds,
        "question_repo",
        lambda: SimpleNamespace(
            of_ticket=lambda db, tid: QuestionRecord(db=db, id=f"q-{tid}", blocks="b", question="")
        ),
    )

    def record(q, ans, by, **k):
        recorded.append((q.id, ans))
        return q

    monkeypatch.setattr(kinds, "_questions", lambda: SimpleNamespace(answer=record))
    monkeypatch.setattr(kinds.candidates, "open_ticket", lambda s: None)
    monkeypatch.setattr(kinds.candidates, "gather_rows", lambda: [])
    monkeypatch.setattr(
        kinds.candidates,
        "build_final_input",
        lambda *a, **k: kinds.candidates.RankInput(doc={"candidates": [{}]}),
    )
    monkeypatch.setattr(
        kinds.candidates, "build_bug_input", lambda *a, **k: kinds.candidates.RankInput(doc={})
    )
    monkeypatch.setattr(kinds.core_candidates, "input_text", lambda inp: "")
    monkeypatch.setattr(
        kinds.candidates,
        "validate_final",
        lambda res, inp, **_kw: (ranked.append(res), (None, []))[1],
    )
    monkeypatch.setattr(kinds, "needs_human", lambda *a, **k: None)
    monkeypatch.setattr(kinds, "is_system_level", lambda db: False)
    s = {"tickets": {}, "reviews": {}, "index": {}}
    errors: list[Exception] = []

    def run(fn, tid, *extra):
        try:
            fn("repo", {"id": tid}, "r", {"kind": "x"}, s, *extra)
        except Exception as e:  # noqa: BLE001 - reported by the main thread
            errors.append(e)

    threads = [
        threading.Thread(target=run, args=(kinds.process_answer, "ans")),
        threading.Thread(target=run, args=(kinds.process_rank, "rnk")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(JOIN)
    assert not any(t.is_alive() for t in threads)
    assert errors == []

    roots = {seen["ans"]["cwd"], seen["rnk"]["cwd"]}
    assert roots == {two_slots, two_slots / ".slot-1"}  # one slot each
    for tid in ("ans", "rnk"):
        cwd = seen[tid]["cwd"]
        assert seen[tid]["env_result"] == cwd.resolve() / agents.RESULT_NAME
        assert f"SNAPSHOT={cwd}\n" in seen[tid]["prompt"]
        assert f"RESULT={cwd.resolve() / agents.RESULT_NAME}" in seen[tid]["prompt"]
    # each processor read its own result: the answer recorded is its own question's
    assert recorded == [("q-ans", "answer of ans")]
    assert ranked == [{"status": "done", "answer": "answer of rnk"}]
    assert not pool.slot0_leased()


def test_req269_run_once_deletes_only_its_own_result(two_slots, monkeypatch):
    own, other = two_slots, two_slots / ".slot-1"
    for root in (own, other):
        root.mkdir(parents=True)
        result_path(root).write_text('{"status": "done"}')

    def stop(*a, **k):
        raise RuntimeError("stop after the result was removed")

    monkeypatch.setattr("beads_orch.adapters.agents.install_fingerprint", stop)
    monkeypatch.setattr("beads_orch.app.agents.install_fingerprint", stop)
    with pytest.raises(adapters_agents.InstallChanged):
        agents._run_once("repo", "t1", "tool", own, [], {}, own, False, "", "starting")
    assert not result_path(own).exists()
    assert json.loads(result_path(other).read_text()) == {"status": "done"}


def test_req269_sync_specs_skipped_while_slot_zero_is_leased(monkeypatch):
    reads: list[str] = []

    def closed(repo, tid):
        reads.append(tid)
        return False

    monkeypatch.setattr("beads_orch.app.specs._closed", closed)
    s = {"specs": {"repo:openspec/changes/x": {"tickets": ["t1"]}}}
    with pool.lease_snapshot_slot(2):
        specs.sync_specs(s)
        assert reads == []
    specs.sync_specs(s)
    assert reads == ["t1"]


def test_req269_lowest_free_slot_is_reused():
    with pool.lease_snapshot_slot(2) as a, pool.lease_snapshot_slot(2) as b:
        assert (a, b) == (0, 1)
    with pool.lease_snapshot_slot(2) as again:
        assert again == 0  # all leases ended: slot 0 again
    first = contextlib.ExitStack()
    assert first.enter_context(pool.lease_snapshot_slot(3)) == 0
    with pool.lease_snapshot_slot(3) as second, pool.lease_snapshot_slot(3) as third:
        assert (second, third) == (1, 2)
        first.close()  # slot 0 is free again while 1 and 2 are leased
        assert not pool.slot0_leased()
        with pool.lease_snapshot_slot(3) as lowest:
            assert lowest == 0
