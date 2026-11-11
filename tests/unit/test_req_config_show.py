from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beads_orch.app.gate import rule_components as components
from beads_orch.platform.layers import (
    Layer,
    Loaded,
    Selection,
    merge,
    records,
    render_json,
    render_text,
    scope_lines,
)


def lay(scope: str, source: str, data: dict, lines: dict | None = None, repo: str | None = None):
    return Layer(scope, source, data, lines or {}, repo)


def cfg_of(layers: list[Layer], states: dict | None = None) -> SimpleNamespace:
    states = states or {lay_.scope: "loaded" for lay_ in layers}
    return SimpleNamespace(layers=Loaded(layers, merge(layers), states=states))


def by_key(recs, key):
    return next(r for r in recs if r.key == key)


def test_req449_repo_value_over_workspace_value() -> None:
    ws = lay(
        "workspace",
        "orch.toml",
        {"repos": {"app": {"test_command": "make"}}},
        {"repos.app.test_command": 71},
    )
    repo = lay(
        "repo",
        "app@develop:.orch/repo.toml",
        {"repos": {"app": {"test_command": "make test"}}},
        {"repos.app.test_command": 3},
        repo="app",
    )
    recs = records(cfg_of([ws, repo]), Selection())
    rec = by_key(recs, "repos.app.test_command")
    assert (rec.value, rec.scope, rec.source, rec.line) == (
        "make test",
        "repo",
        "app@develop:.orch/repo.toml",
        3,
    )
    assert [(o["scope"], o["source"], o["line"]) for o in rec.overrides] == [
        ("workspace", "orch.toml", 71)
    ]
    assert "overrides workspace orch.toml:71" in render_text(recs, [], [])


def test_req449_locked_key() -> None:
    team = lay(
        "team",
        "acme==1.4.0:orch-team.toml",
        {"general": {"max_attempts": 4}, "layer": {"lock": ["general.max_attempts"]}},
        {"general.max_attempts": 2, "layer.lock": 1},
    )
    recs = records(cfg_of([team]), Selection())
    rec = by_key(recs, "general.max_attempts")
    assert rec.locked_by == {"source": "acme==1.4.0:orch-team.toml", "line": 1}
    assert "locked by acme==1.4.0:orch-team.toml:1" in render_text(recs, [], [])


def test_req449_ignored_repo_file() -> None:
    ws = lay("workspace", "orch.toml", {"general": {"max_attempts": 3}})
    reason = "general.gate_shell: not allowed in the repo scope"
    cfg = cfg_of([ws], {"workspace": "loaded", "repo.app": f"ignored: {reason}"})
    scopes = scope_lines(cfg)
    ignored = next(s for s in scopes if s["scope"] == "repo.app")
    assert ignored["state"] == "ignored"
    assert "general.gate_shell" in ignored["reason"]
    text = render_text(records(cfg, Selection()), scopes, [])
    assert f"ignored: {reason}" in text
    key_lines = [ln for ln in text.splitlines() if not ln.startswith("scope ")]
    assert not any(".orch/repo.toml" in ln for ln in key_lines)


def secret_cfg(old: dict, new: dict | None = None) -> SimpleNamespace:
    ws = lay("workspace", "orch.toml", {"notify": {"ntfy_token": old}}, {"notify.ntfy_token": 71})
    layers = [ws]
    if new is not None:
        layers.append(
            lay("user", "user.toml", {"notify": {"ntfy_token": new}}, {"notify.ntfy_token": 4})
        )
    return cfg_of(layers)


def test_req451_environment_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORCH_SECRET_NTFY", "tk_123")
    cfg = secret_cfg({"secret": "ntfy"})
    recs = records(cfg, Selection())
    rec = by_key(recs, "notify.ntfy_token")
    assert rec.value is None
    assert rec.secret == {"source": "env ORCH_SECRET_NTFY", "resolves": True}
    text = render_text(recs, scope_lines(cfg), [])
    out = json.dumps(render_json(Selection(), recs, scope_lines(cfg), []))
    assert "tk_123" not in text + out
    assert "<secret env ORCH_SECRET_NTFY, resolves>" in text


def test_req451_plain_value_overridden() -> None:
    cfg = cfg_of(
        [
            lay(
                "workspace",
                "orch.toml",
                {"notify": {"ntfy_token": "old_456"}},
                {"notify.ntfy_token": 71},
            ),
            lay(
                "user", "user.toml", {"notify": {"ntfy_token": "new_789"}}, {"notify.ntfy_token": 4}
            ),
        ]
    )
    recs = records(cfg, Selection())
    rec = by_key(recs, "notify.ntfy_token")
    assert rec.secret == {"source": "plain", "resolves": True}
    assert rec.overrides == [{"scope": "workspace", "source": "orch.toml", "line": 71}]
    out = render_text(recs, [], []) + json.dumps(render_json(Selection(), recs, [], []))
    assert "old_456" not in out and "new_789" not in out


def test_req451_unresolved_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ORCH_SECRET_MISSING", raising=False)
    rec = by_key(records(secret_cfg({"secret": "missing"}), Selection()), "notify.ntfy_token")
    assert rec.secret is not None and rec.secret["resolves"] is False


def test_req452_same_data() -> None:
    ws = lay(
        "workspace",
        "orch.toml",
        {"general": {"max_attempts": 5, "gate_shell": ["sh", "-c"]}},
        {"general.max_attempts": 9, "general.gate_shell": 10},
    )
    user = lay("team", "team.toml", {"general": {"max_attempts": 3}}, {"general.max_attempts": 2})
    cfg = cfg_of([user, ws])
    recs = records(cfg, Selection())
    scopes = scope_lines(cfg)
    text = render_text(recs, scopes, [])
    doc = render_json(Selection(), recs, scopes, [])
    assert doc["v"] == 1
    key_lines = [ln for ln in text.splitlines() if not ln.startswith("scope ")]
    assert len(key_lines) == len(doc["keys"])
    for line, entry in zip(key_lines, doc["keys"], strict=True):
        assert line.startswith(f"{entry['key']} = {json.dumps(entry['value'])}")
        if entry["scope"] == "orch":
            assert "orch default" in line
        else:
            assert f"{entry['scope']} {entry['source']}:{entry['line']}" in line
        for o in entry["overrides"]:
            assert f"{o['scope']} {o['source']}:{o['line']}" in line
    assert [s["scope"] for s in doc["scopes"]] == [s["scope"] for s in scopes]


def test_req452_diff_keeps_changed_keys() -> None:
    ws = lay(
        "workspace",
        "orch.toml",
        {"general": {"max_attempts": 5, "gate_shell": ["bash", "-lc"]}},
    )
    cfg = cfg_of([ws])
    keys = {r.key for r in records(cfg, Selection(diff=True))}
    assert "general.max_attempts" in keys
    assert "general.gate_shell" not in keys
    assert "general.gate_shell" in {r.key for r in records(cfg, Selection())}


def test_req452_key_filter_keeps_keys_below() -> None:
    ws = lay("workspace", "orch.toml", {"general": {"max_attempts": 5}})
    keys = {r.key for r in records(cfg_of([ws]), Selection(key="general"))}
    assert keys and all(k.startswith("general.") for k in keys)


def test_req452_control_characters_masked_in_text() -> None:
    ws = lay("workspace", "orch.toml", {"workspace": {"prompts_dir": "a\x1b[2J\nb"}})
    text = render_text(records(cfg_of([ws]), Selection()), [], [])
    assert "\x1b" not in text
    assert text.count("\n") == len(text.splitlines())
    assert "a?[2J?b" in text


def test_req452_components_use_gate_rule_selection() -> None:
    rules = [
        {"name": "docs", "paths": ["docs/**"], "command": "make docs"},
        {"name": "code", "paths": ["src/**"], "command": "make code"},
    ]
    ws = lay(
        "workspace",
        "orch.toml",
        {"repos": {"app": {"gate_rules": rules}}},
        {"repos.app.gate_rules": 12},
    )
    comps = components(cfg_of([ws]), "app", ["docs/a.md"])
    assert {c["stage"] for c in comps} == {"attempt", "integration", "base"}
    first = comps[0]
    assert [r["name"] for r in first["rules"]] == ["docs"]
    assert first["rules"][0]["source"] == "orch.toml" and first["rules"][0]["line"] == 12
    assert first["command"] == "make docs"


def test_req451_overridden_plain_and_failing_keyring_leak_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    def boom(service: str, name: str) -> str:
        raise RuntimeError("backend says KR_BOOM_SECRET")

    monkeypatch.setitem(sys.modules, "keyring", types.SimpleNamespace(get_password=boom))
    monkeypatch.delenv("ORCH_SECRET_BOOM", raising=False)
    user = lay(
        "user",
        "user.toml",
        {
            "notify": {
                "ntfy_token": "plain_OLDSECRET",
                "ntfy_url": "https://ntfy.sh/t?token=tk_URLSECRET",
            }
        },
        {"notify.ntfy_token": 3, "notify.ntfy_url": 2},
    )
    ws = lay(
        "workspace",
        "orch.toml",
        {"notify": {"ntfy_token": {"secret": "boom"}}},
        {"notify.ntfy_token": 9},
    )
    cfg = cfg_of([user, ws])
    seen = 0
    for sel in (Selection(), Selection(diff=True), Selection(key="notify")):
        recs = records(cfg, sel)
        out = render_text(recs, scope_lines(cfg), []) + json.dumps(
            render_json(sel, recs, scope_lines(cfg), [])
        )
        for leak in ("plain_OLDSECRET", "tk_URLSECRET", "KR_BOOM_SECRET"):
            assert leak not in out, (sel, leak)
        seen += 1
    rec = by_key(records(cfg, Selection()), "notify.ntfy_token")
    assert rec.secret is not None and rec.secret["resolves"] is False
    assert rec.overrides == [{"scope": "user", "source": "user.toml", "line": 3}]
    assert by_key(records(cfg, Selection()), "notify.ntfy_url").secret == {
        "source": "plain",
        "resolves": True,
    }
    assert seen == 3


def test_req452_json_round_trips_hostile_repo_notes() -> None:
    hostile = 'q"uote \\ back\x1b[31m\x07\x00\nnew sep'
    repo = lay(
        "repo",
        "app@main:.orch/repo.toml",
        {"repos": {"app": {"notes": hostile}}},
        {"repos.app.notes": 1},
        "app",
    )
    ws = lay(
        "workspace",
        "orch.toml",
        {"repos": {"app": {"path": "app"}}},
        {"repos.app.path": 1},
    )
    cfg = cfg_of([ws, repo])
    recs = records(cfg, Selection(key="repos.app.notes"))
    doc = json.loads(json.dumps(render_json(Selection(), recs, scope_lines(cfg), [])))
    got = [k for k in doc["keys"] if k["key"] == "repos.app.notes"]
    assert [k["value"] for k in got] == [hostile]
    text = render_text(recs, scope_lines(cfg), [])
    assert not any(c in text for c in "\x1b\x07\x00")
