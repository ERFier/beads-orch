"""Generate reference includes from the parser and bundled resources, without Sphinx."""

from __future__ import annotations

import argparse
import re
from importlib import resources
from pathlib import Path
from typing import Any

from beads_orch.platform import hooks


def _page_title(page: str) -> str:
    """Read a guide's title relative to the repository, falling back to its path."""
    path = Path(__file__).resolve().parents[2] / page
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                return line[2:].strip()
    return page


def _guide_links(features: list[hooks.Feature]) -> str:
    links = []
    for feature in features:
        page = feature.docs.split(",", 1)[0].strip()
        if page:
            links.append(f"[{md_escape(_page_title(page))}](/{page})")
    return ", ".join(links) or "-"


def md_escape(text: str) -> str:
    """Escape resource text before inserting it into MyST Markdown."""
    text = text.replace("\\", "\\\\")
    for char in ("|", "<", ">", "`", "[", "]"):
        text = text.replace(char, "\\" + char)
    return re.sub(r"^(\s*)(#|:::)", r"\1\\\2", text, flags=re.MULTILINE)


def cli_markdown(
    parser: argparse.ArgumentParser, *, features: list[hooks.Feature] | None = None
) -> str:
    """Describe global arguments followed by sorted public command paths."""
    from beads_orch.app.cli.common import HIDDEN_COMMANDS

    if features is None:
        features = hooks.builtin_features()

    def arguments(p: argparse.ArgumentParser) -> list[str]:
        lines = []
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction) or action.help == argparse.SUPPRESS:
                continue
            label = ", ".join(action.option_strings) or str(action.metavar or action.dest)
            help_text = p._get_formatter()._expand_help(action) if action.help else ""
            lines.extend(
                [md_escape(label), ":   " + md_escape(help_text).replace("\n", "\n    "), ""]
            )
        return lines

    commands: dict[str, tuple[argparse.ArgumentParser, str]] = {}

    def collect(p: argparse.ArgumentParser, prefix: str = "") -> None:
        for action in p._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            helps = {a.dest: a.help for a in action._choices_actions}
            for name, child in action.choices.items():
                if name in HIDDEN_COMMANDS:
                    continue
                path = f"{prefix} {name}".strip()
                commands[path] = (child, helps.get(name, ""))
                collect(child, path)

    collect(parser)
    lines = ["## Global options", "", md_escape(parser.description or ""), "", *arguments(parser)]
    for name, (child, help_text) in sorted(commands.items()):
        guides = []
        if " " not in name:
            for feature in features:
                if name in feature.commands:
                    guides.extend(["Guide: " + _guide_links([feature]), ""])
        lines.extend(
            [
                "## " + md_escape(name),
                "",
                *guides,
                md_escape(child.format_usage().strip()),
                "",
                md_escape(help_text or ""),
                "",
                md_escape(child.description or ""),
                "",
                *arguments(child),
                md_escape(child.epilog or ""),
                "",
            ]
        )
    return "\n".join(lines)


def _comment(line: str) -> tuple[str, str]:
    """Split a template line at a comment outside quoted strings."""
    quote = ""
    escaped = False
    for i, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == "\\" and quote == '"':
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "#":
            return line[:i].strip(), line[i + 1 :].strip()
    return line.strip(), ""


def config_markdown(
    templates: dict[str, str], *, features: list[hooks.Feature] | None = None
) -> str:
    """List template assignments by section, preserving placeholders and examples.

    The "Scopes" column comes from the key catalog (ADR-0086); `-` marks an undeclared key.
    """
    from beads_orch.platform import confkeys

    if features is None:
        features = hooks.builtin_features()

    def scopes_of(path: str) -> str:
        key = confkeys.lookup(path)
        return ", ".join(key.allowed_scopes()) if key else "-"

    lines: list[str] = []
    section = ""
    for name, template in templates.items():
        lines.extend(["## " + md_escape(name), ""])
        section_optional = False
        rows: list[list[str]] = []

        def flush(rows: list[list[str]]) -> None:
            for row in rows:
                cells = [*(md_escape(cell) for cell in row[:-1]), row[-1]]
                lines.append("| " + " | ".join(cells) + " |")
            rows.clear()

        for raw in template.splitlines():
            text = raw.strip()
            optional = text.startswith("#")
            if optional:
                text = text[1:].strip()
            code, comment = _comment(text)
            if re.fullmatch(r"\[[^\]]+\]", code):
                flush(rows)
                section_optional = optional
                section = code[1:-1].strip()
                lines.extend(
                    [
                        "",
                        "### " + md_escape(code),
                        "",
                        "| Key | Default or example | Comment | Optional | Scopes | Guide |",
                        "| --- | --- | --- | --- | --- | --- |",
                    ]
                )
            elif array := re.fullmatch(r"\[\[([^\]]+)\]\]", code):
                section = array[1].strip()  # keys of an array of tables belong to its path
            elif match := re.fullmatch(r"([\w-]+)\s*=\s*(.*)", code):
                path = f"{section}.{match[1]}".strip(".")
                guide_path = re.sub(r"^(repos|tools)\.[^.]+", r"\1.*", path)
                rows.append(
                    [
                        match[1],
                        match[2],
                        comment,
                        "yes" if optional or section_optional else "no",
                        scopes_of(path),
                        _guide_links(hooks.features_of_key(guide_path, features)),
                    ]
                )
            elif code and not optional and rows:
                rows[-1][1] += " " + code
                if comment:
                    rows[-1][2] += " " + comment
        flush(rows)
        lines.append("")
    return "\n".join(lines)


def prompts_markdown(
    prompts: dict[str, str], *, features: list[hooks.Feature] | None = None
) -> str:
    """List prompt role lines, leaving placeholder names literal."""
    if features is None:
        features = hooks.builtin_features()
    lines = ["| File | First line | Guide |", "| --- | --- | --- |"]
    for name, prompt in sorted(prompts.items()):
        first = prompt.splitlines()[0] if prompt else ""
        guide = _guide_links([feature for feature in features if name in feature.prompts])
        lines.append(f"| {md_escape(name)} | {md_escape(first or 'input fragment')} | {guide} |")
    return "\n".join(lines) + "\n"


def write_generated(out_dir: Path) -> None:
    """Read bundled sources and update only includes whose content has changed."""
    from beads_orch.app.cli import parser as cli_parser

    package = resources.files("beads_orch")
    templates = {
        label: package.joinpath("templates", name).read_text(encoding="utf-8")
        for label, name in (("single-repo", "orch.toml"), ("workspace", "orch-workspace.toml"))
    }
    prompts = {
        p.name: p.read_text(encoding="utf-8")
        for p in package.joinpath("prompts").iterdir()
        if p.name.endswith(".md")
    }
    output = {
        "cli.md": cli_markdown(cli_parser.build_parser()),
        "configuration.md": config_markdown(templates),
        "prompts.md": prompts_markdown(prompts),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, content in output.items():
        path = out_dir / name
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8")


def _builder_inited(app: Any) -> None:
    write_generated(Path(app.srcdir) / "docs" / "reference" / "generated")


def setup(app: Any) -> dict[str, Any]:
    from pygments.lexers.special import TextLexer

    app.add_lexer("mermaid", TextLexer)
    app.connect("builder-inited", _builder_inited)
    return {"parallel_read_safe": True}
