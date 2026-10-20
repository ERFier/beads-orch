"""Config.load validation of role description, plannable, cross_family and tool coauthor."""

from __future__ import annotations

import pytest

from beads_orch.config import Config, ConfigError, _bad_chars
from tests.unit.test_config import write


def load(tmp_path, roles="", tools=""):
    p = write(tmp_path)
    p.write_text(p.read_text(encoding="utf-8") + roles + tools, encoding="utf-8")
    return Config().load(p)


def fails(tmp_path, message, **kw):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, **kw)
    assert str(e.value) == message


def test_without_new_keys_loads(tmp_path):
    assert load(tmp_path, roles="[roles.r1]\nkind = 'work'\n").roles["r1"]["kind"] == "work"


def test_description_of_500_characters_loads(tmp_path):
    cfg = load(tmp_path, roles=f"[roles.r1]\ndescription = '{'x' * 500}'\n")
    assert len(cfg.roles["r1"]["description"]) == 500


def test_description_too_long(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [roles.r1] description must be a string of 1 to 500 characters, "
        "got 501 characters",
        roles=f"[roles.r1]\ndescription = '{'x' * 501}'\n",
    )


def test_description_empty(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [roles.r1] description must be a string of 1 to 500 characters, "
        "got 0 characters",
        roles="[roles.r1]\ndescription = ''\n",
    )


def test_description_not_a_string(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [roles.r1] description must be a string of 1 to 500 characters, got 3",
        roles="[roles.r1]\ndescription = 3\n",
    )


@pytest.mark.parametrize("esc", ["\\n", "\\t", "\\u2028"])
def test_description_control_characters(tmp_path, esc):
    fails(
        tmp_path,
        "orch.toml: [roles.r1] description must not contain control characters or line breaks",
        roles=f'[roles.r1]\ndescription = "a{esc}b"\n',
    )


def test_plannable_not_bool(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [roles.r1] plannable must be true or false, got 'no'",
        roles="[roles.r1]\nplannable = 'no'\n",
    )


def test_plannable_bool_loads(tmp_path):
    assert load(tmp_path, roles="[roles.r1]\nplannable = false\n").roles["r1"]["plannable"] is False


def test_cross_family_not_bool(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [roles.r1] cross_family must be true or false, got 1",
        roles="[roles.r1]\nkind = 'review'\ncross_family = 1\n",
    )


def test_cross_family_type_check_before_kind_check(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [roles.r1] cross_family must be true or false, got 'x'",
        roles="[roles.r1]\nkind = 'work'\ncross_family = 'x'\n",
    )


@pytest.mark.parametrize(("kind_line", "shown"), [("kind = 'work'\n", "'work'"), ("", "None")])
def test_cross_family_only_on_review(tmp_path, kind_line, shown):
    fails(
        tmp_path,
        f'orch.toml: [roles.r1] cross_family is only allowed on kind "review", got kind {shown}',
        roles=f"[roles.r1]\n{kind_line}cross_family = true\n",
    )


def test_cross_family_on_review_loads(tmp_path):
    cfg = load(tmp_path, roles="[roles.r1]\nkind = 'review'\ncross_family = false\n")
    assert cfg.roles["r1"]["cross_family"] is False


def test_non_dict_role_entry_skipped():
    from beads_orch.config import _check_role_keys

    _check_role_keys({"r": "x"})


def test_coauthor_with_line_break(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [tools.t1] coauthor must be a string without control characters or "
        "line breaks, got 'a\\nb'",
        tools='[tools.t1]\ncoauthor = "a\\nb"\n',
    )


def test_coauthor_not_a_string(tmp_path):
    with pytest.raises(ConfigError, match=r"\[tools\.t1\] coauthor"):
        load(tmp_path, tools="[tools.t1]\ncoauthor = 5\n")


def test_empty_coauthor_loads(tmp_path):
    assert load(tmp_path, tools="[tools.t1]\ncoauthor = ''\n").tools["t1"]["coauthor"] == ""


def test_bad_chars():
    assert not _bad_chars("a – b ü")
    assert _bad_chars("a\nb") and _bad_chars("a\tb") and _bad_chars("a b")
