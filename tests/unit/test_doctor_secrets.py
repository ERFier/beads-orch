"""Doctor's host check for secret references."""

from __future__ import annotations

import sys
import types

import pytest

from beads_orch import doctor
from beads_orch import config
from beads_orch.config import Config


def load(tmp_path, notify=""):
    path = tmp_path / "orch.toml"
    path.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n[roles]\n' + notify,
        encoding="utf-8",
    )
    return Config().load(path)


@pytest.mark.parametrize(
    "notify, lookup, expected_status, expected_message, expected_hint",
    [
        (
            '[notify]\nntfy_url = "https://ntfy.example/s3cr3t"\n',
            None,
            "warn",
            "[notify] ntfy_url holds a literal value; use { secret = \"ntfy-url\" }",
            "orch secret set ntfy-url",
        ),
        (
            '[notify]\nntfy_url = { secret = "ntfy-url" }\n',
            None,
            "fail",
            "[notify] ntfy_url: secret 'ntfy-url' not found",
            "orch secret set ntfy-url or export ORCH_SECRET_NTFY_URL=…",
        ),
        (
            '[secrets]\nkeyring_service = "workspace"\n[notify]\nntfy_url = { secret = "ntfy-url" }\n',
            "resolved",
            "ok",
            "[notify] ntfy_url: secret 'ntfy-url' from keyring workspace/ntfy-url",
            "",
        ),
        ("", None, "ok", "no secret references", ""),
    ],
)
def test_req203_secret_values_are_reported_without_disclosure(
    tmp_path, monkeypatch, notify, lookup, expected_status, expected_message, expected_hint
):
    calls = []
    module = types.ModuleType("keyring")

    def get_password(service, name):
        calls.append((service, name))
        return "resolved-value" if lookup == "resolved" else None

    module.get_password = get_password
    monkeypatch.setitem(sys.modules, "keyring", module)
    monkeypatch.delenv("ORCH_SECRET_NTFY_URL", raising=False)
    cfg = load(tmp_path, notify)
    monkeypatch.setattr(config, "C", cfg)
    result = doctor._check_secrets(doctor.make_context(cfg))[0]
    assert result.status == expected_status
    if expected_status == "fail":
        assert result.message.startswith(expected_message)
    else:
        assert result.message == expected_message
    assert result.hint == expected_hint
    assert "s3cr3t" not in result.message + result.hint
    assert "resolved-value" not in result.message + result.hint
    expected_calls = (
        [("workspace", "ntfy-url")]
        if lookup == "resolved"
        else [("beads-orch", "ntfy-url")] if "secret =" in notify else []
    )
    assert calls == expected_calls


def test_req203_secret_check_is_skipped_in_agent_workspace(tmp_path, monkeypatch):
    path = tmp_path / "orch.toml"
    path.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n[roles]\n'
        '[notify]\nntfy_url = "https://ntfy.example/s3cr3t"\n',
        encoding="utf-8",
    )
    cfg = Config().load(path)
    monkeypatch.setattr(config, "C", cfg)
    calls = []
    module = types.ModuleType("keyring")
    module.get_password = lambda *args: calls.append(args)
    monkeypatch.setitem(sys.modules, "keyring", module)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(path))
    result = doctor._check_secrets(doctor.make_context(cfg))
    assert result[0].message == "skipped in an agent run"
    assert calls == []


def test_secrets_check_is_registered_as_host_check():
    check = next(check for check in doctor.checks() if check.name == "secrets")
    assert check.scope == "host"
