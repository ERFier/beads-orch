"""Secret-reference contracts and offline keyring behaviour (ADR-0035)."""

from __future__ import annotations

import ast
import sys
import tomllib
import traceback
import types
from pathlib import Path

import pytest

from beads_orch.platform import secrets

REF = {"secret": "ntfy-url"}
SERVICE = secrets.DEFAULT_SERVICE
ROOT = Path(__file__).resolve().parents[2]


class KeyringLocked(Exception):
    pass


@pytest.fixture
def fake_keyring(monkeypatch):
    module = types.ModuleType("keyring")
    entries = {}
    calls = []

    def get_password(service, name):
        calls.append(("get", service, name))
        return entries.get((service, name))

    def set_password(service, name, value):
        calls.append(("set", service, name, value))
        entries[service, name] = value

    def delete_password(service, name):
        calls.append(("delete", service, name))
        del entries[service, name]

    module.get_password = get_password
    module.set_password = set_password
    module.delete_password = delete_password
    monkeypatch.setitem(sys.modules, "keyring", module)
    return module, entries, calls


@pytest.fixture
def no_keyring(monkeypatch):
    monkeypatch.setitem(sys.modules, "keyring", None)


@pytest.fixture(autouse=True)
def isolated_secrets(monkeypatch):
    monkeypatch.delenv("ORCH_SECRET_NTFY_URL", raising=False)
    monkeypatch.delenv("ORCH_SECRET_NTFY_TOKEN", raising=False)
    monkeypatch.delenv("NTFY_TOKEN", raising=False)
    monkeypatch.setattr(secrets, "_provider", lambda: {})


@pytest.mark.parametrize(
    "ref,env,service,stored,expected,calls",
    [
        (REF, ("ORCH_SECRET_NTFY_URL", "env-value"), SERVICE, "stored", "env-value", []),
        (
            {"secret": "ntfy-url", "env": "NTFY_TOKEN"},
            ("NTFY_TOKEN", "token"),
            SERVICE,
            "stored",
            "token",
            [],
        ),
        (REF, None, "ws-a", "stored", "stored", [("get", "ws-a", "ntfy-url")]),
        (
            REF,
            ("ORCH_SECRET_NTFY_URL", ""),
            SERVICE,
            "stored",
            "stored",
            [("get", SERVICE, "ntfy-url")],
        ),
    ],
)
def test_req198_resolution(ref, env, service, stored, expected, calls, fake_keyring, monkeypatch):
    _, entries, recorded = fake_keyring
    entries[service, "ntfy-url"] = stored
    if env:
        monkeypatch.setenv(*env)
    # A lookup reads only its selected variable, and never iterates the environment.
    selected = env[0] if env else "ORCH_SECRET_NTFY_URL"
    environment = {env[0]: env[1]} if env else {}
    reads = []

    class Environment:
        def get(self, name):
            reads.append(name)
            return environment.get(name)

    monkeypatch.setattr(secrets, "os", types.SimpleNamespace(environ=Environment()))
    assert secrets.resolve(ref, secrets.URL_KEY, service) == expected
    assert reads == [selected]
    assert recorded == calls


def test_req198_empty_sources(fake_keyring, monkeypatch):
    _, entries, calls = fake_keyring
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "")
    entries[SERVICE, "ntfy-url"] = ""
    with pytest.raises(secrets.SecretError) as caught:
        secrets.resolve(REF, secrets.URL_KEY)
    assert (
        caught.value.places == "env ORCH_SECRET_NTFY_URL empty; keyring beads-orch/ntfy-url empty"
    )
    assert calls == [("get", SERVICE, "ntfy-url")]


def test_req198_no_cache(fake_keyring):
    _, entries, _ = fake_keyring
    entries[SERVICE, "ntfy-url"] = "first"
    assert secrets.resolve(REF, secrets.URL_KEY) == "first"
    entries[SERVICE, "ntfy-url"] = "second"
    assert secrets.resolve(REF, secrets.URL_KEY) == "second"


@pytest.mark.parametrize(
    "value,env,stored,expected",
    [
        (REF, "env-value", "stored", "env ORCH_SECRET_NTFY_URL"),
        (REF, None, "stored", "keyring beads-orch/ntfy-url"),
        ("literal-value", None, None, "literal"),
        ("", None, None, "literal"),
        (None, None, None, "not set"),
    ],
)
def test_req198_source(value, env, stored, expected, fake_keyring, monkeypatch):
    _, entries, _ = fake_keyring
    entries[SERVICE, "ntfy-url"] = stored
    if env is not None:
        monkeypatch.setenv("ORCH_SECRET_NTFY_URL", env)
    assert secrets.source(value, secrets.URL_KEY) == expected
    if value is None or isinstance(value, str):
        assert secrets.resolve(value, secrets.URL_KEY) == (value or "")


@pytest.mark.parametrize("key", [secrets.URL_KEY, None])
def test_req199_nothing_found(key, fake_keyring):
    places = "env ORCH_SECRET_NTFY_URL unset; keyring beads-orch/ntfy-url empty"
    with pytest.raises(secrets.SecretError) as caught:
        secrets.resolve(REF, key)
    prefix = "[notify] ntfy_url: " if key else ""
    assert str(caught.value) == prefix + f"secret 'ntfy-url' not found ({places})"
    assert caught.value.name == "ntfy-url"
    assert caught.value.places == places


@pytest.mark.parametrize("operation", ["lookup", "store", "remove-get", "remove-delete"])
def test_req199_backend_error(operation, fake_keyring, monkeypatch):
    module, entries, _ = fake_keyring

    def locked(*args):
        raise KeyringLocked("item s3cr3t locked")

    method = {
        "lookup": "get_password",
        "store": "set_password",
        "remove-get": "get_password",
        "remove-delete": "delete_password",
    }[operation]
    stored_value = "s3cr3t"
    entries[SERVICE, "ntfy-url"] = stored_value
    monkeypatch.setattr(module, method, locked)
    with pytest.raises(secrets.SecretError) as caught:
        if operation == "lookup":
            secrets.resolve(REF, secrets.URL_KEY)
        elif operation == "store":
            secrets.store("ntfy-url", stored_value, SERVICE)
        else:
            secrets.remove("ntfy-url", SERVICE)
    error = caught.value
    backend = "keyring beads-orch/ntfy-url failed: KeyringLocked"
    if operation == "lookup":
        assert error.places == "env ORCH_SECRET_NTFY_URL unset; " + backend
    else:
        assert str(error) == backend
        assert error.name is None and error.places is None
    assert error.__suppress_context__
    assert "s3cr3t" not in str(error) + repr(error) + "".join(traceback.format_exception(error))


def test_req199_missing_extra(no_keyring):
    with pytest.raises(secrets.SecretError) as caught:
        secrets.resolve(REF, secrets.URL_KEY)
    assert caught.value.places == "env ORCH_SECRET_NTFY_URL unset; " + secrets.EXTRA_HINT


def test_req200_optional_extra(no_keyring, monkeypatch):
    assert not secrets.has_keyring()
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "env-value")
    assert secrets.resolve(REF, secrets.URL_KEY) == "env-value"
    monkeypatch.delenv("ORCH_SECRET_NTFY_URL")
    with pytest.raises(secrets.SecretError, match=r"beads-orch\[keyring\]"):
        secrets.resolve(REF, secrets.URL_KEY)


def test_req200_dependency_contract():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["dependencies"] == []
    requirements = project["optional-dependencies"]["keyring"]
    assert requirements == ["keyring>=25,<27"]
    imports = []
    dynamic = ("importlib.import_module", "import_module", "__import__", "importlib.__import__")
    for path in (ROOT / "src/beads_orch").rglob("*.py"):
        tree = ast.parse(path.read_text())
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            is_keyring = (
                (
                    isinstance(node, ast.Import)
                    and any(n.name.split(".")[0] == "keyring" for n in node.names)
                )
                or (
                    isinstance(node, ast.ImportFrom)
                    and (node.module or "").split(".")[0] == "keyring"
                )
                or (
                    isinstance(node, ast.Call)
                    and ast.unparse(node.func) in dynamic
                    and any(
                        isinstance(a, ast.Constant) and str(a.value).split(".")[0] == "keyring"
                        for a in node.args
                    )
                )
            )
            if is_keyring:
                parent = parents[node]
                while not isinstance(parent, (ast.FunctionDef, ast.Module)):
                    parent = parents[parent]
                assert isinstance(parent, ast.FunctionDef) and parent.name == "_keyring", path
                imports.append(path.relative_to(ROOT).as_posix())
    assert imports == ["src/beads_orch/platform/secrets.py"]


def test_req199_d_value_of_another_entry_never_in_text(fake_keyring, monkeypatch):
    _, entries, _ = fake_keyring
    entries[SERVICE, "other-name"] = "s3cr3t"
    entries["other-service", "ntfy-url"] = "s3cr3t"
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "")
    monkeypatch.setenv("ORCH_SECRET_OTHER_NAME", "s3cr3t")
    with pytest.raises(secrets.SecretError) as caught:
        secrets.resolve(REF, secrets.URL_KEY)
    error = caught.value
    assert "s3cr3t" not in str(error) + repr(error) + str(error.places) + str(error.name)


def test_req200_d_keyring_untouched_at_import_load_and_drop(tmp_path, monkeypatch):
    import importlib
    import importlib.abc

    seen = []

    class Recorder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] == "keyring":
                seen.append(name)
            return None

    for name in [m for m in sys.modules if m == "keyring" or m.startswith("keyring.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(sys, "meta_path", [Recorder(), *sys.meta_path])
    for name in [m for m in sys.modules if m == "beads_orch" or m.startswith("beads_orch.")]:
        monkeypatch.delitem(sys.modules, name)
    importlib.import_module("beads_orch")
    config = importlib.import_module("beads_orch.platform.config")
    fresh = importlib.import_module("beads_orch.platform.secrets")

    path = tmp_path / "orch.toml"
    path.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n[roles]\n'
        '[notify]\nntfy_url = { secret = "ntfy-url" }\n'
        'ntfy_token = { secret = "ntfy-token", env = "NTFY_TOKEN" }\n',
        encoding="utf-8",
    )
    config.Config().load(path)
    fresh.child_env_drop({"ORCH_SECRET_X": "1", "NTFY_TOKEN": "2"})
    assert seen == []
    assert "keyring" not in sys.modules


ENV_ERROR = "[notify] ntfy_token: env must match [A-Z_][A-Z0-9_]{0,127} and must not name a variable orch or its child processes use"


@pytest.mark.parametrize(
    "data,message",
    [
        (
            {"notify": {"ntfy_url": 1}},
            '[notify] ntfy_url must be a string or { secret = "<name>" }, got int',
        ),
        (
            {"notify": {"ntfy_url": {"secret": "ntfy-url", "value": "s3cr3t"}}},
            "[notify] ntfy_url: a secret reference takes only 'secret' and 'env', got 'value'",
        ),
        (
            {"notify": {"ntfy_url": {"z": 1, "a": 1}}},
            "[notify] ntfy_url: a secret reference takes only 'secret' and 'env', got 'a', 'z'",
        ),
        (
            {"notify": {"ntfy_url": {"x" * 120: 1}}},
            "[notify] ntfy_url: a secret reference takes only 'secret' and 'env', got '"
            + "x" * 100
            + "'",
        ),
        (
            {"notify": {"ntfy_url": {}}},
            '[notify] ntfy_url: a secret reference needs secret = "<name>"',
        ),
        (
            {"notify": {"ntfy_url": {"secret": 1}}},
            '[notify] ntfy_url: a secret reference needs secret = "<name>"',
        ),
        (
            {"notify": {"ntfy_url": {"secret": "https://ntfy.sh/s3cr3t"}}},
            "[notify] ntfy_url: secret name must match [a-z0-9][a-z0-9-]{0,62}",
        ),
        *[
            ({"notify": {"ntfy_token": {"secret": "ntfy-token", "env": env}}}, ENV_ERROR)
            for env in [
                "s3cr3t-var",
                "PATH",
                "ORCH_AGENT_CONFIG",
                "BEADS_DIR",
                "PYTHONPATH",
                "GIT_DIR",
                "LC_ALL",
                None,
            ]
        ],
        (
            {"notify": {"other": {}}},
            "[notify] other: only ntfy_url, ntfy_token accept a secret reference",
        ),
        pytest.param(
            {"notify": {"ntfy_topic": {"secret": "topic"}}},
            "[notify] ntfy_topic: only ntfy_url, ntfy_token accept a secret reference",
            id="Table under another notify key",
        ),
        pytest.param(
            {"notify": {"events": {"info": {"enabled": False}}}},
            None,
            id="Event settings are not a reference",
        ),
        (
            {"notify": {"x" * 80: {}}},
            "[notify] " + "x" * 64 + ": only ntfy_url, ntfy_token accept a secret reference",
        ),
        ({"notify": "s3cr3t"}, "[notify] must be a table"),
        ({"secrets": "s3cr3t"}, "[secrets] must be a table"),
        ({"secrets": {"other": "s3cr3t"}}, "[secrets] other: unknown key (only keyring_service)"),
        (
            {"secrets": {"x" * 80: 1}},
            "[secrets] " + "x" * 64 + ": unknown key (only keyring_service)",
        ),
        *[
            (
                {"secrets": {"keyring_service": service}},
                "[secrets] keyring_service must match [a-z0-9][a-z0-9-]{0,62}",
            )
            for service in ["https://ntfy.sh/s3cr3t", 1]
        ],
    ],
)
def test_req197_load_texts(data, message, tmp_path, fake_keyring, monkeypatch):
    if message is None:
        from beads_orch.platform.config import Config

        def unexpected_read(*args, **kwargs):
            pytest.fail("event settings must not read a secret")

        monkeypatch.setattr(secrets, "resolve", unexpected_read)
        secrets.check_tables(data)
        assert secrets.references(data) == []
        path = tmp_path / "orch.toml"
        path.write_text(
            '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n[roles]\n'
            "[notify.events.info]\nenabled = false\n",
            encoding="utf-8",
        )
        assert Config().load(path).notify == data["notify"]
        assert fake_keyring[2] == []
        return
    with pytest.raises(secrets.SecretError) as caught:
        secrets.check_tables(data)
    assert str(caught.value) == message
    assert "s3cr3t" not in str(caught.value)
    assert caught.value.name is None and caught.value.places is None
    for key in secrets.SECRET_KEYS:
        table = data.get(key[0])
        if isinstance(table, dict) and key[1] in table:
            with pytest.raises(secrets.SecretError) as direct:
                secrets.parse_ref(table[key[1]], key)
            assert str(direct.value) == message


@pytest.mark.parametrize("env", ["ORCH_SECRET_X", "NTFY_TOKEN", None])
def test_parse_ref_valid(env, fake_keyring):
    value = {"secret": "ntfy-token"}
    if env is not None:
        value["env"] = env
    assert secrets.parse_ref(value, secrets.TOKEN_KEY) == secrets.Ref("ntfy-token", env)
    data = {"notify": {"ntfy_token": value, "other": 1}, "secrets": {"keyring_service": "ws-a"}}
    secrets.check_tables(data)
    assert secrets.references(data) == [(secrets.TOKEN_KEY, secrets.Ref("ntfy-token", env))]
    assert secrets.keyring_service(data) == "ws-a"
    assert secrets.keyring_service({}) == SERVICE
    assert fake_keyring[2] == []


@pytest.mark.parametrize("provider_kind", ["default", "bound", "raising", "malformed", "rebound"])
def test_req205_child_env_drop(provider_kind):
    def broken():
        raise RuntimeError("broken")

    bound = {"notify": {"ntfy_token": {"secret": "ntfy-token", "env": "NTFY_TOKEN"}}}
    expected = {"ORCH_SECRET_X", "orch_secret_lower"}
    if provider_kind == "bound":
        secrets.bind(lambda: bound)
        expected |= {"NTFY_TOKEN", "ntfy_token"}
    elif provider_kind == "raising":
        secrets.bind(broken)
    elif provider_kind == "malformed":
        secrets.bind(lambda: {**bound, "secrets": []})
    elif provider_kind == "rebound":
        secrets.bind(lambda: bound)
        secrets.bind(
            lambda: {"notify": {"ntfy_token": {"secret": "ntfy-token", "env": "OTHER_TOKEN"}}}
        )
        expected.add("OTHER_TOKEN")
    env = dict.fromkeys(
        [
            "ORCH_SECRET_X",
            "orch_secret_lower",
            "NTFY_TOKEN",
            "ntfy_token",
            "OTHER_TOKEN",
            "HOME",
            "ORCH_AGENT_CONFIG",
        ],
        "value",
    )
    assert secrets.child_env_drop(env) == expected


def test_unresolved(fake_keyring, monkeypatch):
    data = {"notify": {"ntfy_token": {"secret": "ntfy-token"}, "ntfy_url": REF}}
    assert secrets.references(data) == [
        (secrets.URL_KEY, secrets.Ref("ntfy-url")),
        (secrets.TOKEN_KEY, secrets.Ref("ntfy-token")),
    ]
    lines = secrets.unresolved(data, SERVICE)
    assert lines == [
        "secret 'ntfy-url' for [notify] ntfy_url does not resolve: env ORCH_SECRET_NTFY_URL unset; keyring beads-orch/ntfy-url empty",
        "secret 'ntfy-token' for [notify] ntfy_token does not resolve: env ORCH_SECRET_NTFY_TOKEN unset; keyring beads-orch/ntfy-token empty",
    ]
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "env-value")
    assert secrets.unresolved(data, SERVICE) == lines[1:]
    assert secrets.unresolved({}, SERVICE) == []


def test_store_remove(fake_keyring):
    _, entries, calls = fake_keyring
    assert secrets.has_keyring()
    assert not secrets.remove("ntfy-url", SERVICE)
    secrets.store("ntfy-url", "stored", SERVICE)
    assert entries[SERVICE, "ntfy-url"] == "stored"
    assert secrets.remove("ntfy-url", SERVICE)
    assert (SERVICE, "ntfy-url") not in entries
    assert calls == [
        ("get", SERVICE, "ntfy-url"),
        ("set", SERVICE, "ntfy-url", "stored"),
        ("get", SERVICE, "ntfy-url"),
        ("delete", SERVICE, "ntfy-url"),
    ]


@pytest.mark.parametrize("operation", ["store", "remove"])
def test_store_remove_missing_extra(operation, no_keyring):
    with pytest.raises(secrets.SecretError) as caught:
        if operation == "store":
            secrets.store("ntfy-url", "value", SERVICE)
        else:
            secrets.remove("ntfy-url", SERVICE)
    assert str(caught.value) == secrets.EXTRA_HINT


def test_review_request_token_is_a_reference(monkeypatch):
    data = {
        "repos": {
            "app": {"review_requests": {"token": {"secret": "gh", "env": "GH_TOKEN"}}},
            "lib": {},
        }
    }
    secrets.check_tables(data)
    assert secrets.references(data) == [
        (("repos.app.review_requests", "token"), secrets.Ref("gh", "GH_TOKEN"))
    ]
    monkeypatch.setattr(secrets, "_provider", lambda: data)
    assert secrets.child_env_drop({"GH_TOKEN": "x", "OTHER": "y"}) == {"GH_TOKEN"}
    with pytest.raises(secrets.SecretError, match=r"\[repos.app.review_requests\] token"):
        secrets.check_tables({"repos": {"app": {"review_requests": {"token": "ghp_abc"}}}})


def test_unresolved_reports_dotted_repo_names(monkeypatch):
    from beads_orch.platform import secrets as sec

    def refuse(ref, key, service):
        raise sec.SecretError("nope", places="env")

    monkeypatch.setattr(sec, "_lookup", refuse)
    data = {"repos": {"my.app": {"review_requests": {"token": {"secret": "gh"}}}}}
    assert any("my.app" in line for line in sec.unresolved(data, "svc"))
