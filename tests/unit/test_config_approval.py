"""Config.load validation of require_approval, [repos.<db>.approval] and the summary role."""

from __future__ import annotations

import os

import pytest

from beads_orch.app import approval
from beads_orch.platform.config import APPROVAL_DEFAULTS, Config, ConfigError


def write(tmp_path, repo="", roles=""):
    p = tmp_path / "orch.toml"
    p.write_text(
        f'[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n{repo}\n[roles]\n{roles}\n',
        encoding="utf-8",
    )
    return p


def test_defaults_constant():
    assert APPROVAL_DEFAULTS == {
        "threshold": 40,
        "labels": ["security-sensitive"],
        "paths": [],
        "max_diff_lines": 400,
    }


@pytest.mark.parametrize("repo", ["", "require_approval = true", "require_approval = false"])
def test_valid_bool_or_missing(tmp_path, repo):
    Config().load(write(tmp_path, repo))


def test_policy_without_table_loads(tmp_path):
    Config().load(write(tmp_path, 'require_approval = "policy"'))


@pytest.mark.parametrize(
    ("toml", "value"),
    [
        ('"sometimes"', "sometimes"),
        ("1", 1),
        ("0", 0),
        ('""', ""),
        ('"yes"', "yes"),
        ('"true"', "true"),
        ('"false"', "false"),
        ('"polcy"', "polcy"),
    ],
)
def test_bad_require_approval(tmp_path, toml, value):
    with pytest.raises(ConfigError) as e:
        Config().load(write(tmp_path, f"require_approval = {toml}"))
    assert "require_approval" in str(e.value)
    assert repr(value) in str(e.value)


BAD_TABLES = [
    ("approval = 3", "must be a table"),
    ("[repos.sys.approval]\nlimit = 1", "unknown key 'limit'"),
    ("[repos.sys.approval]\nthreshold = -1", "threshold"),
    ("[repos.sys.approval]\nthreshold = true", "threshold"),
    ('[repos.sys.approval]\nlabels = "x"', "labels"),
    ('[repos.sys.approval]\nlabels = [""]', "labels"),
    ('[repos.sys.approval]\npaths = ["/etc/*"]', "paths"),
    ('[repos.sys.approval]\npaths = ["a/../b"]', "paths"),
    ('[repos.sys.approval]\npaths = [""]', "paths"),
    ('[repos.sys.approval]\npaths = "x"', "paths"),
    ("[repos.sys.approval]\nmax_diff_lines = 0", "max_diff_lines"),
    ("[repos.sys.approval]\nmax_diff_lines = true", "max_diff_lines"),
]


@pytest.mark.parametrize("mode", ["true", '"policy"'])
@pytest.mark.parametrize(("table", "needle"), BAD_TABLES)
def test_bad_table(tmp_path, mode, table, needle):
    repo = f"require_approval = {mode}\n{table}"
    with pytest.raises(ConfigError, match=needle):
        Config().load(write(tmp_path, repo))


def test_valid_table(tmp_path):
    repo = (
        'require_approval = "policy"\n[repos.sys.approval]\nthreshold = 0\n'
        'labels = ["a"]\npaths = ["src/**"]\nmax_diff_lines = 1'
    )
    Config().load(write(tmp_path, repo))


DIRS = [
    ("adr_dir", '"/abs"'),
    ("security_dir", '"../x"'),
    ("schemas_dir", "5"),
    ("adr_dir", '"\\\\x"'),
    ("adr_dir", '"C:/x"'),
]


@pytest.mark.parametrize(("key", "value"), DIRS)
def test_dirs_under_policy(tmp_path, key, value):
    with pytest.raises(ConfigError, match=key):
        Config().load(write(tmp_path, f'require_approval = "policy"\n{key} = {value}'))
    Config().load(write(tmp_path, f"require_approval = true\n{key} = {value}"))


def test_empty_and_relative_dirs_valid(tmp_path):
    repo = 'require_approval = "policy"\nadr_dir = ""\nsecurity_dir = "docs/sec"'
    Config().load(write(tmp_path, repo))


def test_summary_role_kind(tmp_path):
    with pytest.raises(ConfigError, match=r"\[roles.summary\] kind must be"):
        Config().load(write(tmp_path, roles='[roles.summary]\nkind = "work"'))
    with pytest.raises(ConfigError, match=r"\[roles.x\] kind \"summary\" is only allowed"):
        Config().load(write(tmp_path, roles='[roles.x]\nkind = "summary"'))
    Config().load(write(tmp_path, roles='[roles.summary]\nkind = "summary"'))
    Config().load(write(tmp_path, roles="[roles.summary]\n"))


def test_reload_keeps_old_repos(tmp_path, capsys):
    p = write(tmp_path, "require_approval = false")
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, 'require_approval = "sometimes"')
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.repos["sys"]["require_approval"] is False
    assert "config reload failed" in capsys.readouterr().out


@pytest.mark.req("REQ-275")
def test_req275_policy_loaded_entries(tmp_path, monkeypatch):
    (tmp_path / "sys").mkdir()
    path = tmp_path / "orch.toml"
    path.write_text(
        '[workspace]\nroot = "."\nsystem_repo = "sys"\nprompts_dir = "sys/prompts"\n'
        '[repos.sys]\npath = "sys"\n[roles]\n'
        '[plugins]\nfiles = ["sys/plugins/notify_team.py"]\n',
        encoding="utf-8",
    )
    cfg = Config().load(path)
    monkeypatch.setattr("beads_orch.platform.config.C", cfg)
    monkeypatch.setattr(approval, "C", cfg)
    assert approval.policy("sys").loaded == (
        ("file", "plugins/notify_team.py"),
        ("dir", "prompts"),
    )

    path.write_text(
        '[workspace]\nroot = "."\nsystem_repo = "sys"\n'
        '[repos.sys]\npath = "sys"\n[roles]\n'
        '[plugins]\nfiles = ["plugins/x.py"]\n',
        encoding="utf-8",
    )
    cfg = Config().load(path)
    monkeypatch.setattr("beads_orch.platform.config.C", cfg)
    monkeypatch.setattr(approval, "C", cfg)
    assert approval.policy("sys").loaded == ()


def _policy(tmp_path, monkeypatch, plugins=(), prompts=None):
    (tmp_path / "sys").mkdir(exist_ok=True)
    path = tmp_path / "orch.toml"
    head = '[workspace]\nroot = "."\nsystem_repo = "sys"\n'
    if prompts is not None:
        head += f'prompts_dir = "{prompts}"\n'
    files = ", ".join(f'"{p}"' for p in plugins)
    path.write_text(
        f'{head}[repos.sys]\npath = "sys"\n[roles]\n[plugins]\nfiles = [{files}]\n',
        encoding="utf-8",
    )
    cfg = Config().load(path)
    monkeypatch.setattr("beads_orch.platform.config.C", cfg)
    monkeypatch.setattr(approval, "C", cfg)
    return approval.policy("sys").loaded


@pytest.mark.req("REQ-275")
def test_req275_plugin_entry_escaping_the_repo_is_left_out(tmp_path, monkeypatch):
    outside = tmp_path / "outside.py"
    loaded = _policy(
        tmp_path, monkeypatch, ["sys/../outside.py", str(outside), "sys/plugins/in.py"]
    )
    assert loaded == (("file", "plugins/in.py"),)


@pytest.mark.req("REQ-275")
def test_req275_plugin_entry_is_normalized(tmp_path, monkeypatch):
    loaded = _policy(tmp_path, monkeypatch, ["sys/./plugins/a.py", "sys/plugins/../plugins/a.py"])
    assert loaded == (("file", "plugins/a.py"),)


@pytest.mark.req("REQ-275")
def test_req275_prompts_dir_trailing_slash_and_unset(tmp_path, monkeypatch):
    assert _policy(tmp_path, monkeypatch, prompts="sys/prompts/") == (("dir", "prompts"),)
    assert _policy(tmp_path, monkeypatch) == ()


@pytest.mark.req("REQ-275")
def test_req275_symlinked_plugin_to_outside_follows_resolve(tmp_path, monkeypatch):
    (tmp_path / "sys" / "plugins").mkdir(parents=True)
    target = tmp_path / "elsewhere.py"
    target.write_text("", encoding="utf-8")
    (tmp_path / "sys" / "plugins" / "link.py").symlink_to(target)
    assert _policy(tmp_path, monkeypatch, ["sys/plugins/link.py"]) == ()
