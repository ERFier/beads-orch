from __future__ import annotations

import pytest

from beads_orch.platform.layers import Layer, LayerError, check_layer, effective, merge


def lay(scope: str, source: str, data: dict, lines: dict | None = None, repo: str | None = None):
    return Layer(scope, source, data, lines or {}, repo)


def test_req439_machine_beats_team() -> None:
    team = lay("team", "team.toml", {"notify": {"channels": ["ntfy"]}}, {"notify.channels": 2})
    machine = lay("machine", "machine.toml", {"notify": {"channels": []}}, {"notify.channels": 5})
    merged = merge([team, machine])
    s = effective(merged, "notify.channels")
    assert merged.data["notify"]["channels"] == []
    assert s.scope == "machine"
    assert [(o.scope, o.source, o.line, o.value) for o in s.overrides] == [
        ("team", "team.toml", 2, ["ntfy"])
    ]


def test_req439_default_from_the_catalog() -> None:
    merged = merge([lay("workspace", "orch.toml", {"general": {"max_attempts": 3}})])
    s = effective(merged, "general.gate_shell")
    assert s.scope == "orch"
    assert s.value == ["bash", "-lc"]
    assert "gate_shell" not in merged.data["general"]


def test_req441_roles_added_from_two_scopes() -> None:
    team = lay("team", "t.toml", {"roles": {"a": {"description": "A"}}})
    ws = lay("workspace", "o.toml", {"roles": {"b": {"description": "B"}}})
    assert merge([team, ws]).data == {
        "roles": {"a": {"description": "A"}, "b": {"description": "B"}}
    }


def test_req441_array_replaced() -> None:
    docs = [{"paths": ["docs/**"], "command": "docs"}, {"paths": ["src/**"], "command": "code"}]
    allr = [{"paths": ["**"], "command": "all"}]
    ws = lay("workspace", "o.toml", {"repos": {"app": {"gate_rules": docs}}})
    repo = lay("repo", ".orch/repo.toml", {"repos": {"app": {"gate_rules": allr}}}, repo="app")
    merged = merge([ws, repo])
    assert merged.data["repos"]["app"]["gate_rules"] == allr
    assert effective(merged, "repos.app.gate_rules").overrides[0].value == docs


def test_req441_unset() -> None:
    ws = lay("workspace", "o.toml", {"repos": {"app": {"attempt_test_command": "pytest"}}})
    repo = lay(
        "repo",
        "repo.toml",
        {"layer": {"unset": ["attempt_test_command"]}},
        {"layer.unset": 1},
        repo="app",
    )
    merged = merge([ws, repo])
    s = merged.settings["repos.app.attempt_test_command"]
    assert s.unset and s.source == "repo.toml" and s.overrides[0].value == "pytest"
    assert "repos" not in merged.data
    assert "layer" not in merged.data


def test_req441_unknown_layer_key() -> None:
    bad = lay("team", "t.toml", {"layer": {"drop": ["x"]}}, {"layer.drop": 2})
    with pytest.raises(LayerError, match=r"t\.toml:2: .*layer\.drop"):
        merge([bad])


def test_req442_team_locks_the_gate_shell() -> None:
    bad = lay("team", "t.toml", {"layer": {"lock": ["general.gate_shell"]}}, {"layer.lock": 4})
    with pytest.raises(LayerError) as e:
        check_layer(bad, strict=True)
    assert "t.toml:4" in str(e.value) and "general.gate_shell" in str(e.value)
    assert "allowed: machine, workspace" in str(e.value)


def test_req442_lock_below_a_table() -> None:
    team = lay("team", "t.toml", {"layer": {"lock": ["notify.events"]}}, {"layer.lock": 3})
    ws = lay(
        "workspace",
        "o.toml",
        {"notify": {"events": {"merged": {"enabled": True}}}},
        {"notify.events.merged.enabled": 7},
    )
    with pytest.raises(LayerError) as e:
        merge([team, ws])
    msg = str(e.value)
    assert (
        "notify.events.merged.enabled" in msg and "t.toml:3" in msg and msg.startswith("o.toml:7")
    )


def test_req442_workspace_lock_repo_set() -> None:
    ws = lay(
        "workspace",
        "o.toml",
        {"layer": {"lock": ["repos.app.test_command"]}, "repos": {"app": {"test_command": "x"}}},
        {"layer.lock": 9, "repos.app.test_command": 8},
    )
    repo = lay(
        "repo",
        "repo.toml",
        {"repos": {"app": {"test_command": "y"}}},
        {"repos.app.test_command": 2},
        repo="app",
    )
    with pytest.raises(LayerError) as e:
        merge([ws, repo])
    assert e.value.key == "repos.app.test_command"
    assert "repo.toml:2" in str(e.value) and "o.toml:9" in str(e.value)
    # the locking layer itself may set it; the lock shows in provenance
    assert merge([ws]).settings["repos.app.test_command"].locked_by == ("o.toml", 9)


def test_req442_repo_lock_is_relative() -> None:
    repo = lay("repo", "r.toml", {"layer": {"lock": ["gate_rules"]}}, {"layer.lock": 1}, repo="app")
    later = lay("component", "c.toml", {"repos": {"app": {"gate_rules": []}}})
    with pytest.raises(LayerError, match="repos.app.gate_rules"):
        merge([repo, later])


def test_req443_gate_command_in_the_user_file() -> None:
    user = lay(
        "user", "u.toml", {"repos": {"app": {"test_command": "x"}}}, {"repos.app.test_command": 6}
    )
    with pytest.raises(LayerError) as e:
        check_layer(user, strict=True)
    assert str(e.value) == (
        "u.toml:6: repos.app.test_command may not be set in the user scope "
        "(allowed: workspace, repo)"
    )


def test_req443_unknown_key_in_the_team_file() -> None:
    team = lay("team", "t.toml", {"general": {"max_attemps": 3}}, {"general.max_attemps": 5})
    with pytest.raises(LayerError, match=r"t\.toml:5: unknown key general\.max_attemps"):
        check_layer(team, strict=True)
    check_layer(team, strict=False)


def test_req443_secret_value_never_in_error() -> None:
    team = lay(
        "team", "t.toml", {"notify": {"ntfy_token": "s3cr3t-value"}}, {"notify.ntfy_token": 1}
    )
    with pytest.raises(LayerError) as e:
        merge([team])
    assert "s3cr3t-value" not in str(e.value) and "ntfy_token" in str(e.value)


def test_req442_wildcard_lock_is_rejected() -> None:
    ws = lay(
        "workspace", "o.toml", {"layer": {"lock": ["repos.*.test_command"]}}, {"layer.lock": 2}
    )
    with pytest.raises(LayerError, match="layer.lock"):
        merge([ws])


def test_req442_setting_an_ancestor_of_a_locked_key_fails() -> None:
    team = lay(
        "team",
        "t.toml",
        {"layer": {"lock": ["notify.events"]}, "notify": {"events": {"merged": {"enabled": True}}}},
        {"layer.lock": 1},
    )
    later = lay("workspace", "o.toml", {"notify": {"events": {"merged": False}}})
    with pytest.raises(LayerError, match="locked by t.toml:1"):
        merge([team, later])


def test_req443_deep_nesting_is_a_layer_error() -> None:
    deep: dict = {}
    node = deep
    for _ in range(3000):
        node["a"] = {}
        node = node["a"]
    with pytest.raises(LayerError, match="nesting too deep"):
        merge([lay("repo", "r.toml", {"repos": {"app": deep}}, repo="app")])


def test_req443_repo_layer_outside_its_repo_is_rejected() -> None:
    other = lay("repo", "r.toml", {"repos": {"other": {"test_command": "x"}}}, repo="app")
    with pytest.raises(LayerError, match="outside this repo"):
        merge([other])


@pytest.mark.parametrize(("name", "key"), [("lock", "general"), ("unset", "notify")])
def test_req442_team_cannot_lock_or_unset_a_prefix_it_only_partly_may_set(
    name: str, key: str
) -> None:
    layer = lay("team", "team.toml", {"layer": {name: [key]}}, {f"layer.{name}": 1})
    with pytest.raises(LayerError) as exc:
        check_layer(layer, strict=True)
    assert key in str(exc.value)
    assert "team.toml" in str(exc.value)


def test_req444_b_team_unset_of_a_workspace_only_key() -> None:
    team = lay(
        "team",
        "team.toml",
        {"layer": {"unset": ["general.gate_shell"]}, "notify": {"ntfy_token": "s3cr3t-value"}},
        {"layer.unset": 4},
    )
    with pytest.raises(LayerError) as exc:
        merge([team])
    text = str(exc.value)
    assert "team.toml:4" in text and "general.gate_shell" in text
    assert "team scope" in text and "allowed:" in text
    assert "s3cr3t-value" not in text


def test_req444_b_team_unset_of_a_key_it_may_set_still_merges() -> None:
    ws = lay("workspace", "o.toml", {"notify": {"channels": ["ntfy"]}})
    team = lay("team", "t.toml", {"layer": {"unset": ["notify.channels"]}}, {"layer.unset": 1})
    s = merge([ws, team]).settings["notify.channels"]
    assert s.unset and s.source == "t.toml"


def test_req444_b_user_unset_of_a_prefix_with_a_foreign_key() -> None:
    user = lay("user", "user.toml", {"layer": {"unset": ["general"]}}, {"layer.unset": 3})
    with pytest.raises(LayerError, match=r"user\.toml:3: general may not be set in the user"):
        merge([user])


@pytest.mark.parametrize(
    ("scope", "key"),
    [
        ("user", "general.gate_shell"),
        ("user", "repos.app.gate_backends"),
        ("user", "repos.app.approval"),
        ("machine", "repos.app.approval"),
        ("machine", "repos.app.test_command"),
        ("machine", "repos.app"),
    ],
)
def test_req444_b_user_and_machine_unset_of_a_key_outside_their_scope(scope: str, key: str) -> None:
    layer = lay(scope, f"{scope}.toml", {"layer": {"unset": [key]}}, {"layer.unset": 7})
    with pytest.raises(LayerError) as exc:
        merge([layer])
    text = str(exc.value)
    assert f"{scope}.toml:7" in text and key in text and f"{scope} scope" in text
