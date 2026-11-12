"""`orch spec-context`: the agent context of a repo for Spec Kit and OpenSpec (REQ-469, REQ-471)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.adapters import openspec, speckit
from beads_orch.app.cli import parser, work
from beads_orch.platform import config
from beads_orch.platform.config import Config
from tests.cli_modules import having as cli_having


def load(monkeypatch, tmp_path, repo_extra="", prompts=None):
    head = '[workspace]\nsystem_repo = "s"\n'
    if prompts:
        head += 'prompts_dir = "p"\n'
    (tmp_path / "orch.toml").write_text(
        head + '[repos.s]\npath = "s"\nbase_branch = "main"\n' + repo_extra + "[roles]\n"
    )
    c = Config().load(tmp_path / "orch.toml")
    for mod in (*cli_having("C"), speckit, openspec, config):
        monkeypatch.setattr(mod, "C", c)
    return c


def run(fmt, repo=None, cmd=work.cmd_spec_context):
    return cmd(SimpleNamespace(repo=repo, format=fmt, write=False, force=False))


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


@pytest.mark.parametrize("fmt", ["openspec", "speckit"])
def test_req469_no_placeholder_without_schemas_dir(monkeypatch, tmp_path, capsys, fmt):
    load(monkeypatch, tmp_path, EXTRA)
    run(fmt)
    out = capsys.readouterr().out
    assert "(the repo's" not in out
    assert "schemas in" not in out and "Interchange formats live in" not in out


@pytest.mark.parametrize("fmt", ["openspec", "speckit"])
def test_req469_schemas_dir_named_when_set(monkeypatch, tmp_path, capsys, fmt):
    load(monkeypatch, tmp_path, EXTRA + 'schemas_dir = "doc/schemas"\n')
    run(fmt)
    out = capsys.readouterr().out
    assert "doc/schemas" in out
    assert "(the repo's" not in out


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


@pytest.mark.parametrize(
    ("extra", "clause", "sentence"),
    [
        ("", "", "Interchange formats come with examples"),
        (
            'schemas_dir = "doc/schemas"\n',
            " and the schemas in doc/schemas",
            "Interchange formats live in doc/schemas with examples",
        ),
    ],
)
def test_req469_override_clause_placeholders(
    monkeypatch, tmp_path, capsys, extra, clause, sentence
):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "openspec-config.yaml").write_text("context: |\n  ok$SCHEMAS_CLAUSE.\n")
    (tmp_path / "p" / "constitution.md").write_text("### III\n$FORMATS_SENTENCE that tests.\n")
    load(monkeypatch, tmp_path, EXTRA + extra, prompts=True)
    run("openspec")
    assert capsys.readouterr().out == f"context: |\n  ok{clause}.\n"
    run("speckit")
    assert capsys.readouterr().out == f"### III\n{sentence} that tests.\n"


def test_req469_unknown_repo_or_format(monkeypatch, tmp_path, capsys):
    load(monkeypatch, tmp_path)
    assert run("openspec", repo="nope") == 2
    assert capsys.readouterr().out == ""
    with pytest.raises(SystemExit) as e:
        parser.build_parser().parse_args(["spec-context", "--format", "word"])
    assert e.value.code == 2
    assert capsys.readouterr().out == ""


def test_req471_alias_output(monkeypatch, tmp_path, capsys):
    load(monkeypatch, tmp_path, EXTRA)
    run("speckit")
    expected = capsys.readouterr().out
    assert work.cmd_spec_constitution(SimpleNamespace(repo=None)) == 0
    got = capsys.readouterr()
    assert got.out == expected
    assert "spec-context --format speckit" in got.err


GEN = "schema: spec-driven\n\ncontext: |\n  gen\n\nrules:\n  proposal:\n    - gen\n"


def test_req470_other_keys_kept():
    old = "schema: custom\n# keep me\nextra: 1\n"
    out = openspec.merge_config(old, GEN, force=False)
    assert out.startswith(old)
    assert out.count("schema:") == 1
    assert "context: |\n  gen\n" in out and "\nrules:\n" in out


def test_req470_existing_context_refused():
    with pytest.raises(ValueError, match="context"):
        openspec.merge_config("schema: x\ncontext: |\n  mine\n", GEN, force=False)


def test_req470_forced_replacement():
    old = "schema: x\ncontext: |\n  mine\n\nrules:\n  old: 1\nextra: 1\n"
    out = openspec.merge_config(old, GEN, force=True)
    assert "mine" not in out and "old: 1" not in out
    assert out.startswith("schema: x\nextra: 1\n")
    assert out.count("schema:") == 1 and "  gen\n" in out


def test_req470_too_large():
    old = "extra: " + "x" * openspec.MAX_CONFIG_BYTES + "\n"
    with pytest.raises(ValueError, match="51200"):
        openspec.merge_config(old, GEN, force=False)


def test_req470_crlf_without_final_newline_kept_byte_for_byte():
    old = "schema: custom\r\n# keep\r\nextra: 1"
    out = openspec.merge_config(old, GEN, force=False)
    assert out.startswith(old)
    assert out.count("schema:") == 1
    assert "\ncontext: |\n  gen\n" in out and "\nrules:\n" in out


def test_req470_indented_and_commented_context_are_not_keys():
    old = "schema: x\nextra:\n  context: nested\n  rules: nested\n# context: comment\n#rules:\n"
    out = openspec.merge_config(old, GEN, force=False)
    assert out.startswith(old)
    assert out.count("\ncontext: |\n") == 1 and out.count("\nrules:\n") == 1
    forced = openspec.merge_config(old, GEN, force=True)
    assert forced.startswith(old)


def test_req470_flow_style_multiline_key_kept_unchanged():
    old = "schema: x\nflow: {a: 1,\n  context: 2,\n  rules: [\n    b,\n  ]}\nlist: [\n  a,\n]\n"
    for force in (False, True):
        out = openspec.merge_config(old, GEN, force=force)
        assert out.startswith(old)
        assert out.count("\ncontext: |\n") == 1


def test_req470_size_limit_boundary():
    base = openspec.merge_config("extra: \n", GEN, force=False)
    pad = openspec.MAX_CONFIG_BYTES - len(base.encode("utf-8"))
    assert pad > 0
    out = openspec.merge_config("extra: " + "x" * pad + "\n", GEN, force=False)
    assert len(out.encode("utf-8")) == openspec.MAX_CONFIG_BYTES
    with pytest.raises(ValueError, match="51200"):
        openspec.merge_config("extra: " + "x" * (pad + 1) + "\n", GEN, force=False)
