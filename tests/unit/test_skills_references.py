from __future__ import annotations

import argparse
import contextlib
import io
import re
import shlex
from pathlib import Path

from beads_orch.adapters import skills
from beads_orch.app.cli import parser as cli_parser
from beads_orch.platform import confkeys

DOCS = Path(__file__).resolve().parents[2] / "docs"
SPAN = re.compile(r"`([^`\n]+)`")
TABLE_KEY = re.compile(r"\[([a-z_][a-z0-9_.<>*-]*)\]\s+([a-z_][a-z0-9_]*)\b")
DOTTED = re.compile(r"[a-z_][a-z0-9_]*(?:\.[a-z_*<>][a-z0-9_*<>]*)+")
DOC_REF = re.compile(r"docs/[A-Za-z0-9_/.-]+\.md(?:#[A-Za-z0-9_-]*)?")
# Dotted code spans that are file names or similar literals, not orch.toml keys.
NOT_KEYS = {"toml", "md", "json", "jsonl", "py", "yaml", "yml", "sh", "txt", "lock", "cfg", "ini"}
# Message fragments of argparse errors that only mean "the span was cut at a placeholder".
INCOMPLETE = ("are required", "is required", "expected one argument", "expected at least")


def slug(heading: str) -> str:
    """GitHub/myst-style anchor of a heading."""
    text = re.sub(r"[^a-z0-9\s-]", "", heading.strip().lower())
    return re.sub(r"\s", "-", text)


def _anchors(path: Path) -> set[str]:
    heads = re.findall(r"^#{1,6}\s+(.*?)\s*#*\s*$", path.read_text(encoding="utf-8"), re.M)
    return {slug(h) for h in heads}


def _key_known(dotted: str) -> bool:
    parts = re.sub(r"<[^>]*>", "*", dotted).split(".")
    for key in confkeys.KEYS:
        kp = key.path.split(".")
        if len(kp) != len(parts):
            continue
        if all(c == t or c == "*" for c, t in zip(kp, parts, strict=True)):
            return True
    return False


def _unknown_options(args: list[str]) -> list[str]:
    """Options in the parsed prefix that the parser reached by its subcommand path lacks."""
    parser = cli_parser.build_parser()
    rest = list(args)
    while True:
        sub = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
        word = next((t for t in rest if not t.startswith("-")), None)
        if sub is None or word is None or word not in sub.choices:
            break
        rest.remove(word)
        parser = sub.choices[word]
    known = {o for a in parser._actions for o in a.option_strings}
    return [t for t in rest if t.startswith("-") and t != "-" and t.split("=")[0] not in known]


def _check_span(name: str, span: str) -> list[str]:
    try:
        tokens = shlex.split(span)
    except ValueError:
        return [f"{name}: `{span}` cannot be tokenised"]
    cut = next((i for i, t in enumerate(tokens) if "<" in t), None)
    args = tokens[1:cut] if cut is not None else tokens[1:]
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            cli_parser.build_parser().parse_args(args)
    except SystemExit as e:
        message = err.getvalue()
        if e.code == 0:
            return []
        if cut is not None and any(m in message for m in INCOMPLETE):
            bad = _unknown_options(args)
            if not bad:
                return []
            return [f"{name}: `{span}` does not parse: unrecognised option {bad[0]}"]
        last = message.strip().splitlines()[-1] if message.strip() else "rejected"
        return [f"{name}: `{span}` does not parse: {last}"]
    return []


def check_skill(name: str, text: str, docs: Path = DOCS) -> list[str]:
    failures: list[str] = []
    for span in SPAN.findall(text):
        if span.startswith("orch "):
            failures += _check_span(name, span)
        elif DOTTED.fullmatch(span) and span.rsplit(".", 1)[-1] not in NOT_KEYS:
            if not _key_known(span):
                failures.append(f"{name}: unknown key {span}")
    for table, key in TABLE_KEY.findall(text):
        dotted = re.sub(r"<[^>]*>", "*", table) + "." + key
        if not _key_known(dotted):
            failures.append(f"{name}: unknown key {dotted}")
    for ref in DOC_REF.findall(text):
        path, _, anchor = ref.partition("#")
        target = docs.parent / path
        if not target.is_file():
            failures.append(f"{name}: {ref} names no file")
        elif anchor and anchor not in _anchors(target):
            failures.append(f"{name}: {ref} names no heading")
    return failures


def test_req479_renamed_option():
    out = check_skill("demo", "Run `orch skills install --tgt agents` now.")
    assert len(out) == 1 and "demo" in out[0] and "orch skills install --tgt agents" in out[0]


def test_req479_unknown_key():
    out = check_skill("demo", "Set `[workspace] skills_folder` first.")
    assert len(out) == 1 and "demo" in out[0] and "workspace.skills_folder" in out[0]


def test_req479_missing_docs_section():
    out = check_skill("demo", "See docs/guide/candidates.md#no-such-section.")
    assert len(out) == 1 and "docs/guide/candidates.md#no-such-section" in out[0]


def test_req479_bundled_skills():
    found = skills.bundled()
    assert found
    failures = [f for s in found for f in check_skill(s.name, s.text)]
    assert failures == []


def test_req479_unknown_option_before_placeholder():
    out = check_skill("demo", "Run `orch decisions import --not-a-real-option <db>`.")
    assert len(out) == 1 and "demo" in out[0] and "--not-a-real-option" in out[0]


def test_req479_anchor_drops_underscores(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "check.md").write_text("# A_B\n", encoding="utf-8")
    docs = tmp_path / "docs"
    assert slug("A_B") == "ab"
    assert check_skill("demo", "See docs/check.md#ab.", docs) == []
    out = check_skill("demo", "See docs/check.md#a_b.", docs)
    assert len(out) == 1 and "docs/check.md#a_b" in out[0]


def test_req479_unknown_top_level_dotted_key():
    out = check_skill("demo", "Set `workspaces.root` and `frobnicate.option`; see `orch.toml`.")
    assert len(out) == 2
    assert "workspaces.root" in out[0] and "frobnicate.option" in out[1]


def test_req479_wildcard_only_where_catalog_has_one():
    for span in ("`general.*`", "`workspace.*`"):
        out = check_skill("demo", f"Set {span} first.")
        assert len(out) == 1 and "demo" in out[0]
        assert span.strip("`") in out[0]
    out = check_skill("demo", "Set `[workspace.*] skills_dir` first.")
    assert len(out) == 1 and "workspace.*.skills_dir" in out[0]


def test_req479_repo_placeholder_keys_known():
    text = (
        "Use `repos.<db>.base_branch`, `repos.*.base_branch`, `[repos.<db>] test_command` "
        "and `notify.events.<name>.enabled`."
    )
    assert check_skill("demo", text) == []
    out = check_skill("demo", "Set `repos.<db>.no_such_key` first.")
    assert len(out) == 1 and "repos.<db>.no_such_key" in out[0]


def test_req479_unknown_subcommand():
    out = check_skill("demo", "Run `orch skilz list` now.")
    assert len(out) == 1 and "demo" in out[0] and "orch skilz list" in out[0]


def test_req479_placeholder_first_token():
    text = "Run `orch skills install --target <dir>` or `orch <command>`."
    assert check_skill("demo", text) == []


def test_req479_help_span_ok():
    assert check_skill("demo", "Run `orch skills --help` for details.") == []


def test_req479_docs_missing_file(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "check.md").write_text("# Title\n", encoding="utf-8")
    docs = tmp_path / "docs"
    out = check_skill("demo", "See docs/no/such.md.", docs)
    assert len(out) == 1 and "docs/no/such.md" in out[0]
    assert check_skill("demo", "See docs/check.md.", docs) == []


def test_req479_heading_punctuation(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "check.md").write_text("## Run it: now (fast)\n", encoding="utf-8")
    docs = tmp_path / "docs"
    assert check_skill("demo", "See docs/check.md#run-it-now-fast.", docs) == []


def test_req479_non_key_dotted_spans():
    text = "Edit `orch.toml`, `SKILL.md` and `config.yaml`."
    assert check_skill("demo", text) == []
