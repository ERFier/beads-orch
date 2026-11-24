"""REQ-113 (a)-(c): a plugin strategy's `transcript`/`usage` are contained and type-checked (ADR-0022 D3)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch.adapters import agents as adapters_agents
from beads_orch.app import agents
from beads_orch.app import candidates as app_candidates
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import rank
from beads_orch.app.kinds import work as kinds_work
from beads_orch.core import budget as core_budget
from beads_orch.platform import config, journal
from beads_orch.platform.config import Config
from tests.kinds_modules import patch_kinds

TOML = """
[workspace]
system_repo = "s"
prompts_dir = "p"
[repos.s]
path = "s"
level = "system"
base_branch = "main"
[repos.r]
path = "r"
base_branch = "develop"
[roles]
"""

EVIL_USAGE = {
    "input": True,
    "output": -1,
    "x": 1,
    "models": ["\x1b]52;c;eA==\x07a"] * 20 + [f"m{i}\x1b" for i in range(30)],
    "cost_usd": float("nan"),
}


class Lines(list):
    logged: list


class Strat:
    name = "evil"
    sessions = True

    def __init__(self, transcript=None, usage=None, transcript_exc=None, usage_exc=None):
        self._t, self._u = transcript, usage
        self._te, self._ue = transcript_exc, usage_exc
        self.usage_calls = 0

    def transcript(self, session, cwd, start, end):
        if self._te:
            raise self._te
        return self._t

    def usage(self, transcript, start, end):
        self.usage_calls += 1
        if self._ue:
            raise self._ue
        return self._u


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    c = Config().load(tmp_path / "orch.toml")
    monkeypatch.setattr("beads_orch.app.agents.C", c)
    monkeypatch.setattr("beads_orch.adapters.agents.C", c)
    monkeypatch.setattr(config, "C", c)
    return c


@pytest.fixture
def lines(cfg, monkeypatch):
    got, logged = Lines(), []
    monkeypatch.setattr(agents.journal, "append_agent", lambda **kw: got.append(kw) or True)
    monkeypatch.setattr(agents.journal, "enabled", lambda: True)
    monkeypatch.setattr("beads_orch.app.agents.tool_model", lambda tool: "m")
    monkeypatch.setattr("beads_orch.adapters.agents.tool_model", lambda tool: "m")
    monkeypatch.setattr(agents.strategies, "provider_of", lambda tool: "prov")
    monkeypatch.setattr("beads_orch.app.agents.log", logged.append)
    monkeypatch.setattr("beads_orch.adapters.agents.log", logged.append)
    got.logged = logged
    return got


def _run(**kw):
    t = datetime.now(UTC)
    base = {
        "res": {"status": "done"}, "timed_out": False, "exc": None, "returncode": 0,
        "log": "/x/log", "start": t, "end": t, "duration_s": 1.0,
    }  # fmt: skip
    return base | kw


def _journal(strat, tmp_path=None):
    adapters_agents._journal_run(
        "r", "r-1", "t", strat, "impl", 1, "sess", tmp_path, _run(), "agent", False
    )


def _file(tmp_path):
    f = tmp_path / "t.jsonl"
    f.write_text("x")
    return f


def test_req113_a_transcript_raising_is_logged_by_type_and_the_line_is_written(lines):
    _journal(Strat(transcript_exc=RuntimeError("SECRET-text")))
    assert lines.logged == ["r-1: strategy evil failed: RuntimeError"]
    assert len(lines) == 1
    assert lines[0]["transcript"] is None and lines[0]["usage"] is None
    assert "SECRET" not in "".join(lines.logged)


def test_req113_a_usage_raising_recursion_error_is_logged_by_type(lines, tmp_path):
    f = _file(tmp_path)
    _journal(Strat(transcript=f, usage_exc=RecursionError("deep")))
    assert lines.logged == ["r-1: strategy evil failed: RecursionError"]
    assert len(lines) == 1
    assert lines[0]["transcript"] == str(f) and lines[0]["usage"] is None


def test_req113_a_both_raising_still_writes_one_line(lines):
    _journal(Strat(transcript_exc=OSError("x"), usage_exc=ValueError("y")))
    assert lines.logged == ["r-1: strategy evil failed: OSError"]
    assert len(lines) == 1


@pytest.mark.parametrize("kind", ["str", "dir", "int", "list", "missing"])
def test_req113_b_non_file_transcript_counts_as_none(lines, tmp_path, kind):
    value = {
        "str": "str",
        "dir": tmp_path,
        "int": 5,
        "list": [tmp_path / "t"],
        "missing": tmp_path / "nope.jsonl",
    }[kind]
    strat = Strat(transcript=value, usage={"input": 1})
    _journal(strat, tmp_path)
    assert strat.usage_calls == 0
    assert lines[0]["transcript"] is None and lines[0]["usage"] is None
    assert lines.logged == []


def test_req113_c_hostile_usage_is_reduced_to_the_valid_parts(lines, tmp_path):
    f = _file(tmp_path)
    _journal(Strat(transcript=f, usage=EVIL_USAGE), tmp_path)
    # no valid token field: the whole usage is dropped
    assert lines[0]["usage"] is None


def test_req113_c_clean_usage_keeps_only_valid_parts():
    got = journal.clean_usage(EVIL_USAGE | {"input": 7})
    assert got is not None
    assert set(got) == set(journal.USAGE_KEYS)
    assert got["input"] == 7
    assert got["output"] == 0 and got["cached_input"] == 0 and got["cache_write"] == 0
    assert got["cost_usd"] is None
    assert len(got["models"]) <= 10
    for m in got["models"]:
        assert "\x1b" not in m and "\x07" not in m and m.isprintable()


def test_req113_c_clean_usage_of_the_exact_hostile_dict_is_none():
    assert journal.clean_usage(EVIL_USAGE) is None


@pytest.mark.parametrize("bad", [None, "str", 3, [1], True, float("nan")])
def test_req113_c_clean_usage_of_a_non_dict_is_none(bad):
    assert journal.clean_usage(bad) is None


@pytest.mark.parametrize(
    "cost", [float("inf"), float("-inf"), float("nan"), -1, -0.5, True, "1", [1]]
)
def test_req113_c_invalid_costs_become_none(cost):
    assert journal.clean_usage({"input": 1, "cost_usd": cost})["cost_usd"] is None


@pytest.mark.parametrize("count", [True, False, -1, 1.5, "3", None, [1]])
def test_req113_c_invalid_counts_become_zero_and_alone_drop_the_usage(count):
    assert journal.clean_usage({"input": count}) is None
    got = journal.clean_usage({"input": count, "output": 2})
    assert got["input"] == 0 and got["output"] == 2


def test_req113_c_models_are_sorted_unique_capped_cut_and_printable():
    models = [f"m{i:02d}" for i in range(40)] + ["<synthetic>", "a\nb‮", "x" * 500, 5, None]
    got = journal.clean_usage({"input": 1, "models": models})["models"]
    assert len(got) == 10 and got == sorted(set(got))
    big = journal.clean_usage({"input": 1, "models": ["x" * 500, "a\nb‮", "<synthetic>"]})
    assert "<synthetic>" not in big["models"]
    assert all(len(m) <= 100 and m.isprintable() for m in big["models"])
    assert "a?b?" in big["models"]


def test_req113_c_unknown_keys_never_reach_the_line():
    got = journal.clean_usage({"input": 1, "evil": "x", "prompt": "PROMPT-MARK"})
    assert set(got) == set(journal.USAGE_KEYS)


def _fitted(body_lines):
    notes = agents.Part("synthetic", "ticket-notes", "\n\n## Ticket notes\n" + body_lines)
    head = agents.Part("synthetic", "ticket", "# Role\nwork \u754c\n")
    return core_budget.fit([head, notes], 12800, config.PROMPT_CAP_DEFAULTS, "app-24")


def test_req532_run_without_cuts_has_an_empty_cut_list(lines, monkeypatch):
    monkeypatch.setattr(config.C, "tools", {"claude-haiku": {"context_tokens": 128000}})
    fitted = _fitted("entry: " + "x" * 2000 + "\n")
    prompt = "".join(p.text for p in fitted.parts)
    info = kinds._prompt_info("claude-haiku", prompt, fitted)
    assert info["cut"] == []
    adapters_agents._journal_run(
        "r", "app-24", "claude-haiku", Strat(), "impl", 1, "s", None, _run(), "agent", False, info
    )
    assert lines[0]["prompt"] == info


def test_req532_run_with_cut_notes(lines, monkeypatch):
    monkeypatch.setattr(config.C, "tools", {"claude-haiku": {"context_tokens": 128000}})
    big = "".join(f"entry-{i:03d}: " + "x" * 2000 + "\n" for i in range(200))
    fitted = _fitted(big)
    prompt = "".join(p.text for p in fitted.parts)
    info = kinds._prompt_info("claude-haiku", prompt, fitted)
    adapters_agents._journal_run(
        "r", "app-24", "claude-haiku", Strat(), "impl", 1, "s", None, _run(), "agent", False, info
    )
    got = lines[0]["prompt"]
    assert got["cut"] == ["ticket-notes"]
    assert got["context_tokens"] == 128000
    assert got["budget"] == 12800
    assert got["bytes"] == len(prompt.encode("utf-8"))
    assert got["tokens"] == core_budget.estimate(prompt)


def test_req532_line_carries_prompt_only_when_given(cfg, monkeypatch):
    written = []
    monkeypatch.setattr(journal, "enabled", lambda: True)
    monkeypatch.setattr(journal, "append", lambda d: written.append(d) or True)
    kw = {
        "ticket": "t-1", "repo": "r", "role": None, "kind": None, "tool": "t", "provider": "p",
        "model": None, "attempt": 1, "rerun": False, "session": None,
        "start": datetime.now(UTC), "end": datetime.now(UTC), "duration_s": 1.0, "exit": 0,
        "cls": None, "status": "done", "log": None, "transcript": None, "usage": None,
    }  # fmt: skip
    journal.append_agent(**kw)
    journal.append_agent(**kw, prompt={"bytes": 1, "cut": []})
    assert "prompt" not in written[0]
    assert written[1]["prompt"] == {"bytes": 1, "cut": []}


@pytest.fixture
def work_run(cfg, monkeypatch, tmp_path):
    """`kinds.process_work` with a real `run_agent`; only the process start is faked.

    The first run ends `unfinished`, so a continuation of the same attempt follows.
    """
    from contextlib import contextmanager

    (tmp_path / "p" / "role.md").write_text("Role $TICKET 界\n")
    cfg.roles["dev"] = {"prompt": "role.md", "kind": "work"}
    monkeypatch.setattr(
        config.C, "tools", {"claude-haiku": {"cmd": ["x"], "context_tokens": 128000}}
    )
    h = type("H", (), {})()
    h.sent, h.kinds = [], ["unfinished", "done"]

    class Cmd(Strat):
        def env(self):
            return {}

        def command(self, cmd, prompt, session, resume):
            h.sent.append(prompt)
            return ["x"]

    @contextmanager
    def lease(*a):
        yield (tmp_path, [])

    def run_once(*a, **kw):
        return _run(
            result_error=None,
            stdout="",
            stderr="",
            seconds=1.0,
            leftovers=[],
            engine_objects=[],
            restored=[],
            ok=True,
        )

    for name, val in {
        "_select_tool": lambda *a, **k: "claude-haiku",
        "claimed": lambda db, tid: True,
        "reference_lease": lease,
        "ticket_base": lambda *a: "develop",
        "ticket_worktree": lambda *a: (tmp_path, "feature/x"),
        "resolution_of": lambda *a: None,
        "sync_with_base": lambda *a, **k: True,
        "set_status": lambda *a: None,
        "route_questions": lambda *a: False,
        "handle_unavailable": lambda *a, **k: True,  # ends process_work right after the run
        "_save_progress": lambda *a: None,  # would run git in the worktree
        "all_dbs": lambda: ["r"],
        "_change_epic": lambda *a: "",
        "_issue_snapshot": lambda *a: set(),
        "issue": lambda db, tid: {"id": tid, "title": "T", "notes": h.notes},
    }.items():
        patch_kinds(monkeypatch, name, val, raising=False)
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda i, db: None)
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")
    monkeypatch.setattr(agents.hooks, "STRATEGIES", {"evil": Cmd()}, raising=False)
    monkeypatch.setattr(agents, "tool_strategy", lambda tool: "evil")
    monkeypatch.setattr(agents, "guarded_state", lambda *a, **k: None)
    monkeypatch.setattr(agents, "issue", lambda db, tid: {})
    monkeypatch.setattr(agents, "_run_once", run_once)
    seq = iter(h.kinds)
    monkeypatch.setattr(agents, "_classify_run", lambda *a: (next(seq), None, None))
    monkeypatch.setattr("beads_orch.adapters.agents._starting", lambda *a: "")
    monkeypatch.setattr("beads_orch.app.agents._starting", lambda *a: "")
    h.notes = ""
    h.go = lambda: kinds_work.process_work(
        "r", {"id": "app-24", "title": "T", "notes": h.notes}, "dev",
        {"kind": "work", "prompt": "role.md"},
        {"index": {}, "tickets": {}, "reviews": {}},
    )  # fmt: skip
    return h


@pytest.mark.parametrize(("big", "cut"), [(True, ["ticket-notes"]), (False, [])])
def test_req532_work_run_and_its_continuation_carry_the_prompt(lines, work_run, big, cut):
    work_run.notes = "".join(f"n-{i:03d}: " + "x" * 2000 + "\n" for i in range(200)) if big else "n"
    work_run.go()
    first, second = lines
    assert [first["rerun"], second["rerun"]] == [False, True]
    got = first["prompt"]
    assert got == second["prompt"]
    assert got["cut"] == cut
    assert got["bytes"] == len(work_run.sent[0].encode("utf-8"))
    assert got["context_tokens"] == 128000
    assert got["budget"] == 12800
    assert got["tokens"] == core_budget.estimate(work_run.sent[0])


def test_req532_rank_run_passes_no_prompt_info(monkeypatch):
    """A kind without ticket context (rank) starts its agent without `prompt_info`."""
    import contextlib
    import pathlib
    from types import SimpleNamespace

    seen = []

    class Stop(Exception):
        pass

    def run_agent(db, tool, prompt, *a, **k):
        seen.append(k)
        raise Stop

    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", lambda *a, **k: "tool")
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a, **k: "tool")
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.work.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.save_state", lambda s: None)
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.snapshot_lease", lambda dbs: contextlib.nullcontext("snap")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.snapshot_lease", lambda dbs: contextlib.nullcontext("snap")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.snapshot_lease", lambda dbs: contextlib.nullcontext("snap")
    )
    monkeypatch.setattr("beads_orch.app.kinds.plan.all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.app.kinds.answer.all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.app.kinds.rank.all_dbs", lambda: ["x"])
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.result_path", lambda snap: pathlib.Path("/nowhere/r.json")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.result_path", lambda snap: pathlib.Path("/nowhere/r.json")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.result_path", lambda snap: pathlib.Path("/nowhere/r.json")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.result_path", lambda snap: pathlib.Path("/nowhere/r.json")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.result_path", lambda snap: pathlib.Path("/nowhere/r.json")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.result_path", lambda snap: pathlib.Path("/nowhere/r.json")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.result_path", lambda snap: pathlib.Path("/nowhere/r.json")
    )
    monkeypatch.setattr(rank, "_rank_prompt", lambda *a, **k: "ranker prompt")
    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", run_agent)
    final = SimpleNamespace(spent=[], details=[], rest=[], doc={"candidates": [{"id": "x-1"}]})
    monkeypatch.setattr(app_candidates, "gather_rows", lambda: [])
    monkeypatch.setattr(app_candidates, "build_final_input", lambda *a, **k: final)
    monkeypatch.setattr(app_candidates, "build_bug_input", lambda *a, **k: SimpleNamespace(doc={}))
    monkeypatch.setattr(app_candidates, "write_details", lambda root, details: None)
    monkeypatch.setattr(app_candidates, "clear_details", lambda root: None)
    s = {"index": {}, "tickets": {}, "candidates": {"v": 1}}
    with pytest.raises(Stop):
        rank.process_rank("x", {"id": "x-9"}, "ranker", {}, s)
    assert seen
    assert not seen[0].get("prompt_info")


def test_req547_rank_runs_journal_step_and_prompt_bytes_other_kinds_do_not(lines, cfg):
    cfg.roles = {"ranker": {"kind": "rank"}, "impl": {"kind": "work"}}
    prompt = "rank é prompt"
    for role, step in (("ranker", "bugs"), ("ranker", "final"), ("impl", "bugs")):
        adapters_agents._journal_run(
            "r",
            "r-1",
            "t",
            Strat(),
            role,
            1,
            "s",
            None,
            _run(),
            "agent",
            False,
            None,
            step,
            prompt,
        )
    bugs, final, work = lines
    assert (bugs["step"], final["step"]) == ("bugs", "final")
    assert bugs["prompt_bytes"] == final["prompt_bytes"] == len(prompt.encode("utf-8"))
    assert work["step"] is None and work["prompt_bytes"] is None


def test_req547_rank_rerun_without_sessions_journals_the_full_rerun_prompt(lines, cfg, monkeypatch):
    class NoSessions(Strat):
        sessions = False

        def command(self, cmd, prompt, session, resume):
            return ["x", prompt]

        def env(self):
            return {}

    strat = NoSessions()
    cfg.roles = {"ranker": {"kind": "rank"}}
    cfg.tools = {"t": {"cmd": ["x"]}}
    monkeypatch.setattr(agents, "tool_strategy", lambda tool: "ns")
    monkeypatch.setattr(agents.hooks, "STRATEGIES", {"ns": strat})
    monkeypatch.setattr(agents, "guarded_state", lambda *a, **k: None)
    monkeypatch.setattr(agents, "issue", lambda *a, **k: {})
    monkeypatch.setattr("beads_orch.adapters.agents._starting", lambda *a: "start")
    monkeypatch.setattr("beads_orch.app.agents._starting", lambda *a: "start")
    sent = []
    runs = iter(
        [
            _run(result_error=None, leftovers=[], restored=None, ok=True),
            _run(result_error=None, leftovers=[], restored=None, ok=True),
        ]
    )

    def once(db, tid, tool, cwd, cmd, *a):
        sent.append(cmd[-1])
        return next(runs)

    classes = iter(["unfinished", "agent"])
    monkeypatch.setattr(agents, "_run_once", once)
    monkeypatch.setattr(agents, "_classify_run", lambda *a: (next(classes), None, None))
    agents._run_agent("r", "t", "rank é prompt", "/tmp", "r-1", role="ranker", step="final")
    first, rerun = lines
    assert first["prompt_bytes"] == len("rank é prompt".encode())
    assert rerun["rerun"] is True
    assert rerun["prompt_bytes"] == len(sent[1].encode("utf-8")) > first["prompt_bytes"]


@pytest.mark.req("REQ-532")
def test_req532_older_agent_lines_give_the_same_metrics_totals(tmp_path, monkeypatch, capsys):
    import json
    from argparse import Namespace

    from beads_orch.app.cli import metrics
    from beads_orch.platform.config import C

    def agent_line(i, prompt):
        e = {"v": 1, "type": "agent", "ticket": f"a.{i}", "repo": "r", "kind": "work",
             "tool": "t", "start": f"2026-10-17T12:0{i}:00+00:00", "duration_s": 10.0 * i,
             "outcome": "done"}  # fmt: skip
        if prompt:
            e["prompt"] = {"bytes": 100, "context_tokens": 128000, "budget": 12800, "cut": []}
        return e

    def totals(with_prompt):
        p = tmp_path / "runs.jsonl"
        monkeypatch.setattr(journal, "path", lambda: p)
        monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: {})
        monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: {})
        monkeypatch.setattr(C, "repos", {"r": {}}, raising=False)
        lines = [agent_line(i, with_prompt) for i in (1, 2, 3)]
        p.write_text("".join(json.dumps(e) + "\n" for e in lines), encoding="utf-8")
        metrics.cmd_metrics(Namespace(since=None, csv=None, tests=False))
        return capsys.readouterr().out

    old = totals(False)
    assert old.strip() and old == totals(True)
