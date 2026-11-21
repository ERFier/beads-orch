"""Config defaults are read from the confkeys catalog, not repeated as literals."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import beads_orch
from beads_orch.platform import confkeys, hooks

PACKAGE = Path(beads_orch.__file__).parent
MODULES = (
    "app/agents",
    "adapters/agents",
    "app/archive",
    "app/gitops",
    "adapters/git/ops",
    "app/doctor",
    "app/pipeline/run",
    "app/pipeline/human",
    "app/pipeline/propose",
    "app/pipeline/release",
    "app/kinds/common",
    "app/kinds/work",
    "app/kinds/review",
    "app/kinds/plan",
    "app/kinds/answer",
    "app/kinds/rank",
    "app/kinds/delegate",
    "app/kinds/summary",
)
LITERAL_FALLBACK = re.compile(
    r"""\.get\(\s*["'](timeout_s|max_sendbacks|security_review_role)["']\s*,\s*["'0-9]"""
)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("general.timeout_s", 3600),
        ("general.max_sendbacks", 3),
        ("general.max_conflict_sendbacks", 3),
        ("general.security_review_role", "security-review"),
        ("repos.*.fix_command", ""),
        ("repos.*.base_gate_every", 10),
    ],
)
def test_default_reads_the_catalog_value(path, expected):
    assert confkeys.default(path) == expected


@pytest.mark.parametrize("path", ["general.no_such_key", "repos.*.no_such_key", ""])
def test_default_raises_for_an_undeclared_key(path):
    with pytest.raises(KeyError):
        confkeys.default(path)


def test_default_raises_for_a_key_without_default():
    # general.gate_setup is declared with no default (NO_DEFAULT).
    with pytest.raises(KeyError):
        confkeys.default("general.gate_setup")


def test_no_module_repeats_a_config_default_as_a_literal():
    offenders = []
    for name in MODULES:
        source = (PACKAGE / f"{name}.py").read_text(encoding="utf-8")
        offenders += [f"{name}.py: {m.group(0)}" for m in LITERAL_FALLBACK.finditer(source)]
    assert offenders == []


@pytest.mark.parametrize("path", ["general.gate_hang_idle_s", "general.gate_hang_factor"])
def test_gate_hang_keys_are_released_and_tune_acceptance_gate(path):
    assert confkeys.lookup(path).since == "0.51.0"
    gate = next(f for f in hooks.builtin_features() if f.name == "acceptance-gate")
    assert path in gate.tunes
    gate_doc = (PACKAGE.parents[1] / "docs/guide/how/gate.md").read_text(encoding="utf-8")
    assert path.rsplit(".", 1)[-1] in gate_doc


@pytest.mark.parametrize("name", ["orch.toml", "orch-workspace.toml"])
def test_req681_templates_carry_the_commented_conflict_key(name):
    text = (PACKAGE / "templates" / name).read_text(encoding="utf-8")
    assert "# max_conflict_sendbacks = 3 " in text
