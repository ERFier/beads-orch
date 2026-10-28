"""Generated references describe bundled sources without running commands (ADR-0058)."""

from __future__ import annotations

import argparse
import importlib.util
import string
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import cli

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
    parser = cli.build_parser()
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


def test_req310_config_reference() -> None:
    sources = templates()
    output = reference.config_markdown(sources)
    general = output.split("### \\[general\\]\n", 1)[1].split("\n### ", 1)[0]
    assert (
        "| wip_limit | 2 | new work waits while more tickets are in review or merge; 0 = off | yes |"
        in general
    )
    assert "| system_repo | $repo | this repo is the whole workspace | no |" in output
    stand_in = reference.config_markdown(
        {"example": '# [secrets]\n# keyring_service = "x"\nactive = "y#z" # comment'}
    )
    assert "### \\[secrets\\]\n" in stand_in
    assert '| keyring_service | "x" |  | yes |' in stand_in
    assert '| active | "y#z" | comment | yes |' in stand_in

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
        rendered = string.Template(source).substitute(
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
        assert f"| {name} | {reference.md_escape(first)} |" in rows
    assert (
        f"| reviewer.md | {reference.md_escape(prompts['reviewer.md'].splitlines()[0])} |" in rows
    )
    assert "$TICKET" in output and "$REPO" in output
    assert "| spec-delta.md | input fragment |" in rows


def test_write_generated_rewrites_on_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args, **kwargs):
        pytest.fail("Reference generation must never execute a CLI command")

    for name in vars(cli):
        if name == "main" or name.startswith("cmd_"):
            monkeypatch.setattr(cli, name, forbidden)
    connected = {}
    app = SimpleNamespace(
        srcdir=str(tmp_path), connect=lambda event, fn: connected.update({event: fn})
    )
    assert reference.setup(app) == {"parallel_read_safe": True}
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
