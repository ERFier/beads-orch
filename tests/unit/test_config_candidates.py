"""Config.load validation of [candidates] and roles of kind "rank" (ADR-0025 Decision 10)."""

from __future__ import annotations

import os

import pytest

from beads_orch.platform.config import CANDIDATES_DEFAULTS, Config, ConfigError

RANK = '[roles.rank]\nkind = "rank"\ntool = "t"\n'


def write(tmp_path, head="", roles=RANK, level="", extra_repo=""):
    p = tmp_path / "orch.toml"
    p.write_text(
        f'{head}\n[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n{level}\n'
        f"{extra_repo}\n[roles]\n{roles}\n",
        encoding="utf-8",
    )
    return p


def load(tmp_path, head="", **kw):
    return Config().load(write(tmp_path, head, **kw))


def test_req136_a_no_table_gives_defaults(tmp_path):
    cfg = load(tmp_path, roles="")
    assert cfg.candidates == CANDIDATES_DEFAULTS


def test_req136_a_full_table(tmp_path):
    head = '[candidates]\nrole = "r"\nautonomy = 2\non_change_merged = true\nevery_h = 6\n'
    roles = '[roles.r]\nkind = "rank"\ntools = ["t"]\n[tools.t]\ncmd = ["x"]\n'
    cfg = load(tmp_path, head, roles=roles)
    assert cfg.candidates == {"role": "r", "autonomy": 2, "on_change_merged": True, "every_h": 6}


def test_req136_a_partial_table_keeps_defaults(tmp_path):
    cfg = load(tmp_path, "[candidates]\nautonomy = 1\n")
    assert cfg.candidates == {**CANDIDATES_DEFAULTS, "autonomy": 1}


def test_req136_b_autonomy_3_needs_pipeline(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, "[candidates]\nautonomy = 3\n")
    assert str(e.value) == (
        "orch.toml: [candidates] autonomy = 3 needs the change pipeline: add a propose step "
        "to a [repos.<db>.pipeline]; use 0, 1 or 2 otherwise"
    )


@pytest.mark.parametrize("v", ["true", '"2"', "2.0", "-1", "4"])
def test_req136_b_bad_autonomy(tmp_path, v):
    with pytest.raises(ConfigError, match="autonomy must be 0, 1, 2 or 3"):
        load(tmp_path, f"[candidates]\nautonomy = {v}\n")


@pytest.mark.parametrize(
    ("head", "msg"),
    [
        ("candidates = 5", "orch.toml: [candidates] must be a table, got 5"),
        (
            "[candidates]\nlimit = 1",
            "orch.toml: [candidates] unknown key 'limit'; "
            "known: autonomy, every_h, on_change_merged, role",
        ),
        (
            '[candidates]\nrole = ""',
            "orch.toml: [candidates] role must be a non-empty string, got ''",
        ),
        (
            "[candidates]\nrole = 1",
            "orch.toml: [candidates] role must be a non-empty string, got 1",
        ),
        (
            '[candidates]\nrole = "nope"',
            "orch.toml: [candidates] role 'nope' is not defined in [roles]",
        ),
        (
            "[candidates]\non_change_merged = 1",
            "orch.toml: [candidates] on_change_merged must be true or false, got 1",
        ),
        (
            "[candidates]\nevery_h = 0",
            "orch.toml: [candidates] every_h must be an integer >= 1, got 0",
        ),
        (
            "[candidates]\nevery_h = true",
            "orch.toml: [candidates] every_h must be an integer >= 1, got True",
        ),
    ],
)
def test_req136_c_bad_table(tmp_path, head, msg):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, head)
    assert str(e.value) == msg


def test_req136_c_role_of_wrong_kind(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, '[candidates]\nrole = "w"', roles='[roles.w]\nkind = "work"\n')
    assert str(e.value) == (
        "orch.toml: [candidates] role 'w' must have kind = \"rank\", got 'work'"
    )


def test_req136_c_level_mismatch(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(
            tmp_path,
            "[candidates]",
            level='level = "system"',
            extra_repo='[repos.other]\npath = "other"\nlevel = "repo"',
        )
    assert str(e.value) == (
        "orch.toml: [candidates] role 'rank' has level 'repo', but the ranking ticket goes to "
        "the system repo 'sys' of level 'system'; set level = 'system' in [roles.rank]"
    )


def test_req136_c_level_match(tmp_path):
    roles = RANK + 'level = "system"\n'
    cfg = load(tmp_path, "[candidates]", level='level = "system"', roles=roles)
    assert cfg.candidates["role"] == "rank"


def test_req136_c_missing_role_key_needs_rank_role(tmp_path):
    with pytest.raises(ConfigError, match="is not defined in \\[roles\\]"):
        load(tmp_path, "[candidates]\nautonomy = 1", roles="")


def test_req136_c_rank_role_needs_tool(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, roles='[roles.r2]\nkind = "rank"\n')
    assert str(e.value) == 'orch.toml: [roles.r2] kind "rank" needs tool or tools'


def test_req136_c_reload_keeps_previous(tmp_path, capsys):
    p = write(tmp_path, "[candidates]\nautonomy = 1")
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, '[candidates]\nautonomy = "2"')
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.candidates["autonomy"] == 1
    assert "config reload failed" in capsys.readouterr().out
