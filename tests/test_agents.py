"""Prompt rendering: $ORCH is the orch-agent wrapper name, nothing of orch's Python (ADR-0007)."""

from __future__ import annotations

from pathlib import Path

import pytest

import beads_orch
from beads_orch import agents, config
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


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    c = Config().load(tmp_path / "orch.toml")
    monkeypatch.setattr(agents, "C", c)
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


def _repo(path):
    import subprocess

    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def test_worktree_changed_untracked_and_clean(tmp_path):
    repo = _repo(tmp_path / "repo")
    assert agents.worktree_changed(repo) is False
    (repo / "f.txt").write_text("x")
    assert agents.worktree_changed(repo) is True


def test_worktree_changed_subdir_and_plain_dir_are_not_changed(tmp_path):
    repo = _repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    (repo / "sub" / "f.txt").write_text("x")
    assert agents.worktree_changed(repo / "sub") is False
    plain = tmp_path / "plain"
    plain.mkdir()
    assert agents.worktree_changed(plain) is False


def test_worktree_changed_fails_closed(tmp_path, monkeypatch):
    import subprocess

    def boom_os(*a, **k):
        raise OSError("no git")

    def boom_timeout(*a, **k):
        raise subprocess.TimeoutExpired("git", 30)

    def exit128(*a, **k):
        return subprocess.CompletedProcess(a, 128, "", "fatal")

    for fake in (boom_os, boom_timeout, exit128):
        monkeypatch.setattr(agents, "git", fake)
        assert agents.worktree_changed(tmp_path) is False


def test_worktree_changed_status_failure_is_not_changed(tmp_path, monkeypatch):
    import subprocess

    def fake(*args, **k):
        if args[0] == "rev-parse":
            return subprocess.CompletedProcess(args, 0, f"{tmp_path}\n", "")
        return subprocess.CompletedProcess(args, 1, "M x\n", "")

    monkeypatch.setattr(agents, "git", fake)
    assert agents.worktree_changed(tmp_path) is False


def test_worktree_changed_calls_are_bounded(tmp_path, monkeypatch):
    import subprocess

    calls = []

    def spy(*args, **k):
        calls.append((args, k))
        out = f"{tmp_path}\n" if args[0] == "rev-parse" else " M x\n"
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(agents, "git", spy)
    assert agents.worktree_changed(tmp_path) is True
    assert [c[0][0] for c in calls] == ["rev-parse", "status"]
    for _, k in calls:
        assert k["cwd"] == tmp_path
        assert k["timeout"] == agents.GIT_CHECK_TIMEOUT_S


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
    monkeypatch.setattr(agents.strategies, "family_of", lambda tool: family)
    monkeypatch.setattr(agents, "tool_model", lambda tool: model)
    out = agents._starting("t", _S(sessions), "sid")
    assert out == f"starting t{label}" + (" (session sid)" if sessions else "")


@pytest.mark.e2e
def test_run_agent_start_line_shows_the_family_default(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    for tool in ("fake", "qwen"):
        text = text.replace(f"[tools.{tool}]\n", f'[tools.{tool}]\nagent = "claude-code"\n', 1)
    toml.write_text(text, encoding="utf-8")
    tid = ws.bd(
        "csaf-toolkit", "create", "Start", "-t", "task", "-l", "role:impl-simple", "-d",
        "TEST: true", "-p", "1",
    )["id"]  # fmt: skip
    out = ws.orch("run", "--max", "1")
    assert f"{tid} (csaf-toolkit): starting qwen [claude] (session " in out


def test_continue_msg_names_both_ways_and_the_path():
    msg = agents.CONTINUE_MSG.format(path="/w/.orch-result.json")
    assert "`$ORCH result`" in msg
    assert "file-writing tool to /w/.orch-result.json" in msg


def test_repair_msg_names_both_ways_and_the_path():
    msg = agents.REPAIR_MSG.format(error="E", path="/w/.orch-result.json")
    assert "E." in msg and "`$ORCH result`" in msg
    assert "replace the file /w/.orch-result.json" in msg
    assert "read it first" in msg
