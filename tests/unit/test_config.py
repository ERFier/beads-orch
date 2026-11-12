"""Config.load validation of gate_shell and gate_setup."""

from __future__ import annotations

import os
import shlex
import sys
import tomllib
import types

import pytest

from beads_orch.app.pipeline.run import render
from beads_orch.platform import config as config_mod
from beads_orch.platform.config import (
    DEFAULT_GATE_SHELL,
    PIPELINE_DEFAULTS,
    C,
    Config,
    ConfigError,
    _check_role_tools,
    integration_branches,
    is_system_level,
    role_tools,
    tool_provider,
    tool_strategy,
)

BASE = """
{general}
[workspace]
system_repo = "sys"
[repos.sys]
path = "sys"
{repo}
[roles]
"""


def write(tmp_path, general="", repo=""):
    p = tmp_path / "orch.toml"
    p.write_text(BASE.format(general=general, repo=repo), encoding="utf-8")
    return p


def test_default_gate_shell_is_a_copy(tmp_path):
    cfg = Config().load(write(tmp_path))
    assert cfg.gate_shell == ["bash", "-lc"]
    cfg.gate_shell.append("x")
    assert DEFAULT_GATE_SHELL == ["bash", "-lc"]


def test_gate_shell_kept_as_given(tmp_path):
    p = write(tmp_path, '[general]\ngate_shell = ["/abs/bash", "-lc"]')
    assert Config().load(p).gate_shell == ["/abs/bash", "-lc"]


@pytest.mark.parametrize("value", ['"bash -lc"', "[]", '["bash", ""]', "[1]"])
def test_bad_gate_shell_rejected(tmp_path, value):
    p = write(tmp_path, f"[general]\ngate_shell = {value}")
    with pytest.raises(ConfigError, match="gate_shell"):
        Config().load(p)


def test_gate_setup_must_be_string(tmp_path):
    p = write(tmp_path, repo="gate_setup = 1")
    with pytest.raises(ConfigError, match=r"\[repos\.sys\] gate_setup"):
        Config().load(p)


@pytest.mark.parametrize("repo", ['gate_setup = ""', ""])
def test_gate_setup_empty_or_missing_accepted(tmp_path, repo):
    Config().load(write(tmp_path, repo=repo))


def test_reload_keeps_previous_config(tmp_path, capsys):
    p = write(tmp_path, '[general]\ngate_shell = ["/abs/bash", "-lc"]')
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, '[general]\ngate_shell = "bash -lc"')
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.gate_shell == ["/abs/bash", "-lc"]
    assert "config reload failed" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["0", "-1", '"3"', "3.5", "true"])
def test_bad_max_sendbacks_rejected(tmp_path, value):
    p = write(tmp_path, f"[general]\nmax_sendbacks = {value}")
    with pytest.raises(ConfigError, match="max_sendbacks"):
        Config().load(p)


@pytest.mark.parametrize("value", [1, 5])
def test_max_sendbacks_accepted(tmp_path, value):
    cfg = Config().load(write(tmp_path, f"[general]\nmax_sendbacks = {value}"))
    assert cfg.general["max_sendbacks"] == value


@pytest.mark.parametrize("value", ["0", "-1", '"3"', "true"])
def test_req681_max_conflict_sendbacks_default_and_invalid(tmp_path, value):
    assert Config().load(write(tmp_path)).general.get("max_conflict_sendbacks", 3) == 3
    p = write(tmp_path, f"[general]\nmax_conflict_sendbacks = {value}")
    with pytest.raises(ConfigError, match="max_conflict_sendbacks"):
        Config().load(p)


def test_max_sendbacks_defaults_to_three(tmp_path):
    cfg = Config().load(write(tmp_path))
    assert cfg.general.get("max_sendbacks", 3) == 3


def test_reload_keeps_max_sendbacks(tmp_path, capsys):
    p = write(tmp_path, "[general]\nmax_sendbacks = 2")
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, "[general]\nmax_sendbacks = 0")
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.general["max_sendbacks"] == 2
    assert "config reload failed" in capsys.readouterr().out


BAD_GATE_VALUES = [
    ("attempt_test_command", '["pytest"]'),
    ("attempt_check_command", '["ruff"]'),
    ("fix_command", '["ruff"]'),
    ("gate_rerun", "1"),
    ("reuse_gate_results", '"yes"'),
    ("integration_branches", '"yes"'),
    ("integration_branches", "1"),
]


def test_req686_non_string_fix_command_is_rejected(tmp_path):
    p = write(tmp_path, repo='fix_command = ["ruff", "format", "."]')
    with pytest.raises(ConfigError, match=r"\[repos\.sys\] fix_command"):
        Config().load(p)


@pytest.mark.parametrize(("key", "value"), BAD_GATE_VALUES)
def test_new_gate_keys_rejected_at_load(tmp_path, key, value):
    p = write(tmp_path, repo=f"{key} = {value}")
    with pytest.raises(ConfigError, match=rf"\[repos\.sys\] {key}"):
        Config().load(p)


def test_new_gate_keys_accepted(tmp_path):
    for repo in (
        "reuse_gate_results = false",
        "reuse_gate_results = true",
        'gate_rerun = ""',
        'attempt_check_command = "c"',
        'attempt_check_command = ""',
    ):
        Config().load(write(tmp_path, repo=repo))


@pytest.mark.parametrize("value", ['["ruff", "check", "."]', "1", "{ x = 1 }"])
def test_req238_a_attempt_check_command_must_be_a_string(tmp_path, value):
    p = write(tmp_path, repo=f"attempt_check_command = {value}")
    with pytest.raises(ConfigError, match=r"\[repos\.sys\] attempt_check_command"):
        Config().load(p)


@pytest.mark.parametrize(("key", "value"), BAD_GATE_VALUES)
def test_new_gate_keys_rejected_on_reload(tmp_path, capsys, key, value):
    p = write(tmp_path, repo='attempt_test_command = "a"\ngate_rerun = "r"')
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, repo=f"{key} = {value}")
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert cfg.repos["sys"]["attempt_test_command"] == "a"
    assert cfg.repos["sys"]["gate_rerun"] == "r"


@pytest.mark.parametrize(
    ("repo", "expected"),
    [("integration_branches = true", True), ("integration_branches = false", False), ("", False)],
)
def test_integration_branches_reader(tmp_path, repo, expected):
    C.__init__()
    C.load(write(tmp_path, repo=repo))
    assert integration_branches("sys") is expected


def _load_level(tmp_path, repo):
    C.__init__()
    C.load(write(tmp_path, repo=repo))


def test_is_system_level_true_for_system_level(tmp_path):
    _load_level(tmp_path, 'level = "system"')
    assert is_system_level("sys") is True


def test_is_system_level_false_for_repo_level(tmp_path):
    _load_level(tmp_path, 'level = "repo"')
    assert is_system_level("sys") is False


def test_is_system_level_false_without_level_key(tmp_path):
    _load_level(tmp_path, "")
    assert is_system_level("sys") is False


# ---------------------------------------------------------------- tool keys


def tools_cfg(tmp_path, body):
    p = write(tmp_path)
    p.write_text(p.read_text(encoding="utf-8") + body, encoding="utf-8")
    return p


@pytest.mark.parametrize(
    "body",
    [
        '[notify]\nntfy_url = "https://ntfy.example/topic"\n',
        '[notify]\nntfy_url = { secret = "ntfy-url" }\n',
        '[notify]\nntfy_token = { secret = "ntfy-token", env = "NTFY_TOKEN" }\n',
    ],
)
def test_req196_config_load_keeps_secret_references_without_reading_them(
    tmp_path, monkeypatch, body
):
    calls = []
    keyring = types.ModuleType("keyring")
    keyring.get_password = lambda *args: calls.append(args)
    monkeypatch.setitem(sys.modules, "keyring", keyring)
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "canary-secret-value")
    cfg = Config().load(tools_cfg(tmp_path, "\n" + body))

    assert cfg.notify == tomllib.loads(body)["notify"]
    assert calls == []
    assert "canary-secret-value" not in repr(cfg.__dict__)


@pytest.mark.parametrize(
    ("body", "key"),
    [
        ("[notify]\nntfy_url = 5\n", r"\[notify\] ntfy_url"),
        (
            '[notify]\nntfy_url = { secret = "ntfy-url", value = "x" }\n',
            r"\[notify\] ntfy_url",
        ),
        ('[notify]\nntfy_url = { env = "X" }\n', r"\[notify\] ntfy_url"),
        ('[notify]\nntfy_url = { secret = "Ntfy URL" }\n', r"\[notify\] ntfy_url"),
        (
            '[notify]\nntfy_url = { secret = "x", env = "bad-name" }\n',
            r"\[notify\] ntfy_url",
        ),
        ('[notify]\nntfy_url = { secret = "x", env = "PATH" }\n', r"\[notify\] ntfy_url"),
        (
            '[notify]\nntfy_url = { secret = "x", env = "ORCH_AGENT_CONFIG" }\n',
            r"\[notify\] ntfy_url",
        ),
        ('[notify]\nntfy_title = { secret = "x" }\n', r"\[notify\] ntfy_title"),
        ("notify = 1\n", r"\[notify\]"),
        ("[secrets]\nother = 1\n", r"\[secrets\] other"),
        ('[secrets]\nkeyring_service = "A B"\n', r"\[secrets\] keyring_service"),
    ],
)
def test_req197_config_load_rejects_malformed_secret_tables(tmp_path, body, key):
    if body == "notify = 1\n":
        p = write(tmp_path, general=body)
    else:
        p = tools_cfg(tmp_path, "\n" + body)
    with pytest.raises(ConfigError, match=key):
        Config().load(p)


def test_req197_config_load_does_not_echo_secret_value(tmp_path):
    p = tools_cfg(
        tmp_path,
        '\n[notify]\nntfy_url = { secret = "https://ntfy.sh/s3cr3t" }\n',
    )
    with pytest.raises(ConfigError) as caught:
        Config().load(p)
    assert "s3cr3t" not in str(caught.value)


@pytest.mark.parametrize(
    ("body", "service"),
    [("", "beads-orch"), ('\n[secrets]\nkeyring_service = "ws-a"\n', "ws-a")],
)
def test_config_keyring_service_defaults_or_uses_configured_value(tmp_path, body, service):
    cfg = Config().load(tools_cfg(tmp_path, body))
    assert cfg.keyring_service == service


def test_req196_d_reload_switches_secret_env_reference(tmp_path):
    from beads_orch.platform import secrets

    C.__init__()
    p = tools_cfg(tmp_path, '\n[notify]\nntfy_token = { secret = "token", env = "A_TOKEN" }\n')
    C.load(p)
    env = {"A_TOKEN": "a", "B_TOKEN": "b"}
    assert secrets.child_env_drop(env) == {"A_TOKEN"}

    old = os.stat(p).st_mtime_ns
    p.write_text(p.read_text(encoding="utf-8").replace("A_TOKEN", "B_TOKEN"), encoding="utf-8")
    os.utime(p, ns=(old + 10**9, old + 10**9))
    C.reload_if_changed()

    assert secrets.child_env_drop(env) == {"B_TOKEN"}


def test_req197_failed_secret_reload_keeps_old_reference_and_hides_bad_name(tmp_path, capsys):
    from beads_orch.platform import secrets

    C.__init__()
    p = tools_cfg(tmp_path, '\n[notify]\nntfy_token = { secret = "token", env = "A_TOKEN" }\n')
    C.load(p)
    old = os.stat(p).st_mtime_ns
    p.write_text(p.read_text(encoding="utf-8").replace('"A_TOKEN"', '"s3cr3t"'), encoding="utf-8")
    os.utime(p, ns=(old + 10**9, old + 10**9))

    C.reload_if_changed()

    output = capsys.readouterr().out
    assert "config reload failed:" in output
    assert "s3cr3t" not in output
    assert secrets.child_env_drop({"A_TOKEN": "a", "s3cr3t": "bad"}) == {"A_TOKEN"}


def _reload_with(p, old, new):
    mtime = os.stat(p).st_mtime_ns
    p.write_text(p.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    os.utime(p, ns=(mtime + 10**9, mtime + 10**9))
    C.reload_if_changed()


def test_req196_c_reload_to_malformed_file_keeps_tables_and_drop(tmp_path, capsys):
    from beads_orch.platform import secrets

    C.__init__()
    p = tools_cfg(tmp_path, '\n[notify]\nntfy_token = { secret = "token", env = "A_TOKEN" }\n')
    C.load(p)
    tables = (C.raw, C.notify, C.secrets, C.keyring_service)
    _reload_with(p, "[notify]", "[notify\n")

    assert "config reload failed:" in capsys.readouterr().out
    assert (C.raw, C.notify, C.secrets, C.keyring_service) == tables
    assert secrets.child_env_drop({"A_TOKEN": "a", "B_TOKEN": "b"}) == {"A_TOKEN"}


def test_req197_d_reload_to_value_in_secret_hides_it_and_keeps_config(tmp_path, capsys):
    C.__init__()
    p = tools_cfg(tmp_path, '\n[notify]\nntfy_url = { secret = "ntfy-url" }\n')
    C.load(p)
    tables = (C.raw, C.notify, C.secrets, C.keyring_service)
    _reload_with(p, '"ntfy-url"', '"https://x/s3cr3t"')

    output = capsys.readouterr().out
    assert "config reload failed:" in output
    assert "s3cr3t" not in output
    assert (C.raw, C.notify, C.secrets, C.keyring_service) == tables


@pytest.mark.parametrize(
    "cmd, expected",
    [
        (["claude", "-p", "{prompt}", "--model", "opus"], "claude-code"),
        (["/usr/local/bin/claude", "-p"], "claude-code"),
        (["C:\\tools\\claude.exe", "-p"], "claude-code"),
        (["claude.EXE"], "claude-code"),
        (["codex", "exec", "{prompt}"], "codex"),
        (["/usr/bin/codex", "exec"], "codex"),
        (["C:\\x\\codex.EXE", "exec"], "codex"),
        (["C:\\x\\CODEX.EXE", "exec"], "codex"),
        (["codex-wrapper"], "generic"),
        (["codexx"], "generic"),
        (["opencode", "run", "{prompt}"], "generic"),
        (["agent", "-p", "{prompt}"], "generic"),
    ],
)
def test_tool_strategy_default(tmp_path, cmd, expected):
    cfg = Config().load(tools_cfg(tmp_path, f"\n[tools.t]\ncmd = {cmd!r}\n".replace("'", '"')))
    assert cfg.tools["t"]["cmd"] == cmd
    assert tool_strategy("t", cfg) == expected


def test_tool_strategy_explicit_and_global(tmp_path):
    p = tools_cfg(tmp_path, '\n[tools.t]\ncmd = ["claude"]\nagent = "generic"\n')
    cfg = Config().load(p)
    assert tool_strategy("t", cfg) == "generic"
    assert tool_provider("t", cfg) is None


def test_tool_strategy_explicit_generic_on_codex(tmp_path):
    cfg = Config().load(tools_cfg(tmp_path, '\n[tools.t]\ncmd = ["codex"]\nagent = "generic"\n'))
    assert tool_strategy("t", cfg) == "generic"


def test_tool_provider_value(tmp_path):
    cfg = Config().load(tools_cfg(tmp_path, '\n[tools.t]\ncmd = ["x"]\nprovider = "acme"\n'))
    assert tool_provider("t", cfg) == "acme"


def test_tool_strategy_without_cmd(tmp_path):
    cfg = Config().load(tools_cfg(tmp_path, "\n[tools.t]\n"))
    assert tool_strategy("t", cfg) == "generic"


def test_config_without_tools_loads(tmp_path):
    assert Config().load(write(tmp_path)).tools == {}


@pytest.mark.parametrize(
    ("cmd", "word"),
    [
        ('["codex", "exec", "resume", "--last", "{prompt}"]', "resume"),
        ('["codex", "exec", "resume", "{prompt}"]', "resume"),
        ('["codex", "exec", "--last", "{prompt}"]', "--last"),
        ('["/opt/codex.exe", "exec", "--last", "{prompt}"]', "--last"),
    ],
)
def test_codex_resume_forms_refused(tmp_path, cmd, word):
    p = tools_cfg(tmp_path, f"\n[tools.cx]\ncmd = {cmd}\n")
    with pytest.raises(ConfigError, match=r"\[tools\.cx\] cmd must not contain " + word):
        Config().load(p)


def test_codex_resume_refused_for_explicit_codex_agent(tmp_path):
    p = tools_cfg(tmp_path, '\n[tools.cx]\ncmd = ["wrapper", "--last"]\nagent = "codex"\n')
    with pytest.raises(ConfigError, match=r"\[tools\.cx\].*--last"):
        Config().load(p)


@pytest.mark.parametrize(
    "cmd",
    [
        '["codex", "exec", "resume", "--last", "{prompt}"]',
        '["wrapper", "exec", "--last", "{prompt}"]',
    ],
)
def test_codex_resume_forms_load_with_generic_agent(tmp_path, cmd):
    p = tools_cfg(tmp_path, f'\n[tools.cx]\ncmd = {cmd}\nagent = "generic"\n')
    assert Config().load(p).tools["cx"]["cmd"][-1] == "{prompt}"


@pytest.mark.parametrize(
    "cmd",
    [
        '["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]',
        '["codex", "exec", "resumed", "--last=1", "please resume {prompt}"]',
        '["codex", "exec", 5, "{prompt}"]',
    ],
)
def test_codex_cmd_without_resume_form_loads(tmp_path, cmd):
    cfg = Config().load(tools_cfg(tmp_path, f"\n[tools.cx]\ncmd = {cmd}\n"))
    assert tool_strategy("cx", cfg) == "codex"


def test_continue_still_refused_for_claude_code(tmp_path):
    p = tools_cfg(tmp_path, '\n[tools.cl]\ncmd = ["claude", "--continue"]\n')
    with pytest.raises(ConfigError, match=r"cmd must not contain --continue"):
        Config().load(p)


@pytest.mark.parametrize(
    "flag", ["--session-id", "--resume", "-r", "--continue", "-c", "--session-id=x", "--resume=x"]
)
def test_session_flags_refused_for_claude_code(tmp_path, flag):
    p = tools_cfg(tmp_path, f'\n[tools.cl]\ncmd = ["claude", "-p", "{flag}"]\n')
    with pytest.raises(
        ConfigError, match=r"\[tools\.cl\] cmd must not contain " + flag.split("=")[0]
    ):
        Config().load(p)
    p = tools_cfg(tmp_path, f'\n[tools.cl]\ncmd = ["claude", "{flag}"]\nagent = "generic"\n')
    Config().load(p)


def test_non_string_cmd_elements_ignored(tmp_path):
    Config().load(tools_cfg(tmp_path, '\n[tools.cl]\ncmd = ["claude", 1]\n'))


@pytest.mark.parametrize(
    "key, value", [("agent", "1"), ("agent", '""'), ("provider", "[]"), ("provider", '""')]
)
def test_bad_agent_provider_rejected(tmp_path, key, value):
    p = tools_cfg(tmp_path, f'\n[tools.t]\ncmd = ["x"]\n{key} = {value}\n')
    with pytest.raises(ConfigError, match=rf"\[tools\.t\] {key} must be a non-empty string"):
        Config().load(p)


@pytest.mark.parametrize("value", ["0", "-1", "1.5", '"2"', "true"])
def test_req265_invalid_tool_limit(tmp_path, value):
    p = tools_cfg(tmp_path, f'\n[tools.t]\ncmd = ["x"]\nmax_parallel = {value}\n')
    with pytest.raises(ConfigError, match=r"tools\.t\.max_parallel"):
        Config().load(p)


def test_req265_valid_tool_limit(tmp_path):
    p = tools_cfg(tmp_path, '\n[tools.t]\ncmd = ["x"]\nmax_parallel = 2\n')
    cfg = Config().load(p)
    assert cfg.tools["t"]["max_parallel"] == 2


def test_req265_reload_keeps_old_config_on_bad_tool_limit(tmp_path, capsys):
    p = tools_cfg(tmp_path, '\n[tools.t]\ncmd = ["x"]\nmax_parallel = 2\n')
    cfg = Config().load(p)
    old_tools = cfg.tools.copy()
    p.write_text(
        p.read_text(encoding="utf-8").replace("max_parallel = 2", "max_parallel = 0"),
        encoding="utf-8",
    )
    os.utime(p, ns=(1, cfg._mtime_ns + 10**9))
    cfg.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert cfg.tools == old_tools


def test_reload_runs_post_load_checks(tmp_path, capsys, monkeypatch):
    p = write(tmp_path)
    cfg = Config().load(p)

    def check(c):
        if "t" in c.tools:
            raise ConfigError("nope")

    monkeypatch.setattr(config_mod, "POST_LOAD_CHECKS", [check])
    p.write_text(p.read_text(encoding="utf-8") + '\n[tools.t]\ncmd = ["x"]\n', encoding="utf-8")
    os.utime(p, ns=(1, cfg._mtime_ns + 10**9))
    cfg.reload_if_changed()
    assert "config reload failed: nope" in capsys.readouterr().out
    assert cfg.tools == {}


def test_reload_rejects_invalid_agent(tmp_path, capsys):
    p = write(tmp_path)
    cfg = Config().load(p)
    p.write_text(
        p.read_text(encoding="utf-8") + '\n[tools.t]\ncmd = ["x"]\nagent = ""\n', encoding="utf-8"
    )
    os.utime(p, ns=(1, cfg._mtime_ns + 10**9))
    cfg.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert cfg.tools == {}


def test_reload_rejects_unknown_strategy(tmp_path, capsys):
    from beads_orch.adapters import strategies  # noqa: F401  (registers the post-load check)

    tool = '\n[tools.fake]\ncmd = ["agent"]\n'
    p = write(tmp_path)
    p.write_text(p.read_text(encoding="utf-8") + tool, encoding="utf-8")
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    p.write_text(p.read_text(encoding="utf-8") + 'agent = "cursor"\n', encoding="utf-8")
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert "agent" not in cfg.tools["fake"]


# ---------------------------------------------------------------- role tools


def test_role_tools_forms_and_copy():
    rc = {"tools": ["a", "b"]}
    out = role_tools(rc)
    assert out == ["a", "b"]
    out.append("c")
    assert rc == {"tools": ["a", "b"]}
    assert role_tools({"tool": "a"}) == ["a"]
    assert role_tools({}) == []
    assert role_tools({"tool": ""}) == []


ROLE_TOOLS_BODY = '\n[tools.a]\ncmd = ["a"]\n[tools.b]\ncmd = ["b"]\n'

BAD_ROLE_TOOLS = [
    ('tool = "a"\ntools = ["b"]', "sets both tool and tools; use one"),
    ("tools = []", "tools must be a non-empty list of tool names, got []"),
    ('tools = "codex"', "tools must be a non-empty list of tool names, got 'codex'"),
    ('tools = ["a", 1]', "tools must be a non-empty list of tool names, got ['a', 1]"),
    ('tools = [""]', "tools must be a non-empty list of tool names, got ['']"),
    ('tools = ["nope"]', "tools names an undefined tool 'nope'"),
    ('tools = ["a", "b", "a"]', "tools lists 'a' twice"),
    ("tools = {a = 1}", "tools must be a non-empty list of tool names, got {'a': 1}"),
    ('tools = [["a"]]', "tools must be a non-empty list of tool names, got [['a']]"),
    ('tool = ""\ntools = ["a"]', "sets both tool and tools; use one"),
]


def _roles_cfg(tmp_path, role_body):
    p = write(tmp_path)
    p.write_text(
        p.read_text(encoding="utf-8") + f"[roles.r1]\n{role_body}\n" + ROLE_TOOLS_BODY,
        encoding="utf-8",
    )
    return p


@pytest.mark.parametrize(("body", "message"), BAD_ROLE_TOOLS)
def test_bad_role_tools_rejected_at_load(tmp_path, body, message):
    with pytest.raises(ConfigError) as e:
        Config().load(_roles_cfg(tmp_path, body))
    assert f"orch.toml: [roles.r1] {message}" == str(e.value)


def test_role_tools_valid_and_undefined_single_tool_loads(tmp_path):
    cfg = Config().load(_roles_cfg(tmp_path, 'tools = ["a", "b"]'))
    assert role_tools(cfg.roles["r1"]) == ["a", "b"]
    cfg = Config().load(_roles_cfg(tmp_path, 'tool = "ghost"'))
    assert role_tools(cfg.roles["r1"]) == ["ghost"]


def test_check_role_tools_skips_non_dict_roles():
    _check_role_tools({"x": "nope", "y": {"tool": "a"}}, {})


def test_reload_rejects_bad_role_tools(tmp_path, capsys):
    p = _roles_cfg(tmp_path, 'tools = ["a"]')
    cfg = Config().load(p)
    old_roles = cfg.roles
    _roles_cfg(tmp_path, 'tools = ["nope"]')
    os.utime(p, ns=(1, cfg._mtime_ns + 10**9))
    cfg.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert cfg.roles is old_roles
    assert cfg.roles["r1"]["tools"] == ["a"]


def test_req83_a_role_tools_docstring_cases_and_copy_of_roles():
    """REQ-83 (a): the three forms, and mutating the result leaves `cfg.roles` unchanged."""
    assert role_tools({"tools": ["a", "b"]}) == ["a", "b"]
    assert role_tools({"tool": "a"}) == ["a"]
    assert role_tools({}) == []


def test_req83_a_mutating_role_tools_result_leaves_loaded_roles_unchanged(tmp_path):
    cfg = Config().load(_roles_cfg(tmp_path, 'tools = ["a", "b"]'))
    out = role_tools(cfg.roles["r1"])
    out.append("c")
    out.clear()
    assert cfg.roles["r1"]["tools"] == ["a", "b"]
    assert role_tools(cfg.roles["r1"]) == ["a", "b"]


def test_req109_wip_limit_defaults_to_two(tmp_path):
    cfg = Config().load(write(tmp_path))
    assert cfg.general.get("wip_limit", 2) == 2


@pytest.mark.parametrize("value", [0, 5])
def test_req109_wip_limit_accepted(tmp_path, value):
    cfg = Config().load(write(tmp_path, f"[general]\nwip_limit = {value}"))
    assert cfg.general["wip_limit"] == value


@pytest.mark.parametrize("value", ["-1", "1.5", '"2"', "true", "[]"])
def test_req109_bad_wip_limit_rejected(tmp_path, value):
    p = write(tmp_path, f"[general]\nwip_limit = {value}")
    with pytest.raises(ConfigError, match="wip_limit"):
        Config().load(p)


@pytest.mark.parametrize("value", ["-1", "true"])
def test_bad_question_wait_minutes_rejected(tmp_path, value):
    p = write(tmp_path, f"[general]\nquestion_wait_minutes = {value}")
    with pytest.raises(ConfigError, match="question_wait_minutes must be an integer >= 0"):
        Config().load(p)


def test_req109_reload_keeps_wip_limit(tmp_path, capsys):
    p = write(tmp_path, "[general]\nwip_limit = 3")
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, '[general]\nwip_limit = "x"')
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.general["wip_limit"] == 3
    assert "config reload failed" in capsys.readouterr().out


def test_journal_defaults_to_true(tmp_path):
    cfg = Config().load(write(tmp_path))
    assert cfg.general.get("journal", True) is True


@pytest.mark.parametrize("value", ["false", "true"])
def test_journal_bool_accepted(tmp_path, value):
    cfg = Config().load(write(tmp_path, f"[general]\njournal = {value}"))
    assert cfg.general["journal"] is (value == "true")


@pytest.mark.parametrize("value", ['"yes"', "1", "0"])
def test_journal_non_bool_rejected(tmp_path, value):
    p = write(tmp_path, f"[general]\njournal = {value}")
    with pytest.raises(ConfigError, match="journal"):
        Config().load(p)


def test_journal_reload_keeps_previous_value(tmp_path, capsys):
    p = write(tmp_path, "[general]\njournal = false")
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, '[general]\njournal = "x"')
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.general["journal"] is False
    assert "config reload failed" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["orch.toml", "orch-workspace.toml"])
def test_journal_line_in_templates(name):
    from importlib import resources

    text = resources.files("beads_orch").joinpath(f"templates/{name}").read_text(encoding="utf-8")
    line = "# journal              = true # append each agent run and gate to <data_dir>/runs.jsonl"
    assert line in text.splitlines()


def test_default_validate_command_is_typed_for_a_change_named_like_a_spec():
    # openspec/specs/<name> may exist for an archived change of the same name; without
    # --type change the CLI then reports "Ambiguous item", so the default must type it.
    rendered = render(PIPELINE_DEFAULTS["validate_command"], {"change": "event-reactions"})
    assert shlex.split(rendered) == [
        "openspec",
        "validate",
        "event-reactions",
        "--type",
        "change",
        "--strict",
    ]
