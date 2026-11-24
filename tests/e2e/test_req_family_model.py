"""REQ-89: `family` and `model` decide nothing (ADR-0016 Decisions 2 and 4).

Offline: the real `orch` runs against the fake `bd` (call log in FAKE_BD_LOG) and the fake agent;
a FAKE_HOOK script records the argv and environment the agent was started with.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from pathlib import Path

import pytest

import beads_orch

pytestmark = pytest.mark.component("runner")

DB = "csaf-toolkit"
SRC = Path(beads_orch.__file__).parent

HOOK = """
import json, os, sys
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": sys.argv, "env": dict(os.environ), "cwd": os.getcwd()}}) + "\\n")
"""

TOOLS = """
[tools.t-first]
agent = "claude-code"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "First Test <first@example.invalid>"
%(first)s

[tools.t-second]
agent = "generic"
provider = "openai"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Second Test <second@example.invalid>"
%(second)s
"""


def _configure(ws, first="", second=""):
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = re.sub(r"\n\[tools\.t-first\].*", "", text, flags=re.S)
    text = re.sub(
        r'(\[roles\.impl-simple\]\n(?:.*\n)*?)tool = "qwen"',
        r'\1tools = ["t-first", "t-second"]',
        text,
        count=1,
    )
    assert 't-first", "t-second' in text
    toml.write_text(text + TOOLS % {"first": first, "second": second}, encoding="utf-8")


def _mask(text, ids):
    text = re.sub(r"\b(agent|gate|files|index)-\d+-[0-9a-f]{16}\b", r"\1-<run>", text)
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<uuid>", text)
    for i in ids:
        text = text.replace(i, "<tid>")
    text = re.sub(rf"{DB}-\d+", "<tid>", text)
    text = re.sub(r"\b[0-9a-f]{7,40}\b", "<sha>", text)
    text = re.sub(r"\d{9,}", "<ts>", text)
    text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.+Z-]+", "<time>", text)
    return text


def _run_one(ws, tmp_path, monkeypatch, tag):
    """Create one ticket, run it once; return its id, hook records and bd call log."""
    hook = tmp_path / "hook.py"  # one path for every run: the ticket text goes into the prompt
    rec = tmp_path / "rec.jsonl"
    log = tmp_path / f"bd-{tag}.log"
    hook.write_text(HOOK.format(log=str(tmp_path / "rec.jsonl")), encoding="utf-8")
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tid = ws.bd(
        DB, "create", "Update readme", "-t", "task", "-l", "role:impl-simple", "--metadata",
        '{"test": "true"}',
        "-d",
        f"FAKE_HOOK: {hook}", "-p", "1",
    )["id"]  # fmt: skip
    out = ws.orch("run", "--once")
    records = [json.loads(x) for x in rec.read_text(encoding="utf-8").splitlines()]
    rec.unlink()
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return tid, out, records, calls


def _comparable_env(env):
    return {k: v for k, v in env.items() if k != "FAKE_BD_LOG"}


@pytest.mark.req("REQ-164")
def test_req89_a_family_and_model_change_no_dispatch_decision(workspace, tmp_path, monkeypatch):
    """The same workspace, once without and once with family/model on every tool."""
    ws = workspace()
    _configure(ws)
    tid1, out1, rec1, calls1 = _run_one(ws, tmp_path, monkeypatch, "plain")
    _configure(ws, 'family = "x"\nmodel = "y"', 'family = "zzz"\nmodel = "q"')
    tid2, out2, rec2, calls2 = _run_one(ws, tmp_path, monkeypatch, "labelled")
    ids = [tid1, tid2]
    assert tid1 != tid2

    # identical tool choice: the first listed tool runs, both times
    for out, tid in ((out1, tid1), (out2, tid2)):
        assert f"{tid} ({DB}): starting t-first" in out
        assert "starting t-second" not in out and "switching" not in out
    bodies = _commit_bodies(ws)
    for t in (tid1, tid2):
        assert f"Ticket: {t}" in bodies
    assert bodies.count("Co-Authored-By: First Test <first@example.invalid>") == 2
    assert "Second Test" not in bodies

    # identical argv and environment (uuids, ids and timestamps masked)
    assert len(rec1) == len(rec2) == 2  # the work run and its review run
    for r1, r2 in zip(rec1, rec2, strict=True):
        assert _mask(json.dumps(r1["argv"]), ids) == _mask(json.dumps(r2["argv"]), ids)
        assert _mask(r1["cwd"], ids) == _mask(r2["cwd"], ids)
        env1 = _mask(json.dumps(_comparable_env(r1["env"]), sort_keys=True), ids)
        env2 = _mask(json.dumps(_comparable_env(r2["env"]), sort_keys=True), ids)
        assert env1 == env2
        assert not [k for k in r2["env"] if "FAMILY" in k.upper() or k.upper().endswith("MODEL")]
        assert "zzz" not in json.dumps(r2["argv"]) and '"y"' not in json.dumps(r2["argv"])

    # identical fake bd call sequences
    assert _mask(json.dumps(calls1), ids) == _mask(json.dumps(calls2), ids)

    # the only difference in the log is the start line label
    assert "[x/y]" in out2 and "[x/y]" not in out1


def _commit_bodies(ws):
    return subprocess.run(
        ["git", "log", "--all", "--format=%B"],
        cwd=ws.root / DB,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout


@pytest.mark.req("REQ-164")
def test_req89_a_family_does_not_reorder_a_list_or_change_a_paused_choice(
    workspace, tmp_path, monkeypatch
):
    """A listed second tool with a 'better' family/model is not preferred over the first."""
    ws = workspace()
    _configure(ws, "", 'family = "claude"\nmodel = "opus"')
    _, out, _, _ = _run_one(ws, tmp_path, monkeypatch, "pref")
    assert "starting t-first" in out and "starting t-second" not in out


# ---------------------------------------------------------------- REQ-89 (b)
# Start line formats: tests/test_agents.py::test_starting_label_and_session (all four label forms,
# session only for sessions strategies), test_run_agent_start_line_shows_the_family_default;
# `orch status`: tests/test_status_tools.py. The e2e cases below close the gap for model-only,
# neither, and a claude-code tool through the real loop.


@pytest.mark.parametrize(
    ("first", "label", "session"),
    [
        ('family = "f"\nmodel = "m"', " [f/m]", True),
        ('family = "f"', " [f]", True),
        ('model = "m"', " [claude/m]", True),
    ],
)
def test_req89_b_start_line_in_a_real_run(workspace, tmp_path, monkeypatch, first, label, session):
    ws = workspace()
    _configure(ws, first)
    tid, out, _, _ = _run_one(ws, tmp_path, monkeypatch, "line")
    assert re.search(
        rf"{tid} \({DB}\): starting t-first{re.escape(label)} \(session [0-9a-f-]+\)", out
    )


def test_req89_b_generic_tool_without_family_has_no_session_and_no_label(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    _configure(ws, "", "")
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'tools = ["t-first", "t-second"]', 'tools = ["t-second"]'
        ),
        encoding="utf-8",
    )
    tid, out, _, _ = _run_one(ws, tmp_path, monkeypatch, "generic")
    assert f"{tid} ({DB}): starting t-second\n" in out


# ---------------------------------------------------------------- REQ-89 (c)

NAMES = {"family", "model", "family_of", "tool_family", "tool_model"}
ALLOWED = {
    "platform/config.py",
    "adapters/strategies.py",
    "adapters/agents.py",
    "app/agents.py",  # with adapters/agents.py, the two halves of agents (P2-8)
    "app/cli/approve.py",  # with app/cli/status.py, what was cli.py (P2-13)
    "app/cli/status.py",
    "platform/journal.py",
}


def _modules():
    """Every module of the package, in any layer folder (ADR-0168)."""
    return sorted(p for p in SRC.rglob("*.py") if "__pycache__" not in p.parts)


def _exempt_lines(path, tree):
    """Lines of the function `review_note` in app/kinds/review.py: the note may name family/model."""
    if path.as_posix().endswith("app/kinds/review.py") is False:
        return set()
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "review_note":
            lines.update(range(node.lineno, node.end_lineno + 1))
    return lines


def _refs(path):
    """Lines in `path` that use one of the names as an identifier, attribute or string key."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    exempt = _exempt_lines(path, tree)
    hits = []
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) in exempt:
            continue
        if isinstance(node, ast.Name) and node.id in NAMES:
            hits.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr in NAMES:
            hits.append(node.lineno)
        elif isinstance(node, ast.alias) and node.name in NAMES:
            hits.append(node.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in NAMES:
            hits.append(node.lineno)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in NAMES:
            hits.append(node.lineno)
        elif isinstance(node, ast.arg) and node.arg in NAMES:
            hits.append(node.lineno)
    return hits


def test_req89_c_the_names_are_referenced_only_in_the_allowed_modules():
    offenders = {
        p.relative_to(SRC).as_posix(): _refs(p)
        for p in _modules()
        if p.relative_to(SRC).as_posix() not in ALLOWED and _refs(p)
    }
    assert offenders == {}


def test_req89_c_the_ast_walk_sees_the_allowed_modules():
    """Guards the walk itself: it must find the names where they are known to live."""
    for name in (
        "platform/config.py",
        "adapters/strategies.py",
        "adapters/agents.py",
        "app/cli/status.py",
    ):
        assert _refs(SRC / name), name


def test_req89_c_the_walk_detects_a_planted_reference(tmp_path):
    f = tmp_path / "x.py"
    f.write_text("def f(t):\n    return t.get('model')\n")
    assert _refs(f) == [2]
    f.write_text("from .config import tool_family\n")
    assert _refs(f) == [1]


def test_req89_c_only_review_note_in_kinds_is_exempt(tmp_path):
    f = tmp_path / "app" / "kinds" / "review.py"
    f.parent.mkdir(parents=True)
    f.write_text(
        "def review_note(t):\n    return family_of(t)\n\n\ndef other(t):\n    return model\n"
    )
    assert _refs(f) == [6]
    g = tmp_path / "other.py"
    g.write_text("def review_note(t):\n    return family_of(t)\n")
    assert _refs(g) == [2]


# ---------------------------------------------------------------- REQ-164 (h)


def _cross_family_roles(ws, security_cross_family):
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    for role, extra in (
        ("review", "cross_family = true"),
        ("security-review", security_cross_family),
    ):
        text, n = re.subn(
            rf"\[roles\.{role}\]\n",
            f'[roles.{role}]\ntools = ["t-first", "t-second"]\n{extra}\n',
            text,
            count=1,
        )
        assert n == 1
        text = re.sub(
            rf'(\[roles\.{role}\]\ntools = .*\n(?:.*\n)*?)tool = "fake"\n', r"\1", text, count=1
        )
    toml.write_text(text, encoding="utf-8")


@pytest.mark.req("REQ-164")
def test_req164_h_security_review_role_decides_cross_family(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _configure(ws)
    _cross_family_roles(ws, "")
    hook = tmp_path / "hook.py"
    hook.write_text("pass\n", encoding="utf-8")

    def run(labels):
        ws.bd(
            DB, "create", "Update readme", "-t", "task", "-l", labels, "--metadata",
            '{"test": "true"}',
            "-d",
            f"FAKE_HOOK: {hook}", "-p", "1",
        )["id"]  # fmt: skip
        out = ws.orch("run", "--once")
        return [m for m in re.findall(r"starting (t-[a-z]+)", out)]

    # the work role's review role sets cross_family: the review leaves the implementer's family
    assert run("role:impl-simple") == ["t-first", "t-second"]
    # a security-sensitive ticket uses security-review, which does not: today's choice
    assert run("role:impl-simple,security-sensitive") == ["t-first", "t-first"]
