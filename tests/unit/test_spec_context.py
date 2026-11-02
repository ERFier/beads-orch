"""`orch spec-context`: the agent context of a repo for Spec Kit and OpenSpec (REQ-469, REQ-471)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch import cli, config, openspec, speckit
from beads_orch.config import Config


def load(monkeypatch, tmp_path, repo_extra="", prompts=None):
    head = '[workspace]\nsystem_repo = "s"\n'
    if prompts:
        head += 'prompts_dir = "p"\n'
    (tmp_path / "orch.toml").write_text(
        head + '[repos.s]\npath = "s"\nbase_branch = "main"\n' + repo_extra + "[roles]\n"
    )
    c = Config().load(tmp_path / "orch.toml")
    for mod in (cli, speckit, openspec, config):
        monkeypatch.setattr(mod, "C", c)
    return c


def run(fmt, repo=None, cmd=cli.cmd_spec_context):
    return cmd(SimpleNamespace(repo=repo, format=fmt))


EXTRA = 'adr_dir = "doc/decisions"\ntest_command = "make check"\n'


def test_req469_openspec_context_from_orch_toml(monkeypatch, tmp_path, capsys):
    load(monkeypatch, tmp_path, EXTRA)
    assert run("openspec") == 0
    out = capsys.readouterr().out
    assert out.startswith("schema: spec-driven")
    ctx = out.split("context: |")[1].split("\nrules:")[0]
    for word in ("AGENTS.md", "doc/decisions", "make check", "main"):
        assert word in ctx
    rules = out.split("\nrules:")[1]
    for topic in ("proposal", "specs", "design", "tasks"):
        assert f"\n  {topic}:" in rules


def test_req469_rules_carry_conventions(monkeypatch, tmp_path, capsys):
    load(monkeypatch, tmp_path, EXTRA)
    run("openspec")
    out = capsys.readouterr().out
    ctx, rules = out.split("\nrules:")
    assert "/opsx:apply" in ctx and "/opsx:archive" in ctx
    for text in ("Candidates:", "one ADR per change", "Verify", "Workflow follow-up", "--strict"):
        assert text in rules


def test_req469_speckit_output_unchanged(monkeypatch, tmp_path, capsys):
    load(monkeypatch, tmp_path, EXTRA)
    run("speckit")
    assert capsys.readouterr().out == speckit.constitution("s")


def test_req469_value_with_line_break(monkeypatch, tmp_path, capsys):
    load(monkeypatch, tmp_path, 'test_command = "make lint\\nmake test\\r\\nmake x"\n')
    run("openspec")
    out = capsys.readouterr().out
    assert "make lint make test make x" in out
    ctx = out.split("context: |\n")[1].split("\nrules:")[0]
    assert all(line.startswith("  ") for line in ctx.splitlines() if line)


def test_req469_override_in_prompts_dir(monkeypatch, tmp_path, capsys):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "openspec-config.yaml").write_text("schema: x\ncontext: |\n  $REPO $BASE\n")
    load(monkeypatch, tmp_path, prompts=True)
    run("openspec")
    assert capsys.readouterr().out == "schema: x\ncontext: |\n  s main\n"


def test_req469_unknown_repo_or_format(monkeypatch, tmp_path, capsys):
    load(monkeypatch, tmp_path)
    assert run("openspec", repo="nope") == 2
    assert capsys.readouterr().out == ""
    with pytest.raises(SystemExit) as e:
        cli.build_parser().parse_args(["spec-context", "--format", "word"])
    assert e.value.code == 2
    assert capsys.readouterr().out == ""


def test_req471_alias_output(monkeypatch, tmp_path, capsys):
    load(monkeypatch, tmp_path, EXTRA)
    run("speckit")
    expected = capsys.readouterr().out
    assert cli.cmd_spec_constitution(SimpleNamespace(repo=None)) == 0
    got = capsys.readouterr()
    assert got.out == expected
    assert "spec-context --format speckit" in got.err
