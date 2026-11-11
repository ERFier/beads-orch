"""`[repos.<db>.review_requests]` loading and the review provider registry (ADR-0090)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import reviewreq as adapters_reviewreq
from beads_orch.platform import hooks
from beads_orch.platform.config import Config, ConfigError

BASE = (
    '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\nlevel = "system"\n'
    '[repos.app]\npath = "app"\n[roles]\n'
)
GOOD = {
    "provider": '"github"',
    "project": '"acme/app"',
    "token": '{ secret = "gh" }',
}


def toml_of(table):
    lines = "".join(f"{k} = {v}\n" for k, v in table.items())
    return BASE + "[repos.app.review_requests]\n" + lines


def load(tmp_path, table=None, **changes):
    path = tmp_path / "orch.toml"
    path.write_text(BASE if table is None else toml_of({**table, **changes}), encoding="utf-8")
    return Config().load(path)


def fails(tmp_path, match, **changes):
    with pytest.raises(ConfigError, match=match):
        load(tmp_path, GOOD, **changes)


def test_no_table_means_no_settings(tmp_path):
    cfg = load(tmp_path)
    assert adapters_reviewreq.settings("app", cfg) is None


def test_defaults_are_filled(tmp_path):
    got = adapters_reviewreq.settings("app", load(tmp_path, GOOD))
    assert got and got["remote"] == "origin" and got["approvers"] == []
    assert got["api_url"] == "https://api.github.com"


def test_req460_unknown_provider(tmp_path):
    fails(tmp_path, r"\[repos.app.review_requests\] provider.*github.*gitlab", provider='"gitea"')


@pytest.mark.parametrize("url", ["http://127.0.0.1:9/api", "http://localhost/api", "https://h/x"])
def test_api_url_accepted(tmp_path, url):
    assert (
        adapters_reviewreq.settings("app", load(tmp_path, GOOD, api_url=f'"{url}"'))["api_url"]
        == url
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://git.example.com/api/v4",
        "https://user:pw@git.example.com",
        "https://git.example.com/api?x=1",
        "ftp://git.example.com",
    ],
)
def test_api_url_refused(tmp_path, url):
    fails(tmp_path, "api_url", api_url=f'"{url}"')


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("colour", '"red"'),
        ("provider", "3"),
        ("project", '"has space"'),
        ("project", f'"{"x" * 201}"'),
        ("project", "1"),
        ("remote", '"-evil"'),
        ("remote", "true"),
        ("approvers", '"alice"'),
        ("approvers", "[" + ", ".join('"a"' for _ in range(51)) + "]"),
        ("approvers", '["bad login"]'),
    ],
)
def test_bad_values_name_the_key(tmp_path, key, value):
    fails(tmp_path, rf"\[repos.app.review_requests\] {key}", **{key: value})


def test_missing_required_key(tmp_path):
    path = tmp_path / "orch.toml"
    path.write_text(toml_of({"provider": '"github"', "project": '"a/b"'}), encoding="utf-8")
    with pytest.raises(ConfigError, match="token is required"):
        Config().load(path)


def test_req461_built_in_providers():
    assert {"github", "gitlab"} <= set(hooks.REVIEW_PROVIDERS)
    with pytest.raises(ValueError, match="github is built in"):
        hooks.review_provider("github")
    with pytest.raises(ValueError, match="bad review provider name"):
        hooks.review_provider("Bad_Name")


def test_req461_plugin_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(hooks, "REVIEW_PROVIDERS", dict(hooks.REVIEW_PROVIDERS))
    logs = []
    monkeypatch.setattr(hooks, "log", logs.append)

    class Forgejo(adapters_reviewreq.Provider):
        default_api_url = "https://codeberg.org/api/v1"

    class Forgejo2(Forgejo):
        pass

    hooks.review_provider("forgejo")(Forgejo)
    hooks.review_provider("forgejo")(Forgejo2)
    assert hooks.REVIEW_PROVIDERS["forgejo"] is Forgejo2
    assert logs == ["review: provider forgejo replaced"]
    got = adapters_reviewreq.settings("app", load(tmp_path, GOOD, provider='"forgejo"'))
    assert got["api_url"] == "https://codeberg.org/api/v1"


def test_req462_literal_token(tmp_path):
    fails(tmp_path, r"\[repos.app.review_requests\] token", **{"token": '"ghp_abc"'})


def test_req460_unregistered_provider_with_plugins_stops_startup(tmp_path, monkeypatch, capsys):
    path = tmp_path / "orch.toml"
    path.write_text(
        toml_of({**GOOD, "provider": '"gitea"'}) + "[plugins]\nmodules = []\n", encoding="utf-8"
    )
    cfg = Config().load(path)
    monkeypatch.setattr(hooks, "C", cfg)
    monkeypatch.setattr(hooks, "_loaded", False)
    with pytest.raises(SystemExit) as excinfo:
        hooks.load_plugins()
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert "[repos.app.review_requests] provider" in err
    assert "github" in err and "gitlab" in err


def test_token_subkeys_are_secret_class_and_api_url_policy():
    from beads_orch.platform import confkeys

    assert confkeys.lookup("repos.app.review_requests.token.secret").cls == "secret"
    assert confkeys.lookup("repos.app.review_requests.token.env").cls == "secret"
    assert confkeys.lookup("repos.app.review_requests.api_url").cls == "policy"
