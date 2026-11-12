"""Security cases of the rank steps run: tampered state, cleanup, budget, reuse (ADR-0109).

REQ-541, REQ-542, REQ-544, REQ-546, REQ-547; threat model "rank steps (ADR-0109)".
`run_agent` and `bd` are stubbed as in test_rank_steps_run.py.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime

import pytest

from beads_orch.app.kinds import common as kinds
from beads_orch.core import candidates as core_candidates
from beads_orch.platform import hooks, journal
from tests.unit.test_candidates_input import bug, row, world  # noqa: F401 - the fixture
from tests.unit.test_rank_steps_run import OK
from tests.unit.test_rank_steps_run import run as run  # noqa: F401 - the fixture


def _rows(run, *rows):
    run.w.rows = list(rows)


def _tree(root):
    """Every path under root with its bytes, minus the orch scratch names."""
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if rel.startswith(".orch-"):
            continue
        out[rel] = p.read_bytes() if p.is_file() else None
    return out


def _seeded(run):
    s = run.go()
    entry = s["candidates"]["bug_step"]
    run.calls.clear()
    run.logs.clear()
    return s, entry


@pytest.mark.parametrize(
    "tamper",
    [
        pytest.param(lambda e: e.update(digest="0" * 64), id="digest-of-another-input"),
        pytest.param(lambda e: e.update(digest=12), id="digest-wrong-type"),
        pytest.param(lambda e: e.update(result="fold everything"), id="result-string"),
        pytest.param(lambda e: e.update(result=None), id="result-none"),
        pytest.param(lambda e: e.update(result={"status": "done", "fold": "x"}), id="fold-string"),
        pytest.param(
            lambda e: e.update(result={"status": "done", "fold": [{"bug": 7, "candidate": [1]}]}),
            id="fold-row-types",
        ),
        pytest.param(
            lambda e: e.update(
                result={
                    "status": "done",
                    "fold": [{"bug": "x-404", "candidate": "x-405", "reason": "r"}],
                }
            ),
            id="ids-not-in-input",
        ),
    ],
)
def test_req546_tampered_bug_step_entry_is_not_reused_and_never_raises(run, tamper):
    _rows(run, row(1), bug(7))
    s, entry = _seeded(run)
    tamper(entry)
    run.go(s)
    assert run.steps == ["bugs", "final"]  # revalidated away: the step runs again
    assert "candidates: bug step unchanged, reused" not in run.logs
    assert s["candidates"]["bug_step"]["result"]["fold"][0]["bug"] == "x-7"
    assert run.fails == []


@pytest.mark.parametrize(
    "entry",
    ["x", 5, [], {"digest": None}, {"result": {"status": "done"}}],
    ids=["str", "int", "list", "no-result", "no-digest"],
)
def test_req546_non_dict_or_partial_bug_step_entry_never_raises(run, entry):
    _rows(run, row(1), bug(7))
    s = {"candidates": {"v": 1, "bug_step": entry}}
    run.go(s)
    assert run.steps == ["bugs", "final"]
    assert isinstance(s["candidates"]["bug_step"], dict)


def test_req546_stored_result_with_a_foreign_id_next_to_a_valid_one_keeps_only_the_valid(run):
    _rows(run, row(1), bug(7))
    s, entry = _seeded(run)
    entry["result"]["fold"].append({"bug": "x-404", "candidate": "x-1", "reason": "r"})
    run.go(s)
    assert run.steps == ["final"]  # the valid row still reuses the entry
    assert any("x-404" in m or "dropped" in m for m in run.logs)
    assert "x-404" not in run.calls[0].prompt
    assert s["candidates"]["batches"][0]["bugs"] == ["x-7"]


def test_req546_reuse_does_not_mutate_the_stored_entry(run):
    _rows(run, row(1), bug(7))
    s, entry = _seeded(run)
    before = copy.deepcopy(entry)
    run.go(s)
    assert s["candidates"]["bug_step"] == before


def test_req547_a_reused_bug_step_writes_no_agent_line_to_the_journal(run, monkeypatch):
    lines = []
    monkeypatch.setattr(journal, "append_agent", lambda **kw: lines.append(kw) or True)
    inner = run.run_agent

    def journaled(db, tool, prompt, cwd, tid, *a, step=None, **k):
        out = inner(db, tool, prompt, cwd, tid, *a, step=step, **k)
        now = datetime.now(UTC)
        journal.append_agent(
            ticket=tid, repo=db, role="ranker", kind="rank", tool=tool, provider="p",
            model=None, attempt=1, rerun=False, session=None, start=now, end=now,
            duration_s=0.0, exit=0, cls="ok", status="done", log=None, transcript=None,
            usage=None, step=step,
        )  # fmt: skip
        return out

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", journaled)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", journaled)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", journaled)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", journaled)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", journaled)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", journaled)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", journaled)
    _rows(run, row(1), bug(7))
    s = run.go()
    assert [ln["step"] for ln in lines] == ["bugs", "final"]  # both steps are journaled
    lines.clear()
    run.calls.clear()
    run.go(s)
    assert run.steps == ["final"]
    assert [ln["step"] for ln in lines] == ["final"]
    assert not any(ln["step"] == "bugs" for ln in lines)


def test_req544_result_file_of_the_bug_step_is_gone_before_the_final_step(run, monkeypatch):
    _rows(run, row(1), bug(7))
    result = run.snap / ".orch-result.json"
    seen = {}
    inner = kinds.run_agent
    secret = "BUG-STEP-SECRET-REASON"  # noqa: S105
    run.results["bugs"] = (
        True,
        {"status": "done", "fold": [{"bug": "x-7", "candidate": "x-1", "reason": secret}]},
        OK,
    )

    def watch(db, tool, prompt, cwd, tid, *a, step=None, **k):
        seen[step] = (result.exists(), (run.snap / ".orch-rank").exists())
        return inner(db, tool, prompt, cwd, tid, *a, step=step, **k)

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", watch)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", watch)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", watch)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", watch)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", watch)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", watch)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", watch)
    run.go()
    assert seen == {"bugs": (False, True), "final": (False, True)}  # details only
    assert secret not in run.calls[1].prompt
    assert not any(secret in p.read_text() for p in run.snap.rglob("*") if p.is_file())


@pytest.mark.parametrize(
    "outcome",
    [
        pytest.param(RuntimeError("boom"), id="raises"),
        pytest.param((False, None, {"kind": "timeout", "tool": "tool"}), id="timeout"),
        pytest.param((False, None, {"kind": "env", "tool": "tool"}), id="env"),
        pytest.param((False, None, {"kind": "tool", "tool": "tool"}), id="tool"),
    ],
)
@pytest.mark.parametrize("step", ["bugs", "final"])
def test_req544_cleanup_on_failure_leaves_the_snapshot_checkouts_untouched(run, step, outcome):
    repo = run.snap / "repo-a"
    (repo / ".git").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("print(1)\n")
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/develop\n")
    before = _tree(run.snap)
    _rows(run, row(1), bug(7))
    run.results[step] = outcome
    if isinstance(outcome, BaseException):
        with pytest.raises(RuntimeError, match="boom"):
            run.go()
    else:
        run.go()
    assert run.steps[-1] in ("bugs", "final")
    assert not (run.snap / ".orch-rank").exists()
    assert not (run.snap / ".orch-result.json").exists()
    assert _tree(run.snap) == before  # no stray, changed or removed file in a checkout


def test_req544_leftover_rank_folder_from_an_earlier_step_is_gone_before_the_agent(run):
    _rows(run, row(1), bug(7))
    left = run.snap / ".orch-rank"
    left.mkdir()
    (left / "c99.json").write_text("{}")
    (left / "evil.json").write_text("{}")
    run.go()
    assert not left.exists()
    assert run.steps == ["bugs", "final"]


def test_req542_every_prompt_stays_within_the_byte_budget_with_multibyte_text(run):
    text = "日本語🙂é" * 400
    rows = [row(i, title=text, description=text) for i in range(1, 101)]
    rows += [
        bug(1000 + i, title=text, description=f"Files: src/{text}.py\n{text}") for i in range(80)
    ]
    _rows(run, *rows)
    for i in range(1, 101):
        run.w.details[f"x-{i}"] = {
            "id": f"x-{i}",
            "title": text,
            "description": text * 5,
            "notes": text * 5,
            "labels": ["openspec-candidate"],
        }
    run.go()
    assert run.steps == ["bugs", "shortlist", "final"]
    for c in run.calls:
        assert len(c.prompt.encode("utf-8")) <= core_candidates.RANK_STEP_MAX


@pytest.mark.parametrize("name", sorted(hooks.STRATEGIES))
def test_req541_the_prompt_stays_one_argv_element(name):
    prompt = "**candidate ranker**\nline two $(rm -rf /) `x` ; && \"q\" 'q' 日本語\n\\"
    strategy = hooks.STRATEGIES[name]
    cmd = strategy.command(["tool", "-p", "{prompt}"], prompt, "sid", False)
    assert isinstance(cmd, list) and cmd.count(prompt) == 1
    assert [c for c in cmd if "rm -rf" in c] == [prompt]
    assert len(cmd) >= 3 and cmd[:2] == ["tool", "-p"]
