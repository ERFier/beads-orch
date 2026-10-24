"""REQ-201, REQ-202: orch secret set/check/list/rm (ADR-0035 Decision 4)."""

from __future__ import annotations

import io
import sys
import types

import pytest

from beads_orch import cli

BASE = """
[workspace]
system_repo = "sys"
[repos.sys]
path = "sys"
[roles]
{extra}
"""
URL = '[notify]\nntfy_url = { secret = "ntfy-url" }\n'
BOTH = URL + 'ntfy_token = { secret = "ntfy-token" }\n'
LONG = "beads-orch/ntfy-url"


class KeyringLocked(Exception):
    pass


@pytest.fixture
def store(monkeypatch):
    data: dict[tuple[str, str], str] = {}
    module = types.ModuleType("keyring")
    module.get_password = lambda service, name: data.get((service, name))
    module.set_password = lambda service, name, value: data.__setitem__((service, name), value)
    module.delete_password = lambda service, name: data.pop((service, name))
    monkeypatch.setitem(sys.modules, "keyring", module)
    for var in ("ORCH_SECRET_NTFY_URL", "ORCH_SECRET_NTFY_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.delenv("ORCH_AGENT_CONFIG", raising=False)
    return data, module


def run(tmp_path, capsys, extra, *argv):
    cfg = tmp_path / "orch.toml"
    cfg.write_text(BASE.format(extra=extra), encoding="utf-8")
    code = 0
    try:
        cli.main(["--config", str(cfg), "secret", *argv])
    except SystemExit as e:
        code = e.code
    out, err = capsys.readouterr()
    return code, out, err


@pytest.mark.parametrize(
    ("stdin", "stored"),
    [("https://ntfy.example/t\n", "https://ntfy.example/t"), ("tok\r\n", "tok")],
)
def test_req201_set_reads_stdin_without_echoing_value(
    tmp_path, capsys, monkeypatch, store, stdin, stored
):
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    code, out, err = run(tmp_path, capsys, URL, "set", "ntfy-url")
    assert (code, out, err) == (0, f"stored {LONG}\n", "")
    assert store[0][("beads-orch", "ntfy-url")] == stored


def test_req201_rm_missing_entry_exits_1(tmp_path, capsys, store):
    code, out, err = run(tmp_path, capsys, URL, "rm", "ntfy-url")
    assert (code, out) == (1, f"no entry {LONG}\n")


def test_req201_rm_stored_entry_notes_env_without_value(tmp_path, capsys, monkeypatch, store):
    store[0][("beads-orch", "ntfy-url")] = "s3cr3t"
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "envval")
    code, out, err = run(tmp_path, capsys, URL, "rm", "ntfy-url")
    assert code == 0
    assert out.splitlines() == [
        f"removed {LONG}",
        "note: ORCH_SECRET_NTFY_URL is set in the environment; orch secret rm cannot remove it",
    ]
    assert "envval" not in out + err
    assert store[0] == {}


@pytest.mark.parametrize("case", ["empty", "bad-name", "no-extra"])
def test_req201_set_refusals_store_nothing(tmp_path, capsys, monkeypatch, store, case):
    monkeypatch.setattr(sys, "stdin", io.StringIO("" if case == "empty" else "v\n"))
    name = "Ntfy URL" if case == "bad-name" else "ntfy-url"
    if case == "no-extra":
        monkeypatch.setitem(sys.modules, "keyring", None)
    code, out, err = run(tmp_path, capsys, URL, "set", name)
    assert code == 2
    assert out == ""
    assert store[0] == {}
    assert "Ntfy URL" not in err
    assert err.startswith("orch secret set: ")


def test_req201_backend_error_names_type_only(tmp_path, capsys, monkeypatch, store):
    def locked(*args):
        raise KeyringLocked("s3cr3t")

    store[1].set_password = locked
    monkeypatch.setattr(sys, "stdin", io.StringIO("v\n"))
    code, out, err = run(tmp_path, capsys, URL, "set", "ntfy-url")
    assert code == 1
    assert "KeyringLocked" in err
    assert "s3cr3t" not in out + err


def test_req202_check_reports_source_only(tmp_path, capsys, store):
    store[0][("beads-orch", "ntfy-url")] = "s3cr3t"
    code, out, err = run(tmp_path, capsys, URL, "check")
    assert (code, out) == (0, f"ntfy-url: keyring {LONG}\n")
    assert "s3cr3t" not in out + err


def test_req202_check_missing_secret_exits_1(tmp_path, capsys, store):
    code, out, err = run(
        tmp_path, capsys, URL + 'ntfy_token = { secret = "ntfy-token" }\n', "check"
    )
    assert code == 1
    assert out.startswith("ntfy-url: missing (") or out.startswith("ntfy-token: missing (")
    assert "ntfy-token: missing (env ORCH_SECRET_NTFY_TOKEN unset" in out


def test_req202_list_one_line_per_reference(tmp_path, capsys, store):
    store[0][("beads-orch", "ntfy-url")] = "s3cr3t"
    code, out, err = run(tmp_path, capsys, BOTH, "list")
    lines = out.splitlines()
    assert code == 0
    assert lines[0] == f"ntfy-url  [notify] ntfy_url  keyring {LONG}"
    assert lines[1].startswith("ntfy-token  [notify] ntfy_token  missing (")
    assert "s3cr3t" not in out


@pytest.mark.parametrize("action", ["check", "list"])
def test_req202_no_references(tmp_path, capsys, store, action):
    code, out, err = run(tmp_path, capsys, "", action)
    assert (code, out) == (0, "no secret references\n")


def test_secret_in_completion(capsys):
    cli.main(["completion", "bash"])
    assert "secret" in capsys.readouterr().out
