"""Placeholder validation of pipeline command templates (ADR-0026 Decision 4)."""

from __future__ import annotations

import pytest

from beads_orch.config import PIPELINE_PLACEHOLDERS, ConfigError, _check_placeholders

W = "orch.toml: [pipeline]"
COMMANDS = PIPELINE_PLACEHOLDERS["commands"]


def check(template, allowed=COMMANDS, key="commands.install"):
    _check_placeholders(W, key, template, allowed)


@pytest.mark.parametrize(
    "template",
    ["pipx install 'x @ git+file://{repo}@{tag}'", "echo {{literal}} {change}", "echo plain"],
)
def test_valid_templates_pass(template):
    check(template)


def test_unknown_placeholder_lists_allowed():
    with pytest.raises(ConfigError) as e:
        check("echo {nope}")
    assert str(e.value) == (
        f"{W} commands.install: unknown placeholder {{nope}}; "
        "allowed: {version}, {tag}, {change}, {repo}"
    )


def test_placeholder_not_allowed_in_key():
    with pytest.raises(ConfigError, match=r"validate_command: unknown placeholder \{tag\}"):
        check("run {tag}", PIPELINE_PLACEHOLDERS["validate_command"], "validate_command")


@pytest.mark.parametrize(
    "template, raw",
    [
        ("{repo.__class__}", "repo.__class__"),
        ("{change.__init__}", "change.__init__"),
        ("{0}", "0"),
        ("{}", ""),
        ("{tag!r}", "tag!r"),
        ("{tag:>99}", "tag:>99"),
        ("{repo[0]}", "repo[0]"),
    ],
)
def test_non_plain_names_rejected(template, raw):
    with pytest.raises(ConfigError) as e:
        check(template)
    assert str(e.value) == f"{W} commands.install: placeholder {{{raw}}} must be a plain name"


@pytest.mark.parametrize("template", ["echo {tag", "echo tag}"])
def test_bad_syntax(template):
    with pytest.raises(
        ConfigError, match=r"^orch.toml: \[pipeline\] commands.install: bad placeholder syntax: "
    ):
        check(template)
