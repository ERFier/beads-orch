"""Generated references describe bundled sources without running commands (ADR-0058)."""

from __future__ import annotations

import argparse
import ast
import importlib.util
import re
import string
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app.cli import common as cli
from beads_orch.app.cli import parser as cli_parser
from beads_orch.platform import hooks
from tests.cli_modules import patch_cli

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "orch_reference", ROOT / "docs/_ext/orch_reference.py"
)
assert SPEC is not None and SPEC.loader is not None
reference = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reference)


def templates() -> dict[str, str]:
    return {
        name: (ROOT / "src/beads_orch/templates" / name).read_text(encoding="utf-8")
        for name in ("orch.toml", "orch-workspace.toml")
    }


def test_req309_cli_reference() -> None:
    parser = cli_parser.build_parser()
    output = reference.cli_markdown(parser)
    sections = [line[3:] for line in output.splitlines() if line.startswith("## ")]
    assert sections[0] == "Global options"
    assert sections[1:] == sorted(sections[1:])

    def check(p: argparse.ArgumentParser, prefix: str = "") -> None:
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                helps = {a.dest: a.help for a in action._choices_actions}
                for name, child in action.choices.items():
                    path = f"{prefix} {name}".strip()
                    if name in cli.HIDDEN_COMMANDS:
                        assert reference.md_escape(path) not in sections
                        continue
                    assert reference.md_escape(path) in sections
                    section = output.split("## " + reference.md_escape(path) + "\n", 1)[1]
                    section = section.split("\n## ", 1)[0]
                    assert reference.md_escape(child.format_usage().strip()) in section
                    assert reference.md_escape(helps.get(name, "")) in section
                    check(child, path)
            else:
                if action.help == argparse.SUPPRESS:
                    continue
                section_name = reference.md_escape(prefix) if prefix else "Global options"
                section = output.split("## " + section_name + "\n", 1)[1].split("\n## ", 1)[0]
                for option in action.option_strings or [str(action.metavar or action.dest)]:
                    assert reference.md_escape(option) in section
                if action.help:
                    help_text = p._get_formatter()._expand_help(action)
                    assert reference.md_escape(help_text).replace("\n", "\n    ") in section

    check(parser)
    stand_in = argparse.ArgumentParser()
    stand_in.add_argument("--example", help="pipe | <x> `code` [link] \\\n# heading\n::: directive")
    escaped = reference.cli_markdown(stand_in)
    assert "pipe \\| \\<x\\> \\`code\\` \\[link\\] \\\\" in escaped
    assert "\n    \\# heading\n    \\::: directive" in escaped
    assert reference.md_escape("\\[]|<>`\n# heading\n::: directive") == (
        "\\\\\\[\\]\\|\\<\\>\\`\n\\# heading\n\\::: directive"
    )


def test_req309_guide_link_of_a_command() -> None:
    feature = hooks.Feature(
        name="expedite",
        since="0.1.0",
        keys=(),
        docs="docs/guide/how/dispatch-order.md, docs/reference/cli.md",
        summary="Dispatch order",
        commands=("expedite", "unexpedite"),
    )
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers()
    expedite = commands.add_parser("expedite")
    expedite.add_subparsers().add_parser("show")
    commands.add_parser("unexpedite")
    output = reference.cli_markdown(parser, features=[feature])
    for name in feature.commands:
        section = output.split(f"## {name}\n", 1)[1].split("\n## ", 1)[0]
        assert "Guide: [Dispatch order](/docs/guide/how/dispatch-order.md)" in section
    subcommand = output.split("## expedite show\n", 1)[1].split("\n## ", 1)[0]
    assert "Guide:" not in subcommand


@pytest.mark.parametrize("section", ["general", "repos.$repo", "tools.example"])
def test_req310_guide_column(section: str) -> None:
    path = re.sub(r"^(repos|tools)\.[^.]+", r"\1.*", section)
    feature = hooks.Feature(
        name="expedite",
        since="0.1.0",
        keys=(),
        docs="docs/guide/how/dispatch-order.md",
        summary="Dispatch order",
        tunes=(f"{path}.wip_limit",),
    )
    output = reference.config_markdown(
        {"example": f"[{section}]\nwip_limit = 2\n"}, features=[feature]
    )
    assert "| Key | Default or example | Comment | Optional | Scopes | Guide |" in output
    row = next(line for line in output.splitlines() if line.startswith("| wip_limit |"))
    assert row.endswith("| [Dispatch order](/docs/guide/how/dispatch-order.md) |")


def test_req310_key_of_no_feature() -> None:
    output = reference.config_markdown({"example": "[workspace]\nsystem_repo = 'repo'\n"})
    row = next(line for line in output.splitlines() if line.startswith("| system_repo |"))
    assert row.endswith("| workspace | - |")


def test_req311_role_prompt() -> None:
    prompt = (ROOT / "src/beads_orch/prompts/reviewer.md").read_text(encoding="utf-8")
    feature = hooks.Feature(
        name="review",
        since="0.1.0",
        keys=(),
        docs="docs/guide/how/review.md",
        summary="Review",
        prompts=("reviewer.md",),
    )
    output = reference.prompts_markdown({"reviewer.md": prompt}, features=[feature])
    assert "| File | First line | Guide |" in output
    assert (
        f"| reviewer.md | {reference.md_escape(prompt.splitlines()[0])} "
        "| [Review](/docs/guide/how/review.md) |"
    ) in output


def test_req311_input_fragment() -> None:
    prompt = (ROOT / "src/beads_orch/prompts/spec-delta.md").read_text(encoding="utf-8")
    output = reference.prompts_markdown({"spec-delta.md": prompt})
    assert "| spec-delta.md | input fragment | - |" in output


def test_req310_config_reference() -> None:
    sources = templates()
    output = reference.config_markdown(sources)
    general = output.split("### \\[general\\]\n", 1)[1].split("\n### ", 1)[0]
    assert (
        "| wip_limit | 2 | new work waits while more tickets are in review or merge; 0 = off "
        "| yes | team, workspace |" in general
    )
    assert "| Key | Default or example | Comment | Optional | Scopes |" in general
    assert "| system_repo | $repo | this repo is the whole workspace | no | workspace |" in output
    rows = [line for line in output.splitlines() if line.startswith("| ")][2:]
    # Every bundled template key is in the catalog, even when it has no guide.
    assert all(row.split(" | ")[-2] != "-" for row in rows)
    stand_in = reference.config_markdown(
        {"example": '# [secrets]\n# keyring_service = "x"\nactive = "y#z" # comment'}
    )
    assert "### \\[secrets\\]\n" in stand_in
    assert '| keyring_service | "x" |  | yes | ' in stand_in
    assert '| active | "y#z" | comment | yes | ' in stand_in

    def check(table: dict, section: str, text: str) -> None:
        for key, value in table.items():
            if isinstance(value, dict):
                check(value, f"{section}.{key}".strip("."), text)
            else:
                # The rendered repo name is a placeholder in the unrendered reference.
                source_section = section.replace("repos.proj", "repos.$repo")
                heading = "### " + reference.md_escape(f"[{source_section}]") + "\n"
                block = text.split(heading, 1)[1].split("\n### ", 1)[0]
                assert f"| {reference.md_escape(key)} |" in block

    for name, source in sources.items():
        rendered = string.Template(source).safe_substitute(
            repo='"proj"', base_branch='"main"', test_command='"pytest"'
        )
        check(tomllib.loads(rendered), "", reference.config_markdown({name: source}))


def test_req311_prompt_reference() -> None:
    prompts = {
        p.name: p.read_text(encoding="utf-8")
        for p in (ROOT / "src/beads_orch/prompts").glob("*.md")
    }
    output = reference.prompts_markdown(prompts)
    rows = output.splitlines()[2:]
    assert len(rows) == len(prompts)
    for name, prompt in prompts.items():
        first = prompt.splitlines()[0] or "input fragment"
        assert any(row.startswith(f"| {name} | {reference.md_escape(first)} |") for row in rows)
    assert any(
        row.startswith(
            f"| reviewer.md | {reference.md_escape(prompts['reviewer.md'].splitlines()[0])} |"
        )
        for row in rows
    )
    assert "$TICKET" in output and "$REPO" in output
    assert "| spec-delta.md | input fragment | - |" in rows


def test_write_generated_rewrites_on_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args, **kwargs):
        pytest.fail("Reference generation must never execute a CLI command")

    for name in vars(cli):
        if name == "main" or name.startswith("cmd_"):
            patch_cli(monkeypatch, name, forbidden, raising=False)
    connected = {}
    lexers = {}
    app = SimpleNamespace(
        srcdir=str(tmp_path),
        connect=lambda event, fn: connected.update({event: fn}),
        add_lexer=lambda name, lexer: lexers.update({name: lexer}),
    )
    assert reference.setup(app) == {"parallel_read_safe": True}
    assert [(name, lexer.__name__) for name, lexer in lexers.items()] == [("mermaid", "TextLexer")]
    assert set(connected) == {"builder-inited"}
    connected["builder-inited"](app)
    out_dir = tmp_path / "docs/reference/generated"
    assert {p.name for p in out_dir.iterdir()} == {"cli.md", "configuration.md", "prompts.md"}
    contents = {p.name: p.read_text(encoding="utf-8") for p in out_dir.iterdir()}
    mtimes = {p.name: p.stat().st_mtime_ns for p in out_dir.iterdir()}
    reference.write_generated(out_dir)
    assert {p.name: p.stat().st_mtime_ns for p in out_dir.iterdir()} == mtimes
    (out_dir / "cli.md").write_text("stale", encoding="utf-8")
    reference.write_generated(out_dir)
    assert (out_dir / "cli.md").read_text(encoding="utf-8") == contents["cli.md"]
    for name in ("configuration.md", "prompts.md"):
        assert (out_dir / name).stat().st_mtime_ns == mtimes[name]


@pytest.mark.parametrize(
    ("raw", "escaped"),
    [
        ("\\[", "\\\\\\["),
        ("[x](y)", "\\[x\\](y)"),
        ("a|b", "a\\|b"),
        ("<script>", "\\<script\\>"),
        ("`", "\\`"),
        ("# title", "\\# title"),
        ("text\n  ::: {note}", "text\n  \\::: {note}"),
        ("plain text, 1 + 1 = 2.", "plain text, 1 + 1 = 2."),
    ],
)
def test_req309_md_escape_cases(raw: str, escaped: str) -> None:
    assert reference.md_escape(raw) == escaped


def unescaped_pipes(line: str) -> int:
    return len(re.findall(r"(?<!\\)\|", line))


def test_req309_cli_stand_in_help_opens_no_link_or_fence() -> None:
    stand_in = argparse.ArgumentParser()
    stand_in.add_argument("--x", help="[click](javascript:x)\n:::{raw} html")
    output = reference.cli_markdown(stand_in)
    assert "[click](" not in output
    assert "\\[click\\](javascript:x)" in output
    assert not [line for line in output.splitlines() if line.lstrip().startswith(":::")]


def test_req310_config_stand_in_comment_keeps_five_columns() -> None:
    output = reference.config_markdown({"e": "[s]\na = 1 # x | y <b>bold</b>\nb = 2\n"})
    rows = [
        line for line in output.splitlines() if line.startswith("| a ") or line.startswith("| b ")
    ]
    assert len(rows) == 2
    assert all(unescaped_pipes(row) == 7 for row in rows)
    assert "<b>" not in output and "\\<b\\>" in output


def test_req311_prompt_stand_in_first_line_stays_text() -> None:
    output = reference.prompts_markdown({"x.md": "Role $TICKET `x`\nbody"})
    assert "| x.md | Role $TICKET \\`x\\` |" in output


def test_req311_generator_reach_is_read_only() -> None:
    tree = ast.parse((ROOT / "docs/_ext/orch_reference.py").read_text(encoding="utf-8"))
    banned_modules = {"subprocess", "socket", "urllib", "http", "requests", "ftplib", "smtplib"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            assert name != "main" and not name.startswith("cmd_"), name
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                assert func.value.id not in banned_modules
                assert not (func.value.id == "os" and func.attr == "system")
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = [a.name for a in node.names]
            if isinstance(node, ast.ImportFrom):
                names.append(node.module or "")
            assert not {n.split(".")[0] for n in names} & (banned_modules | {"os"})
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
            assert not any(n.split(".")[0] == "sphinx" for n in names)


def test_req311_write_generated_stays_in_out_dir(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    parent.mkdir()
    out_dir = parent / "out"
    before = sorted(parent.rglob("*"))
    assert before == []
    reference.write_generated(out_dir)
    assert sorted(p.relative_to(parent).as_posix() for p in parent.rglob("*")) == [
        "out",
        "out/cli.md",
        "out/configuration.md",
        "out/prompts.md",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["parent"]
