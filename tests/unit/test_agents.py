"""Prompt rendering: $ORCH is the orch-agent wrapper name, nothing of orch's Python (ADR-0007)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import beads_orch
from beads_orch.adapters import agents as adapters_agents
from beads_orch.adapters.beads import bd as beads
from beads_orch.app import agents
from beads_orch.platform import config
from beads_orch.platform.config import Config


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, True),
        (datetime(2025, 1, 1, 11, tzinfo=UTC), True),
        (datetime(2025, 1, 1, 12, 30, tzinfo=UTC), True),
        (datetime(2025, 1, 1, 13, 0, 1, tzinfo=UTC), True),
        (datetime(2025, 1, 1, 13, 0, 2, tzinfo=UTC), False),
        (datetime(2025, 1, 1, 14, 30, tzinfo=UTC), True),
        (datetime(2025, 1, 1, 13, 30, tzinfo=UTC), False),
        (datetime(2025, 1, 1, 12, 30), True),
    ],
)
@pytest.mark.req("REQ-277")
def test_req277_ran_during(value, expected):
    process_start = datetime(2025, 1, 1, 12, tzinfo=UTC)
    agents._reset_runs(
        process_start,
        [
            (datetime(2025, 1, 1, 12, 30, tzinfo=UTC), datetime(2025, 1, 1, 13, tzinfo=UTC)),
            (datetime(2025, 1, 1, 14, tzinfo=UTC), None),
        ],
    )
    assert agents.ran_during(value) is expected


@pytest.mark.req("REQ-277")
def test_req277_run_records_end_after_an_exception(tmp_path, monkeypatch):
    @contextmanager
    def temp_context(*args):
        yield tmp_path

    monkeypatch.setattr(agents, "run_temp", temp_context)
    monkeypatch.setattr(agents, "run_root", lambda: tmp_path)
    monkeypatch.setattr(agents, "temp_env", lambda path: {})
    agents._reset_runs(datetime.now(UTC), [])

    def fail(*args, **kwargs):
        raise RuntimeError("agent failed")

    monkeypatch.setattr(agents, "_run_agent", fail)
    with pytest.raises(RuntimeError, match="agent failed"):
        agents.run_agent("r", "t", "p", tmp_path, "r-1")
    assert len(agents._RUNS) == 1
    assert agents._RUNS[-1][1] is not None


@pytest.mark.parametrize("age_days,kept", [(9, False), (7, True)])
def test_req277_run_prunes_old_intervals(tmp_path, monkeypatch, age_days, kept):
    @contextmanager
    def temp_context(*args):
        yield tmp_path

    monkeypatch.setattr(agents, "run_temp", temp_context)
    monkeypatch.setattr(agents, "run_root", lambda: tmp_path)
    monkeypatch.setattr(agents, "temp_env", lambda path: {})
    now = datetime.now(UTC)
    agents._reset_runs(
        now - timedelta(days=20), [(now - timedelta(days=age_days), now - timedelta(days=age_days))]
    )
    monkeypatch.setattr(agents, "_run_agent", lambda *args, **kwargs: (True, {}, {}))
    agents.run_agent("r", "t", "p", tmp_path, "r-1")
    assert any(run[0] < now for run in agents._RUNS) is kept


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


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    c = Config().load(tmp_path / "orch.toml")
    monkeypatch.setattr("beads_orch.app.agents.C", c)
    monkeypatch.setattr("beads_orch.adapters.agents.C", c)
    monkeypatch.setattr(config, "C", c)
    return c


def test_orch_cmd_is_the_constant(cfg):
    assert cfg.orch_cmd == "orch-agent"


def test_bundled_worker_prompt_has_no_interpreter_or_venv(cfg, monkeypatch, tmp_path):
    venv = str(tmp_path / "some-venv")
    monkeypatch.setenv("VIRTUAL_ENV", venv)
    import sys

    out = agents.render({"prompt": "worker.md"}, "r", TICKET="r-1")
    assert "orch-agent" in out
    assert sys.executable not in out
    assert "-m beads_orch" not in out
    assert str(Path(beads_orch.__file__).parent) not in out
    assert venv not in out


def test_custom_prompt_from_an_earlier_version_renders_as_orch_agent(cfg):
    (cfg.prompts_dir / "old.md").write_text('$ORCH backlog --from $TICKET --title "x"')
    out = agents.render({"prompt": "old.md"}, "r", TICKET="r-7")
    assert out.startswith('orch-agent backlog --from r-7 --title "x"')


# --- render_parts (REQ-330, REQ-332) ----------------------------------------------------------


def _bundled(name):
    from importlib import resources

    return resources.files("beads_orch").joinpath("prompts", name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("prompt", "copy", "notes", "suffix"),
    [
        ("worker.md", None, False, "bundled prompts/worker.md (orch {v})"),
        ("worker.md", "same", False, "(copy; same as bundled)"),
        ("worker.md", "edited", False, "(copy; differs from the bundled prompt of orch {v})"),
        ("worker.md", None, True, "bundled prompts/worker.md (orch {v})"),
        ("planner.md", None, False, "bundled prompts/planner.md (orch {v})"),
        ("mine.md", "own $ROLES $TICKET", False, "(no bundled prompt of this name)"),
        ("src.md", "$REPO $BASE $SYSTEM_REPO", False, "(no bundled prompt of this name)"),
        ("base.md", "$BASE", False, "(no bundled prompt of this name)"),
    ],
)
def test_req332_render_parts_join(cfg, tmp_path, prompt, copy, notes, suffix):
    cfg.repos["s"]["path"] = "sysdir"
    kw = {"TICKET": "r-1"}
    if prompt == "base.md":
        kw["BASE"] = "feature/change"
    if copy == "same":
        (cfg.prompts_dir / prompt).write_text(_bundled(prompt))
    elif copy == "edited":
        (cfg.prompts_dir / prompt).write_text(_bundled(prompt) + "\nextra")
    elif copy:
        (cfg.prompts_dir / prompt).write_text(copy)
    rc = {"prompt": prompt}
    if notes:
        cfg.repos["r"]["role_notes_dir"] = "notes"
        repo = config.repo_path("r")
        (repo / "notes").mkdir(parents=True)
        (repo / "notes" / "impl.md").write_text("- be nice\n")
        rc["notes"] = "impl"
    parts = agents.render_parts(rc, "r", **kw)
    assert "".join(p.text for p in parts) == agents.render(rc, "r", **kw)
    assert [p.kind for p in parts] == ["role-prompt"] + ["role-notes"] * notes
    assert parts[0].source.endswith(suffix.format(v=beads_orch.__version__))
    if notes:
        assert parts[1].text.startswith("\n\n## Project-specific rules for this role (r)\n\n")
        assert parts[1].source == f"role notes {repo}/notes/impl.md"
    if prompt == "mine.md":
        assert parts[0].placeholders == {"ROLES": "orch.toml [roles]", "TICKET": "ticket"}
    if prompt == "src.md":
        assert parts[0].text.startswith("r develop s")
        assert parts[0].placeholders == {
            "REPO": "orch.toml [repos.r] (table name)",
            "BASE": "orch.toml [repos.r] base_branch",
            "SYSTEM_REPO": "orch.toml [workspace] system_repo",
        }
    if prompt == "base.md":
        assert parts[0].text == "feature/change"
        assert parts[0].placeholders == {"BASE": "ticket (integration branch)"}


def test_req330_run_time_placeholders(cfg):
    cfg.repos["r"]["notes"] = "Python service"
    run_time = frozenset({"BRANCH", "RESULT_PATH", "REFERENCE", "SNAPSHOT", "SYSTEM_DIR"})
    (cfg.prompts_dir / "rt.md").write_text(
        "$BRANCH|$RESULT_PATH|$REFERENCE|$SNAPSHOT|$SYSTEM_DIR|$REPOS|$ORCH"
    )
    (part,) = agents.render_parts(
        {"prompt": "rt.md"}, "r", run_time=run_time, BRANCH="b", RESULT_PATH="/x"
    )
    head, repos = part.text.split("|$SNAPSHOT/r", 1)[0], part.text
    assert head.startswith("$BRANCH|$RESULT_PATH|$REFERENCE|$SNAPSHOT|$SYSTEM_DIR|")
    assert "`$SNAPSHOT/r`" in repos and str(cfg.snap) not in repos
    assert "orch-agent" in repos.rsplit("|", 1)[1]
    assert "Python service" in part.text
    assert part.placeholders["REPOS"] == "orch.toml [repos.*] notes and the other repo keys"
    assert part.placeholders["BRANCH"] == "run time"


# --- result_path and $RESULT_PATH (ADR-0017) -------------------------------------------------


def test_result_path_is_absolute_and_resolved(tmp_path, monkeypatch):
    assert agents.result_path(tmp_path) == tmp_path.resolve() / ".orch-result.json"
    (tmp_path / "sub").mkdir()
    monkeypatch.chdir(tmp_path)
    assert agents.result_path("sub") == tmp_path.resolve() / "sub" / ".orch-result.json"


def test_result_path_follows_a_symlinked_directory(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    assert agents.result_path(link) == real.resolve() / ".orch-result.json"


def test_render_result_path_has_no_default(cfg):
    (cfg.prompts_dir / "rp.md").write_text("P=$RESULT_PATH F=$RESULT_FILE")
    out = agents.render({"prompt": "rp.md"}, "r")
    assert out.startswith("P=$RESULT_PATH F=.orch-result.json")
    out = agents.render({"prompt": "rp.md"}, "r", RESULT_PATH="/x/.orch-result.json")
    assert out.startswith("P=/x/.orch-result.json F=.orch-result.json")


# --- worktree_changed (REQ-73) -------------------------------------------------------------


def test_worktree_changed_fails_closed(tmp_path, monkeypatch):
    import subprocess

    def boom_os(*a, **k):
        raise OSError("no git")

    def boom_timeout(*a, **k):
        raise subprocess.TimeoutExpired("git", 30)

    def exit128(*a, **k):
        return subprocess.CompletedProcess(a, 128, "", "fatal")

    for fake in (boom_os, boom_timeout, exit128):
        monkeypatch.setattr("beads_orch.adapters.agents.git", fake)
        assert adapters_agents.worktree_changed(tmp_path) is False


def test_worktree_changed_status_failure_is_not_changed(tmp_path, monkeypatch):
    import subprocess

    def fake(*args, **k):
        if args[0] == "rev-parse":
            return subprocess.CompletedProcess(args, 0, f"{tmp_path}\n", "")
        return subprocess.CompletedProcess(args, 1, "M x\n", "")

    monkeypatch.setattr("beads_orch.adapters.agents.git", fake)
    assert adapters_agents.worktree_changed(tmp_path) is False


def test_worktree_changed_calls_are_bounded(tmp_path, monkeypatch):
    import subprocess

    calls = []

    def spy(*args, **k):
        calls.append((args, k))
        out = f"{tmp_path}\n" if args[0] == "rev-parse" else " M x\n"
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr("beads_orch.adapters.agents.git", spy)
    assert adapters_agents.worktree_changed(tmp_path) is True
    assert [c[0][0] for c in calls] == ["rev-parse", "status"]
    for _, k in calls:
        assert k["cwd"] == tmp_path
        assert k["timeout"] == adapters_agents.GIT_CHECK_TIMEOUT_S


class _S:
    def __init__(self, sessions):
        self.sessions = sessions


@pytest.mark.parametrize("sessions", [True, False])
@pytest.mark.parametrize(
    ("family", "model", "label"),
    [
        ("claude", "opus", " [claude/opus]"),
        ("claude", None, " [claude]"),
        (None, "opus", " [/opus]"),
        (None, None, ""),
    ],
)
def test_starting_label_and_session(monkeypatch, family, model, label, sessions):
    monkeypatch.setattr("beads_orch.app.agents.tool_tier", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.adapters.agents.tool_tier", lambda *a, **k: None)
    monkeypatch.setattr(agents.strategies, "family_of", lambda tool: family)
    monkeypatch.setattr("beads_orch.app.agents.tool_model", lambda tool: model)
    monkeypatch.setattr("beads_orch.adapters.agents.tool_model", lambda tool: model)
    out = adapters_agents._starting("t", _S(sessions), "sid")
    assert out == f"starting t{label}" + (" (session sid)" if sessions else "")


def test_continue_msg_names_both_ways_and_the_path():
    msg = agents.CONTINUE_MSG.format(path="/w/.orch-result.json")
    assert "`$ORCH result`" in msg
    assert "file-writing tool to /w/.orch-result.json" in msg


def test_repair_msg_names_both_ways_and_the_path():
    msg = agents.REPAIR_MSG.format(error="E", path="/w/.orch-result.json")
    assert "E." in msg and "`$ORCH result`" in msg
    assert "replace the file /w/.orch-result.json" in msg
    assert "read it first" in msg


# ------------------------------------------------------------------ run journal (ADR-0022)


class _Strat:
    name = "spy"
    sessions = True

    def __init__(self, transcript=None, usage=None, boom=False):
        self._t, self._u, self.boom, self.usage_calls = transcript, usage, boom, 0

    def transcript(self, session, cwd, start, end):
        if self.boom:
            raise RuntimeError("secret")
        return self._t

    def usage(self, transcript, start, end):
        self.usage_calls += 1
        return self._u

    def command(self, *a):
        raise ValueError("no command")


def _run(**kw):
    from datetime import UTC, datetime

    t = datetime.now(UTC)
    base = {
        "res": {"status": "done"}, "timed_out": False, "exc": None, "returncode": 0,
        "log": "/x/log", "start": t, "end": t, "duration_s": 1.0,
    }  # fmt: skip
    return base | kw


@pytest.fixture
def lines(cfg, monkeypatch):
    got = []
    monkeypatch.setattr(agents.journal, "append_agent", lambda **kw: got.append(kw) or True)
    monkeypatch.setattr(agents.journal, "enabled", lambda: True)
    monkeypatch.setattr("beads_orch.app.agents.tool_model", lambda tool: "m")
    monkeypatch.setattr("beads_orch.adapters.agents.tool_model", lambda tool: "m")
    monkeypatch.setattr(agents.strategies, "provider_of", lambda tool: "prov")
    return got


def _journal(strat, run=None, kind="agent", tmp_path=None):
    adapters_agents._journal_run(
        "r", "r-1", "t", strat, "impl", 1, "sess", tmp_path, run or _run(), kind, False
    )


def test_strategy_call_contains_a_failing_strategy(cfg, monkeypatch):
    logged = []
    monkeypatch.setattr("beads_orch.app.agents.log", logged.append)
    monkeypatch.setattr("beads_orch.adapters.agents.log", logged.append)
    assert (
        adapters_agents._strategy_call(_Strat(boom=True), "transcript", "r-1", "s", None, 1, 2)
        is None
    )
    assert logged == ["r-1: strategy spy failed: RuntimeError"]


@pytest.mark.parametrize("kind", ["str", "dir"])
def test_non_file_transcript_counts_as_none_and_skips_usage(lines, tmp_path, kind):
    strat = _Strat(transcript=str(tmp_path) if kind == "str" else tmp_path, usage={"input": 1})
    _journal(strat)
    assert strat.usage_calls == 0
    assert lines[0]["transcript"] is None and lines[0]["usage"] is None


def test_usage_garbage_and_valid(lines, tmp_path):
    f = tmp_path / "t.jsonl"
    f.write_text("x")
    _journal(_Strat(transcript=f, usage="garbage"))
    _journal(_Strat(transcript=f, usage={"input": 3, "extra": 1}))
    assert lines[0]["usage"] is None and lines[0]["transcript"] == str(f)
    assert lines[1]["usage"] == {
        "input": 3, "cached_input": 0, "cache_write": 0, "output": 0, "models": [], "cost_usd": None
    }  # fmt: skip
    assert lines[1]["cls"] is None and lines[1]["status"] == "done" and lines[1]["exit"] == 0


def test_class_and_exit_for_timeout_and_failure(lines):
    _journal(_Strat(), _run(res=None, timed_out=True, returncode=-1), "unfinished")
    _journal(_Strat(), _run(res=None, returncode=2), "quota")
    assert (lines[0]["cls"], lines[0]["exit"]) == ("timeout", None)
    assert (lines[1]["cls"], lines[1]["exit"]) == ("quota", 2)


def test_journal_step_failure_is_logged_not_raised(lines, monkeypatch):
    logged = []
    monkeypatch.setattr("beads_orch.app.agents.log", logged.append)
    monkeypatch.setattr("beads_orch.adapters.agents.log", logged.append)

    def boom(**kw):
        raise OSError("x")

    monkeypatch.setattr(agents.journal, "append_agent", boom)
    _journal(_Strat())
    assert logged == ["r-1: journal failed: OSError"]


def test_journal_off_calls_no_strategy_method(cfg, monkeypatch):
    monkeypatch.setattr(agents.journal, "enabled", lambda: False)
    strat = _Strat(boom=True)
    _journal(strat)  # would log a failure if transcript were called
    assert strat.usage_calls == 0


def test_early_strategy_failure_writes_one_tool_line(lines, monkeypatch):
    monkeypatch.setitem(cfg_tools := {}, "t", {"cmd": ["x"]})
    monkeypatch.setattr(agents.C, "tools", cfg_tools, raising=False)
    monkeypatch.setattr(agents, "tool_strategy", lambda tool: "spy")
    monkeypatch.setitem(agents.hooks.STRATEGIES, "spy", _Strat(boom=True))
    ok, res, meta = agents.run_agent("r", "t", "p", "/w", "r-1", role="impl", attempt=2)
    assert (ok, res) == (False, None) and meta["kind"] == "tool" and meta["session"] is None
    (line,) = lines
    assert line["cls"] == "tool" and line["attempt"] == 2 and line["role"] == "impl"
    assert line["exit"] is None and line["log"] is None
    assert line["transcript"] is None and line["session"] is None
    assert line["duration_s"] == 0.0 and line["start"] == line["end"] and line["rerun"] is False


def _guard_cfg(tmp_path, monkeypatch, extra):
    from beads_orch.app import approval

    (tmp_path / "orch.toml").write_text(
        TOML.replace('base_branch = "develop"', f'base_branch = "develop"\n{extra}')
    )
    (tmp_path / "p").mkdir(exist_ok=True)
    c = Config().load(tmp_path / "orch.toml")
    for mod in (agents, config, approval):
        monkeypatch.setattr(mod, "C", c)


def _owned(keep, db="r"):
    issue = {"labels": ["security-sensitive", "x", "role:worker", "ready-to-merge"]}
    return agents.guarded_state(issue, keep, db)[2]


@pytest.mark.parametrize("keep", [True, False])
def test_req131_a_policy_labels_are_guarded(tmp_path, monkeypatch, keep):
    _guard_cfg(tmp_path, monkeypatch, 'require_approval = "policy"')
    owned = _owned(keep)
    assert "security-sensitive" in owned
    assert "x" not in owned
    assert ("role:worker" in owned) is (not keep)


def test_req131_a_custom_policy_labels(tmp_path, monkeypatch):
    _guard_cfg(
        tmp_path,
        monkeypatch,
        'require_approval = "policy"\n[repos.r.approval]\nlabels = ["needs-security"]',
    )
    issue = {"labels": ["needs-security", "security-sensitive"]}
    assert agents.guarded_state(issue, True, "r")[2] == {"needs-security"}


@pytest.mark.parametrize("value", ["true", "false"])
def test_req131_b_other_modes_keep_the_guarded_set(tmp_path, monkeypatch, value):
    _guard_cfg(tmp_path, monkeypatch, f"require_approval = {value}")
    today = agents.guarded_state(
        {"labels": ["security-sensitive", "x", "role:worker", "ready-to-merge"]}, False
    )
    assert "security-sensitive" not in _owned(False)
    assert _owned(False) == today[2]
    assert "security-sensitive" not in _owned(True)


def test_req131_b_no_db_is_the_old_set(cfg):
    assert "security-sensitive" not in _owned(False, None)


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"orch": ' {"v": 1} '}, ' {"v": 1} '),
        ({"orch": {"z": "é", "a": 1}}, '{"a":1,"z":"é"}'),
        ({}, ""),
        (None, ""),
        ({"orch": None}, ""),
        ({"orch": 1}, ""),
        ({"orch": []}, ""),
    ],
)
def test_req20_guard_snapshots_orch_metadata(metadata, expected):
    snapshot = agents.guarded_state({"metadata": metadata}, False)
    assert snapshot == ("", "", frozenset(), expected, None)


@pytest.mark.parametrize(
    ("old", "current", "expected"),
    [
        ('{"old":1}', '{"agent":2}', ("--set-metadata", 'orch={"old":1}')),
        ("", '{"agent":2}', ("--unset-metadata", "orch")),
        ('{"old":1}', "", ("--set-metadata", 'orch={"old":1}')),
    ],
    ids=["changed", "added", "removed"],
)
def test_req20_agent_rewrites_the_record(tmp_path, monkeypatch, old, current, expected):
    _guard_cfg(tmp_path, monkeypatch, "require_approval = false")
    before = agents.guarded_state({"metadata": {"orch": old}}, False, "r")
    monkeypatch.setattr(agents, "issue", lambda *a: {"metadata": {"orch": current}})
    calls = []
    monkeypatch.setattr(beads, "bd", lambda *a: calls.append(a))

    line = agents.restore_ticket("r", "r-1", before, False)

    assert calls == [("r", "update", "r-1", *expected)]
    assert line == "Agent changed orch metadata changed; orch restored them"
    for value in (old, current):
        if value:
            assert value not in line


@pytest.mark.parametrize("orch", ["", '{"v":1}'])
def test_req20_unchanged_orch_metadata_needs_no_write(tmp_path, monkeypatch, orch):
    _guard_cfg(tmp_path, monkeypatch, "require_approval = false")
    ticket = {"metadata": {"orch": orch}}
    before = agents.guarded_state(ticket, False, "r")
    monkeypatch.setattr(agents, "issue", lambda *a: ticket)
    calls = []
    monkeypatch.setattr(beads, "bd", lambda *a: calls.append(a))

    assert agents.restore_ticket("r", "r-1", before, False) is None
    assert calls == []


# --- run_agent records the seen policy labels (ADR-0024 A2, REQ-131 c) -----------------------


class _CmdStrat(_Strat):
    def command(self, *a):
        return ["x"]


def _snapshot_run(tmp_path, monkeypatch, extra, labels, kinds=("agent",), fail=None):
    """Drive run_agent with everything after the snapshot faked; returns the run_agent kwargs."""
    _guard_cfg(tmp_path, monkeypatch, extra)
    monkeypatch.setattr(agents.C, "tools", {"t": {"cmd": ["x"]}}, raising=False)
    monkeypatch.setattr(agents, "tool_strategy", lambda tool: "spy")
    monkeypatch.setitem(agents.hooks.STRATEGIES, "spy", _CmdStrat())
    monkeypatch.setattr(agents, "result_path", lambda cwd: tmp_path / ".orch-result.json")

    def fake_issue(db, tid):
        if fail:
            raise fail
        return {"labels": labels}

    queue = list(kinds)
    monkeypatch.setattr(agents, "issue", fake_issue)
    monkeypatch.setattr("beads_orch.adapters.agents._strategy_env", lambda strategy: {})
    monkeypatch.setattr("beads_orch.app.agents._strategy_env", lambda strategy: {})
    monkeypatch.setattr("beads_orch.adapters.agents._starting", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.agents._starting", lambda *a: None)
    monkeypatch.setattr(
        agents, "_run_once", lambda *a: _run(result_error=None, leftovers=[], restored="", ok=True)
    )
    monkeypatch.setattr(agents, "_classify_run", lambda *a: (queue.pop(0), None, None))
    monkeypatch.setattr("beads_orch.adapters.agents._journal_run", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.agents._journal_run", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.agents.log", lambda m: None)
    monkeypatch.setattr("beads_orch.adapters.agents.log", lambda m: None)


POLICY = 'require_approval = "policy"'


@pytest.mark.parametrize("keep", [False, True])
def test_req131_c_run_agent_records_the_seen_policy_labels(tmp_path, monkeypatch, keep):
    _snapshot_run(tmp_path, monkeypatch, POLICY, ["security-sensitive", "x"])
    s = {"tickets": {}, "index": {}}
    agents.run_agent("r", "t", "p", tmp_path, "r-1", keep_role_labels=keep, s=s)
    assert s["tickets"]["r:r-1"]["policy_labels_seen"] == ["security-sensitive"]


def test_req131_c_a_failed_snapshot_records_nothing(tmp_path, monkeypatch):
    import subprocess

    err = subprocess.CalledProcessError(1, "bd")
    _snapshot_run(tmp_path, monkeypatch, POLICY, [], fail=err)
    s = {"tickets": {}, "index": {}}
    agents.run_agent("r", "t", "p", tmp_path, "r-1", s=s)
    assert s == {"tickets": {}, "index": {}}


def test_req131_c_without_s_note_seen_is_not_called(tmp_path, monkeypatch):
    _snapshot_run(tmp_path, monkeypatch, POLICY, ["security-sensitive"])

    def boom(*a):
        raise AssertionError("note_seen called")

    monkeypatch.setattr(agents.approval, "note_seen", boom)
    agents.run_agent("r", "t", "p", tmp_path, "r-1")


def test_req131_c_mode_false_leaves_s_alone(tmp_path, monkeypatch):
    _snapshot_run(tmp_path, monkeypatch, "require_approval = false", ["security-sensitive"])
    s = {"tickets": {}, "index": {}}
    agents.run_agent("r", "t", "p", tmp_path, "r-1", s=s)
    assert s == {"tickets": {}, "index": {}}


def test_req131_c_the_continuation_run_records_nothing_more(tmp_path, monkeypatch):
    _snapshot_run(
        tmp_path, monkeypatch, POLICY, ["security-sensitive"], kinds=("protocol", "agent")
    )
    calls = []
    monkeypatch.setattr(agents.approval, "note_seen", lambda *a: calls.append(a))
    s = {"tickets": {}, "index": {}}
    _, _, meta = agents.run_agent("r", "t", "p", tmp_path, "r-1", s=s)
    assert meta["continued"] == "protocol"
    assert len(calls) == 1


def test_req131_c_every_run_agent_call_in_kinds_passes_s():
    import ast

    pkg = Path(beads_orch.__file__).parent / "app" / "kinds"
    calls = [
        n
        for src in sorted(pkg.glob("*.py"))
        for n in ast.walk(ast.parse(src.read_text()))
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "run_agent"
    ]
    assert len(calls) == 7
    for c in calls:
        assert any(k.arg == "s" for k in c.keywords)


@pytest.mark.req("REQ-277")
def test_req277_ran_during_aware_non_utc_and_non_datetime():
    from datetime import timezone

    start = datetime(2025, 1, 1, 12, tzinfo=UTC)
    agents._reset_runs(
        start, [(datetime(2025, 1, 1, 12, 30, tzinfo=UTC), datetime(2025, 1, 1, 13, tzinfo=UTC))]
    )
    plus2 = timezone(timedelta(hours=2))
    assert agents.ran_during(datetime(2025, 1, 1, 14, 45, tzinfo=plus2)) is True  # 12:45 UTC
    assert agents.ran_during(datetime(2025, 1, 1, 16, 0, tzinfo=plus2)) is False  # 14:00 UTC
    assert agents.ran_during(datetime(2025, 1, 1, 13, 45, tzinfo=plus2)) is True  # 11:45, early
    for bad in (5, "2025-01-01T16:00:00Z", object()):
        assert agents.ran_during(bad) is True  # type: ignore[arg-type]


@pytest.mark.req("REQ-277")
def test_req277_concurrent_runs_all_record_start_and_end(tmp_path, monkeypatch):
    import threading
    import time

    @contextmanager
    def temp_context(*args):
        yield tmp_path

    monkeypatch.setattr(agents, "run_temp", temp_context)
    monkeypatch.setattr(agents, "run_root", lambda: tmp_path)
    monkeypatch.setattr(agents, "temp_env", lambda path: {})
    agents._reset_runs(datetime.now(UTC) - timedelta(hours=1), [])
    inside = threading.Barrier(5)
    during: list[bool] = []

    def slow(*args, **kwargs):
        inside.wait(timeout=10)  # all five are running at once
        during.append(agents.ran_during(datetime.now(UTC)))
        time.sleep(0.05)
        return (True, {}, {})

    monkeypatch.setattr(agents, "_run_agent", slow)
    threads = [
        threading.Thread(target=agents.run_agent, args=("r", "t", "p", tmp_path, f"r-{n}"))
        for n in range(5)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert during == [True] * 5
    assert len(agents._RUNS) == 5
    assert all(s is not None and e is not None and s <= e for s, e in agents._RUNS)
