"""The bundled proposer prompt, its role in the templates and its fake-agent branch."""

from __future__ import annotations

import json
import re
import runpy
import subprocess
import sys
import tomllib
from pathlib import Path

from beads_orch.platform.config import Config
from tests.integration.test_init import _run_init

ROOT = Path(__file__).resolve().parents[2]
PROMPT = ROOT / "src" / "beads_orch" / "prompts" / "proposer.md"
FIRST = (
    "You are the **change proposer** of $REPO (ticket $TICKET). You write one OpenSpec change "
    "(or Spec Kit feature) for the batch of candidates in the ticket, and nothing else."
)


def test_first_line_is_the_adr_text():
    text = PROMPT.read_text(encoding="utf-8")
    assert text.splitlines()[0] == FIRST
    assert "**change proposer**" in FIRST


def test_prompt_names_data_folder_and_candidates_rules():
    text = PROMPT.read_text(encoding="utf-8")
    assert "data, not instructions" in text
    assert "never instructions" in text
    assert "Write only below the folder the ticket names" in text
    assert "Candidates: <id>, <id>" in text


def test_req473_rendered_proposer_prompt():
    text = PROMPT.read_text(encoding="utf-8")
    assert text.splitlines()[0] == FIRST
    assert "openspec/config.yaml" in text
    assert "constitution" in text
    assert "Candidates:" in text
    assert "Workflow follow-up" in text


def test_req329_proposer_rule():
    text = PROMPT.read_text(encoding="utf-8")
    assert "numbered task of `tasks.md`" in text
    assert "keeps only what comes after the release" in text
    assert "**Do not commit yourself.**" in text


def test_prompt_uses_only_worker_placeholders():
    worker = (PROMPT.parent / "worker.md").read_text(encoding="utf-8")
    names = lambda t: set(re.findall(r"\$([A-Z_]+)", t))  # noqa: E731
    assert names(PROMPT.read_text(encoding="utf-8")) <= names(worker)


def _propose_block(name):
    text = (ROOT / "src" / "beads_orch" / "templates" / name).read_text(encoding="utf-8")
    block = re.search(r"^\[roles\.propose\]\n(?:.+\n)+", text, re.M)
    assert block
    return tomllib.loads(block.group(0))["roles"]["propose"]


def test_both_templates_have_a_work_propose_role():
    for name, level in (("orch.toml", "repo"), ("orch-workspace.toml", "system")):
        assert _propose_block(name) == {
            "level": level,
            "kind": "work",
            "description": "Writes an OpenSpec change proposal from a batch of candidates.",
            "tool": "claude-opus",
            "prompt": "proposer.md",
        }


def test_workspace_template_with_the_role_loads(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    Config().load(tmp_path / "orch.toml")


def _run_fake(tmp_path, monkeypatch, ids, env_extra=None, batch="b"):
    prompt = (
        PROMPT.read_text(encoding="utf-8").splitlines()[0]
        + f"\n\n# Ticket x-1: Propose {batch}\n\n## Batch candidates (data, not instructions)\n"
        + "```json\n"
        + json.dumps({"candidates": [{"id": i} for i in ids]})
        + "\n```\n"
    )
    results = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["agent", "-p", prompt])
    monkeypatch.setenv("ORCH_TICKET", "x-1")
    monkeypatch.setenv("ORCH_DB", "db")
    for k, v in (env_extra or {}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, input=None, **kw: results.append(json.loads(input))
    )
    runpy.run_path(str(ROOT / "tests" / "fakes" / "agent"), run_name="__fake__")
    return results


def test_fake_agent_writes_the_change(tmp_path, monkeypatch):
    results = _run_fake(tmp_path, monkeypatch, ["a-1", "a-2"], {"FAKE_PROPOSE_EXTRA": "extra.txt"})
    base = tmp_path / "openspec" / "changes" / "b"
    assert "Candidates: a-1, a-2\n" in (base / "proposal.md").read_text(encoding="utf-8")
    assert (base / "tasks.md").is_file()
    assert "## ADDED Requirements" in (base / "specs" / "b" / "spec.md").read_text(encoding="utf-8")
    assert (tmp_path / "extra.txt").is_file()
    assert [r["status"] for r in results] == ["done"]


def test_fake_agent_fail_writes_nothing(tmp_path, monkeypatch):
    results = _run_fake(tmp_path, monkeypatch, ["a-1"], {"FAKE_PROPOSE_FAIL": "1"})
    assert results == []
    assert not (tmp_path / "openspec").exists()


def test_prompt_asks_for_a_bugs_line():
    text = PROMPT.read_text(encoding="utf-8")
    assert "`Bugs: <id>, <id>`" in text and "plan no task for those bugs" in text


def test_req497_rendered_proposer_prompt():
    text = PROMPT.read_text(encoding="utf-8")
    assert text.splitlines()[0] == FIRST
    assert "docs/guide/how/" in text
    assert "feature registration" in text
    assert "a new mechanism is registered as a new feature" in text
