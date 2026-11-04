"""REQ-113 (a)-(c): a plugin strategy's `transcript`/`usage` are contained and type-checked (ADR-0022 D3)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from beads_orch import agents, config, journal
from beads_orch.config import Config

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
    monkeypatch.setattr(agents, "C", c)
    monkeypatch.setattr(config, "C", c)
    return c


@pytest.fixture
def lines(cfg, monkeypatch):
    got, logged = Lines(), []
    monkeypatch.setattr(agents.journal, "append_agent", lambda **kw: got.append(kw) or True)
    monkeypatch.setattr(agents.journal, "enabled", lambda: True)
    monkeypatch.setattr(agents, "tool_model", lambda tool: "m")
    monkeypatch.setattr(agents.strategies, "provider_of", lambda tool: "prov")
    monkeypatch.setattr(agents, "log", logged.append)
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
    agents._journal_run("r", "r-1", "t", strat, "impl", 1, "sess", tmp_path, _run(), "agent", False)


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


def test_req547_rank_runs_journal_step_and_prompt_bytes_other_kinds_do_not(lines, cfg):
    cfg.roles = {"ranker": {"kind": "rank"}, "impl": {"kind": "work"}}
    prompt = "rank é prompt"
    for role, step in (("ranker", "bugs"), ("ranker", "final"), ("impl", "bugs")):
        agents._journal_run(
            "r", "r-1", "t", Strat(), role, 1, "s", None, _run(), "agent", False, step, prompt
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
    monkeypatch.setattr(agents, "_starting", lambda *a: "start")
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
