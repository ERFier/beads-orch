"""REQ-201, REQ-202: orch secret set/check/list/rm (ADR-0035 Decision 4)."""

from __future__ import annotations

import getpass
import io
import os
import shutil
import sys
import types

import pytest

from beads_orch.app.cli import main, parser
from beads_orch.platform import secrets as platform_secrets
from tests.conftest import install_fakes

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
        main.main(["--config", str(cfg), "secret", *argv])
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


def test_secret_in_completion(monkeypatch, safe_argcomplete_debug_stream):
    argcomplete = pytest.importorskip("argcomplete")
    for k, v in {
        "_ARGCOMPLETE": "1",
        "_ARGCOMPLETE_IFS": "\n",
        "COMP_LINE": "orch se",
        "COMP_POINT": "7",
    }.items():
        monkeypatch.setenv(k, v)
    out = io.StringIO()
    finder = argcomplete.CompletionFinder()

    def stop(code):
        raise SystemExit(code)

    with pytest.raises(SystemExit):
        finder(parser.build_parser(), exit_method=stop, output_stream=out)
    assert "secret" in out.getvalue().split()


class Stdin(io.StringIO):
    def __init__(self, text="", tty=False):
        super().__init__(text)
        self.tty = tty
        self.reads = 0

    def isatty(self):
        return self.tty

    def readline(self, *args):
        self.reads += 1
        return super().readline(*args)


def recording(store):
    """Wrap the fake keyring so every call is listed; returns the list."""
    calls = []
    module = store[1]
    for fn in ("get_password", "set_password", "delete_password"):
        inner = getattr(module, fn)
        setattr(module, fn, lambda *a, _n=fn, _i=inner: (calls.append(_n), _i(*a))[1])
    return calls


def test_req201_a_tty_uses_getpass_not_readline(tmp_path, capsys, monkeypatch, store):
    stdin = Stdin("never\n", tty=True)
    monkeypatch.setattr(sys, "stdin", stdin)
    prompts = []
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": prompts.append(prompt) or "hidden")
    code, out, err = run(tmp_path, capsys, URL, "set", "ntfy-url")
    assert (code, out, err) == (0, f"stored {LONG}\n", "")
    assert len(prompts) == 1
    assert stdin.reads == 0
    assert store[0][("beads-orch", "ntfy-url")] == "hidden"


def test_req201_a_value_argument_is_a_parser_error(tmp_path, capsys, monkeypatch, store):
    stdin = Stdin("v\n")
    monkeypatch.setattr(sys, "stdin", stdin)
    code, out, err = run(tmp_path, capsys, URL, "set", "ntfy-url", "https://x")
    assert code == 2
    assert out == ""
    assert "unrecognized arguments" in err
    assert store[0] == {}
    assert stdin.reads == 0


def test_req201_a_only_one_line_is_read_and_nothing_else_stripped(
    tmp_path, capsys, monkeypatch, store
):
    monkeypatch.setattr(sys, "stdin", Stdin(" a b \r\r\nsecond\n"))
    code, out, err = run(tmp_path, capsys, URL, "set", "ntfy-url")
    assert code == 0
    assert store[0][("beads-orch", "ntfy-url")] == " a b \r"


def test_req201_b_pasted_value_as_name_is_not_echoed(tmp_path, capsys, monkeypatch, store):
    monkeypatch.setattr(sys, "stdin", Stdin("v\n"))
    for action in ("set", "rm"):
        code, out, err = run(tmp_path, capsys, URL, action, "https://ntfy.sh/s3cr3t")
        assert code == 2
        assert "s3cr3t" not in out + err
        assert "[a-z0-9][a-z0-9-]{0,62}" in err
    assert store[0] == {}


def test_req201_b_missing_extra_leaves_stdin_unread(tmp_path, capsys, monkeypatch, store):
    stdin = Stdin("v\n")
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setitem(sys.modules, "keyring", None)
    code, out, err = run(tmp_path, capsys, URL, "set", "ntfy-url")
    assert code == 2
    assert err == f"orch secret set: {platform_secrets.EXTRA_HINT}\n"
    assert stdin.reads == 0
    assert stdin.tell() == 0


@pytest.mark.parametrize("action", ["set", "rm"])
def test_req201_d_set_and_rm_touch_only_the_keyring(tmp_path, capsys, monkeypatch, store, action):
    data = tmp_path / ".orchestra"
    data.mkdir()
    for name in ("state.json", "journal.jsonl", "orch.log"):
        (data / name).write_text("before " + name, encoding="utf-8")
    bd_log = tmp_path / "bd.log"
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    install_fakes(bin_dir, fallback=True)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("BEADS_DIR", str(tmp_path / "beads" / ".beads"))
    monkeypatch.setenv("FAKE_BD_LOG", str(bd_log))
    assert shutil.which("bd") == str(bin_dir / "bd")
    store[0][("beads-orch", "ntfy-url")] = "old"
    monkeypatch.setattr(sys, "stdin", Stdin("new-value\n"))

    def tree():
        return {
            str(p.relative_to(tmp_path)): p.read_bytes()
            for p in tmp_path.rglob("*")
            if p.is_file() and p.name != "orch.toml" and bin_dir not in p.parents
        }

    before = tree()
    code, out, err = run(tmp_path, capsys, URL, action, "ntfy-url")
    assert code == 0
    assert "new-value" not in out + err
    assert tree() == before
    assert not bd_log.exists()
    assert set(store[0].values()) <= {"new-value"}


def test_req202_a_check_name_looks_up_only_that_name(tmp_path, capsys, monkeypatch, store):
    calls = recording(store)
    store[0][("beads-orch", "ntfy-url")] = "s3cr3t"
    seen = []
    real = store[1].get_password
    store[1].get_password = lambda service, name: (
        seen.append((service, name)),
        real(service, name),
    )[1]
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "envval")
    monkeypatch.setenv("ORCH_SECRET_OTHER_NAME", "envother")
    code, out, err = run(tmp_path, capsys, URL, "check", "other-name")
    assert (code, out) == (0, "other-name: env ORCH_SECRET_OTHER_NAME\n")
    assert seen == []
    monkeypatch.delenv("ORCH_SECRET_OTHER_NAME")
    code, out, err = run(tmp_path, capsys, URL, "check", "other-name")
    assert code == 1
    assert out.startswith("other-name: missing (") and "ORCH_SECRET_OTHER_NAME" in out
    assert "ntfy" not in out
    assert seen == [("beads-orch", "other-name")]
    assert set(calls) == {"get_password"}


def test_req202_b_list_does_not_print_literal_values(tmp_path, capsys, store):
    store[0][("beads-orch", "ntfy-token")] = "k3y"
    extra = '[notify]\nntfy_url = "https://x/s3cr3t"\nntfy_token = { secret = "ntfy-token" }\n'
    code, out, err = run(tmp_path, capsys, extra, "list")
    assert code == 0
    assert out.splitlines() == ["ntfy-token  [notify] ntfy_token  keyring beads-orch/ntfy-token"]
    assert "s3cr3t" not in out + err
    code, out, err = run(tmp_path, capsys, extra, "check")
    assert "s3cr3t" not in out + err


@pytest.mark.parametrize("action", ["check", "list"])
def test_req202_c_check_and_list_only_read_the_keyring(
    tmp_path, capsys, monkeypatch, store, action
):
    calls = recording(store)
    store[0][("beads-orch", "ntfy-url")] = "s3cr3t"
    env_before = dict(sys.modules["os"].environ)
    code, out, err = run(tmp_path, capsys, BOTH, action)
    assert calls and set(calls) == {"get_password"}
    assert store[0] == {("beads-orch", "ntfy-url"): "s3cr3t"}
    assert dict(sys.modules["os"].environ) == env_before
    assert "s3cr3t" not in out + err
