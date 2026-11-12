"""REQ-239..REQ-241: dev-only mypy configuration and baselines that only shrink."""

from __future__ import annotations

import ast
import io
import re
import tokenize
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "beads_orch"

UNTYPED_BASELINE: frozenset[str] = frozenset(
    {
        "beads_orch.app.cli.agent",
        "beads_orch.app.agents",
        "beads_orch.app.archive",
        "beads_orch.adapters.beads.bd",
        "beads_orch.app.cli.common",
        "beads_orch.app.cli.main",
        "beads_orch.app.cli.parser",
        "beads_orch.app.cli.checks",
        "beads_orch.app.cli.show",
        "beads_orch.app.cli.pipeline",
        "beads_orch.app.cli.candidates",
        "beads_orch.app.cli.control",
        "beads_orch.app.cli.metrics",
        "beads_orch.app.cli.status",
        "beads_orch.app.cli.approve",
        "beads_orch.app.cli.questions",
        "beads_orch.app.cli.work",
        "beads_orch.app.cli.setup",
        "beads_orch.app.doctor",
        "beads_orch.app.gitops",
        "beads_orch.platform.hooks",
        "beads_orch.app.kinds.common",  # kinds, split in P2-10
        "beads_orch.app.kinds.work",
        "beads_orch.app.kinds.review",
        "beads_orch.app.kinds.plan",
        "beads_orch.app.kinds.answer",
        "beads_orch.app.kinds.rank",
        "beads_orch.app.kinds.delegate",
        "beads_orch.app.kinds.summary",
        "beads_orch.app.loop.common",
        "beads_orch.app.loop.order",
        "beads_orch.app.loop.housekeeping",
        "beads_orch.app.loop.recovery",
        "beads_orch.app.loop.merges",
        "beads_orch.app.loop.jobs",
        "beads_orch.app.loop.run",
        "beads_orch.adapters.openspec",
        "beads_orch.app.pipeline.run",
        "beads_orch.app.pipeline.human",
        "beads_orch.app.pipeline.propose",
        "beads_orch.app.pipeline.release",
        "beads_orch.app.preflight",
        "beads_orch.adapters.speckit",
        "beads_orch.app.specs",
        "beads_orch.store.state",
        "beads_orch.platform.util",
    }
)

ERROR_BASELINE: frozenset[str] = frozenset()


def baseline_problems(listed: list[str], frozen: frozenset[str], existing: set[str]) -> list[str]:
    problems = []
    for module in listed:
        if module not in frozen:
            problems.append(f"{module} is not in the frozen baseline")
        if module not in existing:
            problems.append(f"{module} does not exist under src/beads_orch")
    return problems


def _config():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _existing_modules() -> set[str]:
    modules = set()
    for path in SOURCE.rglob("*.py"):
        parts = list(path.relative_to(SOURCE).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        modules.add(".".join(["beads_orch", *parts]))
    return modules


def _bare_ignores(source: str) -> list[int]:
    return [
        token.start[0]
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and re.match(r"#\s*type:\s*ignore\b(?!\[)", token.string)
    ]


def test_req239_a_dev_extra_pins_mypy():
    project = _config()["project"]
    entries = [
        entry
        for entry in project["optional-dependencies"]["dev"]
        if re.match(r"(?i)^mypy\b", entry)
    ]
    assert len(entries) == 1
    assert re.search(r">=\s*\d", entries[0])
    assert re.search(r"(?<![<>=])<\s*\d", entries[0])
    assert project["dependencies"] == []


def test_req239_b_runtime_does_not_import_mypy():
    problems = []
    for path in SOURCE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif isinstance(node, ast.Call):
                function = node.func
                name = (
                    function.attr
                    if isinstance(function, ast.Attribute)
                    else function.id
                    if isinstance(function, ast.Name)
                    else ""
                )
                if name in {"import_module", "__import__"} and node.args:
                    argument = node.args[0]
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                        names = [argument.value]
            if any(name == "mypy" or name.startswith("mypy.") for name in names):
                problems.append(f"{path.relative_to(ROOT)}:{node.lineno} imports mypy")
    assert not problems, "\n".join(problems)


def test_req240_a_configuration():
    config = _config()["tool"]["mypy"]
    expected = {
        "files": ["src/beads_orch"],
        "python_version": "3.11",
        "check_untyped_defs": True,
        "disallow_untyped_defs": True,
        "disallow_incomplete_defs": True,
        "warn_unused_ignores": True,
        "warn_redundant_casts": True,
    }
    for key, value in expected.items():
        assert config[key] == value, key


def test_req240_b_no_bare_ignore_comments():
    assert _bare_ignores("value = 1  # type: ignore\n") == [1]
    assert _bare_ignores("value = 1  # type: ignore[assignment]\n") == []
    problems = [
        f"{path.relative_to(ROOT)}:{line} has a bare type ignore"
        for path in SOURCE.rglob("*.py")
        for line in _bare_ignores(path.read_text(encoding="utf-8"))
    ]
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize(
    "frozen", [baseline for baseline in (UNTYPED_BASELINE, ERROR_BASELINE) if baseline]
)
def test_req241_a_removed_module_passes(frozen):
    listed = sorted(frozen)
    listed.pop()
    assert baseline_problems(listed, frozen, set(frozen)) == []


@pytest.mark.parametrize(
    "frozen", [baseline for baseline in (UNTYPED_BASELINE, ERROR_BASELINE) if baseline]
)
def test_req241_b_added_module_names_problem(frozen):
    module = "beads_orch.new_module"
    assert baseline_problems([module], frozen, {module}) == [
        f"{module} is not in the frozen baseline"
    ]


@pytest.mark.parametrize(
    "frozen", [baseline for baseline in (UNTYPED_BASELINE, ERROR_BASELINE) if baseline]
)
def test_req241_c_stale_module_names_problem(frozen):
    module = sorted(frozen)[0]
    assert baseline_problems([module], frozen, set()) == [
        f"{module} does not exist under src/beads_orch"
    ]


def test_req241_d_configured_baselines_only_shrink():
    overrides = _config()["tool"]["mypy"]["overrides"]
    untyped = [table for table in overrides if "disallow_untyped_defs" in table]
    errors = [table for table in overrides if "ignore_errors" in table]
    assert len(overrides) == 2
    assert len(untyped) == len(errors) == 1
    assert untyped[0]["disallow_untyped_defs"] is False
    assert untyped[0]["disallow_incomplete_defs"] is False
    assert errors[0]["ignore_errors"] is True
    existing = _existing_modules()
    problems = baseline_problems(untyped[0]["module"], UNTYPED_BASELINE, existing)
    problems += baseline_problems(errors[0]["module"], ERROR_BASELINE, existing)
    assert not problems, "\n".join(problems)
