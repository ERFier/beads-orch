"""Config.load validation of role description, plannable, cross_family and tool coauthor."""

from __future__ import annotations

import pytest

from beads_orch.platform.config import Config, ConfigError, _bad_chars, _check_role_keys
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
    from beads_orch.platform.config import _check_role_keys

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


BAD = ["\n", "\r", "\t", "\x1b", "\x85", "\u2028", "\u2029"]
BAD_IDS = ["lf", "cr", "tab", "esc", "nel", "ls", "ps"]


@pytest.mark.req("REQ-161")
@pytest.mark.parametrize("ch", BAD, ids=BAD_IDS)
def test_req161_a_description_bad_char_raises_naming_role(ch):
    with pytest.raises(ConfigError, match=r"\[roles\.r9\] description"):
        _check_role_keys({"r9": {"description": f"a{ch}b"}})


@pytest.mark.req("REQ-161")
@pytest.mark.parametrize("value", ["x" * 501, "", 3], ids=["501", "empty", "int"])
def test_req161_a_description_bad_length_or_type(value):
    with pytest.raises(ConfigError, match=r"\[roles\.r9\] description"):
        _check_role_keys({"r9": {"description": value}})


@pytest.mark.req("REQ-161")
def test_req161_a_plannable_and_cross_family_malformed(tmp_path):
    with pytest.raises(ConfigError, match=r"\[roles\.r9\] plannable"):
        _check_role_keys({"r9": {"plannable": "no"}})
    with pytest.raises(ConfigError, match=r"\[roles\.r9\] cross_family"):
        _check_role_keys({"r9": {"kind": "review", "cross_family": 1}})
    with pytest.raises(ConfigError, match=r"\[roles\.r9\] cross_family"):
        _check_role_keys({"r9": {"kind": "work", "cross_family": True}})
    with pytest.raises(ConfigError, match=r"\[roles\.r9\] cross_family"):
        _check_role_keys({"r9": {"cross_family": True}})


@pytest.mark.req("REQ-161")
@pytest.mark.parametrize("esc", ["\\n", "\\u2028"])
def test_req161_a_coauthor_line_break_raises(tmp_path, esc):
    with pytest.raises(ConfigError, match=r"\[tools\.t1\] coauthor"):
        load(tmp_path, tools=f'[tools.t1]\ncoauthor = "a{esc}b"\n')


@pytest.mark.req("REQ-161")
@pytest.mark.parametrize("ch", BAD, ids=BAD_IDS)
def test_req161_b_bad_chars_true(ch):
    assert _bad_chars(f"a{ch}b")


@pytest.mark.req("REQ-161")
def test_req161_b_bad_chars_false_on_printable_unicode():
    assert not _bad_chars("a \u2013 b")
    assert not _bad_chars("\u00fc")


@pytest.mark.req("REQ-161")
def test_req161_c_cross_family_string_gives_type_message(tmp_path):
    with pytest.raises(ConfigError, match="cross_family must be true or false, got 'x'"):
        load(tmp_path, roles="[roles.r1]\nkind = 'work'\ncross_family = 'x'\n")


@pytest.mark.req("REQ-161")
def test_req161_c_empty_coauthor_loads(tmp_path):
    assert load(tmp_path, tools="[tools.t1]\ncoauthor = ''\n").tools["t1"]["coauthor"] == ""


# ---------------------------------------------------- integration_conflict_role (REQ-220)

CONFLICT_ROLES = """
[roles.resolve]
level = "repo"
kind = "work"
review_role = "review"
[roles.review]
level = "repo"
kind = "review"
run_tests = false
[roles.noreview]
level = "repo"
kind = "work"
review_role = ""
[roles.notests]
level = "repo"
kind = "work"
review_role = "review"
run_tests = false
[roles.sysrole]
level = "system"
kind = "work"
review_role = "review"
"""


def conflict_cfg(tmp_path, key=None):
    p = write(
        tmp_path, repo="level = 'repo'\n" + (f"integration_conflict_role = {key}\n" if key else "")
    )
    p.write_text(p.read_text(encoding="utf-8") + CONFLICT_ROLES, encoding="utf-8")
    return p


@pytest.mark.req("REQ-220")
def test_req220_a_key_absent_or_empty_gives_empty_string(tmp_path, monkeypatch):
    from beads_orch.platform import config

    for key in (None, '""'):
        cfg = Config().load(conflict_cfg(tmp_path, key))
        monkeypatch.setattr(config, "C", cfg)
        assert config.integration_conflict_role("sys") == ""


@pytest.mark.req("REQ-220")
def test_req220_b_valid_role_loads_and_is_read(tmp_path, monkeypatch):
    from beads_orch.platform import config

    cfg = Config().load(conflict_cfg(tmp_path, '"resolve"'))
    monkeypatch.setattr(config, "C", cfg)
    assert config.integration_conflict_role("sys") == "resolve"


@pytest.mark.req("REQ-220")
@pytest.mark.parametrize(
    "value", ["3", "true", '"ghost"', '"review"', '"sysrole"', '"noreview"', '"notests"']
)
def test_req220_c_bad_value_names_the_key(tmp_path, value):
    with pytest.raises(ConfigError, match=r"\[repos\.sys\] integration_conflict_role"):
        Config().load(conflict_cfg(tmp_path, value))


@pytest.mark.req("REQ-220")
def test_req220_d_reload_keeps_previous_config(tmp_path, capsys):
    import os

    p = conflict_cfg(tmp_path, '"resolve"')
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    conflict_cfg(tmp_path, '"ghost"')
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.repos["sys"]["integration_conflict_role"] == "resolve"
    assert "config reload failed" in capsys.readouterr().out


_TRIAGE_WORK = "[roles.w]\nkind = 'work'\nquestion_triage = {value}\n"
_TRIAGE_ANSWER = "[roles.answer-opus]\nkind = 'answer'\n"


@pytest.mark.parametrize(
    ("roles", "expected"),
    [
        pytest.param("[roles.w]\nkind = 'work'\n", None, id="no-key"),
        pytest.param(_TRIAGE_WORK.format(value="''"), "", id="empty-is-off"),
        pytest.param(
            _TRIAGE_ANSWER + _TRIAGE_WORK.format(value="'answer-opus'"), "answer-opus", id="valid"
        ),
    ],
)
def test_req212_question_triage_loads(tmp_path, roles, expected):
    cfg = load(tmp_path, roles=roles)
    assert cfg.roles["w"]["kind"] == "work"
    assert cfg.roles["w"].get("question_triage") == expected


@pytest.mark.parametrize(
    ("roles", "named"),
    [
        pytest.param(
            "[roles.rv]\nkind = 'review'\n" + _TRIAGE_WORK.format(value="'rv'"),
            "w",
            id="wrong-kind",
        ),
        pytest.param(
            _TRIAGE_ANSWER + "[roles.rv]\nkind = 'review'\nquestion_triage = 'answer-opus'\n",
            "rv",
            id="key-on-review-role",
        ),
        pytest.param(
            "[roles.rv]\nkind = 'review'\nquestion_triage = ''\n", "rv", id="empty-on-review-role"
        ),
        pytest.param(_TRIAGE_WORK.format(value="'nope'"), "w", id="unknown-role"),
        pytest.param(
            "[roles.answer-opus]\nkind = 'answer'\nlevel = 'system'\n"
            + _TRIAGE_WORK.format(value="'answer-opus'"),
            "w",
            id="other-level",
        ),
        pytest.param(_TRIAGE_WORK.format(value="3"), "w", id="non-string"),
    ],
)
def test_req212_question_triage_rejected(tmp_path, roles, named):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, roles=roles)
    assert f"[roles.{named}] question_triage" in str(e.value)


@pytest.mark.req("REQ-279")
@pytest.mark.parametrize(
    ("roles", "expected", "error_role"),
    [
        pytest.param(
            "[roles.test]\nkind = 'work'\nneeds_human_triage = true\n",
            None,
            "test",
            id="missing-question-triage",
        ),
        pytest.param(
            "[roles.test]\nkind = 'work'\nquestion_triage = ''\nneeds_human_triage = true\n",
            None,
            "test",
            id="empty-question-triage",
        ),
        pytest.param(
            "[roles.impl-simple]\nkind = 'work'\nquestion_triage = 'answer-opus'\n"
            "needs_human_triage = 'yes'\n" + _TRIAGE_ANSWER,
            None,
            "impl-simple",
            id="not-boolean",
        ),
        pytest.param(
            "[roles.review]\nkind = 'review'\nneeds_human_triage = true\n",
            None,
            "review",
            id="not-work-role",
        ),
        pytest.param(
            _TRIAGE_ANSWER + "[roles.test]\nkind = 'work'\nquestion_triage = 'answer-opus'\n"
            "needs_human_triage = true\n",
            True,
            None,
            id="true",
        ),
        pytest.param(
            _TRIAGE_ANSWER + "[roles.test]\nkind = 'work'\nquestion_triage = 'answer-opus'\n"
            "needs_human_triage = false\n",
            False,
            None,
            id="false",
        ),
        pytest.param(
            _TRIAGE_ANSWER + "[roles.test]\nkind = 'work'\nquestion_triage = 'answer-opus'\n",
            None,
            None,
            id="no-key",
        ),
    ],
)
def test_req279_needs_human_triage_validation(tmp_path, roles, expected, error_role):
    if error_role:
        with pytest.raises(ConfigError) as error:
            load(tmp_path, roles=roles)
        assert f"[roles.{error_role}] needs_human_triage" in str(error.value)
    else:
        cfg = load(tmp_path, roles=roles)
        assert cfg.roles["test"].get("needs_human_triage") is expected
