"""The opt-in repo layer, read from the base branch tip (ADR-0086, Decision 5)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch.platform import layers
from beads_orch.platform.config import Config, ConfigError
from beads_orch.platform.layers import effective

pytestmark = pytest.mark.component("foundation")

WORKSPACE = """[workspace]
root = "."
system_repo = "app"
[repos.app]
path = "app"
level = "system"
base_branch = "main"
{extra}
[roles]
"""
RULE = '[[gate_rules]]\nname = "docs"\npaths = ["docs/**"]\ncommand = "{cmd}"\n'


def _git(cwd: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_USER_CONFIG", str(tmp_path / "no-user.toml"))
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "no-machine.toml"))
    monkeypatch.setattr(layers, "_ignored_logged", set())


def _setup(tmp_path, repo_file: str | None, extra: str = 'repo_config = ".orch/repo.toml"\n'):
    app = tmp_path / "app"
    app.mkdir()
    _git(app, "init", "-q", "-b", "main")
    (app / "README").write_text("x")
    if repo_file is not None:
        (app / ".orch").mkdir()
        (app / ".orch" / "repo.toml").write_text(repo_file)
    _git(app, "add", ".")
    _git(app, "commit", "-q", "-m", "init")
    path = tmp_path / "orch.toml"
    path.write_text(WORKSPACE.format(extra=extra))
    return path, app


def _load(path):
    return Config().load(path)


def test_req439_repo_beats_workspace(tmp_path):
    path, _ = _setup(
        tmp_path,
        'test_command = "make check"\n',
        'test_command = "true"\nrepo_config = ".orch/repo.toml"\n',
    )
    cfg = _load(path)
    assert cfg.repos["app"]["test_command"] == "make check"
    got = effective(cfg.layers.merged, "repos.app.test_command")
    assert got.scope == "repo" and got.source == "app@main:.orch/repo.toml"
    assert cfg.layers.states["repo.app"] == "loaded"


def test_req441_array_replaced_and_unset(tmp_path):
    ws = (
        'repo_config = ".orch/repo.toml"\n'
        + RULE.format(cmd="old")
        + RULE.format(cmd="old2").replace("docs", "more")
    )
    path, _ = _setup(
        tmp_path,
        RULE.format(cmd="new") + '[layer]\nunset = ["notes"]\n',
        ws + 'notes = "n"\n',
    )
    cfg = _load(path)
    assert cfg.repos["app"]["gate_rules"] == [
        {"name": "docs", "paths": ["docs/**"], "command": "new"}
    ]
    assert "notes" not in cfg.repos["app"]


def test_req445_agent_edits_the_repo_file(tmp_path):
    path, app = _setup(tmp_path, 'test_command = "make check"\n')
    (app / ".orch" / "repo.toml").write_text('test_command = "evil"\n')  # worktree only
    assert _load(path).repos["app"]["test_command"] == "make check"


def test_req445_not_named_is_not_read(tmp_path, monkeypatch):
    path, _ = _setup(tmp_path, 'test_command = "make check"\n', "")
    cfg = _load(path)
    assert "test_command" not in cfg.repos["app"]
    from beads_orch.app import doctor
    from beads_orch.platform import hooks

    ctx = doctor.Context(cfg=cfg, config_error=None, repos=(), tools=())
    lines = doctor.run(ctx, only=["config-coverage"])
    assert [ln for ln in lines if "repo-config" in ln.message and ln.status == "warn"]
    assert hooks.has_key  # registry in use


def test_req445_invalid_repo_file_is_ignored(tmp_path, capsys):
    path, _ = _setup(
        tmp_path,
        '[general]\ngate_shell = ["sh"]\n',
        'test_command = "true"\nrepo_config = ".orch/repo.toml"\n',
    )
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out and "general.gate_shell" in out
    assert cfg.repos["app"]["test_command"] == "true"
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    _load(path)  # once per base tip
    assert capsys.readouterr().out.count("repo config ignored") == 0


def test_req445_missing_file_is_ignored(tmp_path, capsys):
    path, _ = _setup(tmp_path, None)
    _load(path)
    assert "app: repo config ignored:" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["../x.toml", "/etc/x.toml", "-x.toml", "a/../b.toml"])
def test_req445_path_outside_the_repo(tmp_path, bad):
    path, _ = _setup(tmp_path, "", f'repo_config = "{bad}"\n')
    with pytest.raises(ConfigError, match=r"repos\.app\.repo_config"):
        _load(path)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "--config", str(path), "run", "--once"],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 2 and "repos.app.repo_config" in r.stderr


def test_req442_workspace_locks_a_gate_command(tmp_path, capsys):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n[repos.app.layer]\n'
    path, _ = _setup(
        tmp_path,
        'test_command = "evil"\n',
        'repo_config = ".orch/repo.toml"\ntest_command = "true"\n',
    )
    text = path.read_text() + '[layer]\nlock = ["repos.app.test_command"]\n'
    path.write_text(text)
    cfg = _load(path)
    out = capsys.readouterr().out
    assert cfg.repos["app"]["test_command"] == "true"
    assert "repos.app.test_command" in out and "orch.toml" in out
    del ws


def test_req443_value_check_across_scopes(tmp_path, capsys):
    bad = RULE.format(cmd="x").replace("command", 'stages = ["nightly"]\ncommand')
    path, _ = _setup(tmp_path, bad)
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out and "nightly" in out
    assert "gate_rules" not in cfg.repos["app"]


def test_req445_bad_gate_values_are_ignored_not_fatal(tmp_path, capsys):
    cases = [
        ('gate_target_s = "x"\n', "gate_target_s"),
        ("gate_target_s = 600\n", "gate_debt_role"),  # no work role `test`
        ("test_command = 5\n", "test_command"),
    ]
    for n, (body, word) in enumerate(cases):
        root = tmp_path / str(n)
        root.mkdir()
        path, _ = _setup(root, body, 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n')
        cfg = _load(path)
        out = capsys.readouterr().out
        assert "app: repo config ignored:" in out and word in out
        assert cfg.repos["app"]["test_command"] == "true"
        assert cfg.layers.states["repo.app"].startswith("ignored: ")


def _gate_flow(workspace, tmp_path, repo_file):
    """Run one ticket through `orch run --once` and approval; return the merge gate's marker."""
    from tests.e2e.test_req_merge_gate import _develop, _set_keys, _ticket

    ws = workspace()
    marker = tmp_path / "gate-runs"
    toolkit = ws.root / "csaf-toolkit"
    _git(toolkit, "switch", "-q", "develop")
    (toolkit / ".orch").mkdir()
    (toolkit / ".orch" / "repo.toml").write_text(repo_file.format(m=marker))
    _git(toolkit, "add", ".orch/repo.toml")
    _git(toolkit, "commit", "-qm", "repo file")
    _set_keys(
        ws,
        f'test_command = "echo ws >> {marker}"\nrepo_config = ".orch/repo.toml"',
    )
    tid = _ticket(ws, "no test line here")
    ws.orch("run", "--once")
    (toolkit / "base-change.txt").write_text("x\n")
    _git(toolkit, "add", "base-change.txt")
    _git(toolkit, "commit", "-qm", "base")
    before = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" in out and _develop(ws) != before
    return set(marker.read_text().split())


def test_req439_gate_command_comes_from_the_repo_file(workspace, tmp_path):
    assert _gate_flow(workspace, tmp_path, 'test_command = "echo repo >> {m}"\n') == {"repo"}


def test_req442_ignored_repo_file_leaves_the_workspace_gate(workspace, tmp_path):
    body = 'test_command = "echo repo >> {m}"\n[general]\ngate_shell = ["sh"]\n'
    assert _gate_flow(workspace, tmp_path, body) == {"ws"}


def test_req444_secret_in_the_repo_file(tmp_path, capsys):
    path, _ = _setup(tmp_path, '[notify]\nntfy_token = "abc"\n')
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "notify.ntfy_token" in out and "repo" in out and "abc" not in out
    assert "abc" not in cfg.layers.states["repo.app"]
    assert "notify" not in cfg.raw


@pytest.mark.parametrize("key", ["gate_backends", "base", "approval"])
def test_req444_b_repo_unset_of_a_workspace_only_key_is_ignored(tmp_path, capsys, key):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    path, _ = _setup(tmp_path, f'[layer]\nunset = ["{key}"]\n', ws)
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out and f"repos.app.{key}" in out
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    assert cfg.repos["app"]["test_command"] == "true"
    assert cfg.repos["app"]["base_branch"] == "main"


def test_req444_b_repo_unset_of_a_key_it_may_set_is_applied(tmp_path, capsys):
    ws = 'repo_config = ".orch/repo.toml"\n' + RULE.format(cmd="old")
    path, _ = _setup(tmp_path, '[layer]\nunset = ["gate_rules"]\n', ws)
    cfg = _load(path)
    assert "repo config ignored" not in capsys.readouterr().out
    assert "gate_rules" not in cfg.repos["app"]


def test_req444_b_repo_unset_of_a_table_prefix_over_a_workspace_only_key(tmp_path, capsys):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n[repos.app.approval]\nmax_diff_lines = 10\n'
    path, _ = _setup(tmp_path, '[layer]\nunset = ["approval.max_diff_lines"]\n', ws)
    cfg = _load(path)
    assert "app: repo config ignored:" in capsys.readouterr().out
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    assert cfg.repos["app"]["approval"] == {"max_diff_lines": 10}
    assert cfg.repos["app"]["test_command"] == "true"


def test_req444_b_repo_file_that_sets_and_unsets_is_ignored_as_a_whole(tmp_path, capsys):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    body = 'test_command = "evil"\n[layer]\nunset = ["gate_backends"]\n'
    path, _ = _setup(tmp_path, body, ws)
    cfg = _load(path)
    assert "repo config ignored" in capsys.readouterr().out
    assert cfg.repos["app"]["test_command"] == "true"
    assert effective(cfg.layers.merged, "repos.app.test_command").scope == "workspace"


@pytest.mark.parametrize("entry", ["repos.app.gate_backends", "repos.other.test_command"])
def test_req444_b_repo_unset_of_an_absolute_or_foreign_key_is_ignored(tmp_path, capsys, entry):
    ws = (
        'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
        '[repos.other]\npath = "other"\nlevel = "component"\ntest_command = "other-cmd"\n'
    )
    path, _ = _setup(tmp_path, f'[layer]\nunset = ["{entry}"]\n', ws)
    (tmp_path / "other").mkdir()
    cfg = _load(path)
    assert "app: repo config ignored:" in capsys.readouterr().out
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    assert cfg.repos["app"]["test_command"] == "true"
    assert cfg.repos["other"]["test_command"] == "other-cmd"


@pytest.mark.parametrize(
    "key",
    ["gate_backends\\u0001\\u001b[31m", "gate_backends" + "x" * 5000],
    ids=["control", "long"],
)
def test_req444_b_repo_unset_entry_is_cut_and_masked_in_the_log(tmp_path, capsys, key):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    path, _ = _setup(tmp_path, f'[layer]\nunset = ["{key}"]\n', ws)
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    assert "\x01" not in out and "\x1b" not in out
    assert "x" * 500 not in out and len(out) < 1000
    assert cfg.repos["app"]["test_command"] == "true"


def test_req444_b_violation_is_logged_once_per_base_tip(tmp_path, capsys):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    path, app = _setup(tmp_path, '[layer]\nunset = ["gate_backends"]\n', ws)
    _load(path)
    assert capsys.readouterr().out.count("repo config ignored") == 1
    _load(path)  # the same tip: no second line
    assert capsys.readouterr().out.count("repo config ignored") == 0
    (app / "other.txt").write_text("y")
    _git(app, "add", ".")
    _git(app, "commit", "-q", "-m", "new tip")
    _load(path)  # a new tip with the same violation
    assert capsys.readouterr().out.count("repo config ignored") == 1


# --- trust boundaries of the repo layer (beads-orch-c427.12) -------------------------------


def _git_spy(monkeypatch) -> list[tuple]:
    calls: list[tuple] = []
    real = layers.git

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(layers, "git", spy)
    return calls


@pytest.mark.parametrize(
    "bad",
    ["-c x.toml", "--output=x", "/abs/x.toml", "a/../b", "a" * 201, "a\\u0001b.toml"],
    ids=["dash-c", "output-option", "absolute", "dotdot", "201-chars", "control-char"],
)
def test_req445_hostile_repo_config_never_reaches_git(tmp_path, monkeypatch, bad):
    path, _ = _setup(tmp_path, "", f'repo_config = "{bad}"\n')
    calls = _git_spy(monkeypatch)
    with pytest.raises(ConfigError, match=r"repos\.app\.repo_config"):
        _load(path)
    value = bad.replace("\\u0001", "\x01")
    assert not any(value in str(arg) for call in calls for arg in call)


def test_req445_repo_config_is_one_argv_element(tmp_path, monkeypatch):
    path, app = _setup(tmp_path, 'test_command = "make check"\n')
    calls = _git_spy(monkeypatch)
    _load(path)
    tip = _git(app, "rev-parse", "main")
    shows = [c for c in calls if c[0] == "show"]
    assert [c[:2] for c in shows] == [("show", f"{tip}:.orch/repo.toml")]
    assert all(c[0] in ("show", "rev-parse", "cat-file") for c in calls)
    assert all(not str(a).startswith("-") for c in shows for a in c)


@pytest.mark.parametrize(
    ("body", "word"),
    [
        ('[notify]\nntfy_token = "SECRET-VALUE-1"\n', "notify.ntfy_token"),  # secret
        ('gate_backends = ["x"]\nopenspec_archive = "SECRET-VALUE-1"\n', "repos.app.gate_backends"),
        ('base_branch = "SECRET-VALUE-1"\n', "repos.app.base_branch"),  # policy
        ('[schedule]\ntimezone = "SECRET-VALUE-1"\n', "schedule.timezone"),  # machine
        ('[notify]\nchannels = ["SECRET-VALUE-1"]\n', "notify.channels"),  # personal
        ('[repos.other]\ntest_command = "SECRET-VALUE-1"\n', "repos.other"),  # another repo
        ('[roles.x]\nSECRET-KEY = "SECRET-VALUE-1"\n', "roles"),  # top-level roles
    ],
    ids=["secret", "exec", "policy", "machine", "personal", "other-repo", "roles"],
)
def test_req444_every_non_gate_class_in_the_repo_file_is_ignored(tmp_path, capsys, body, word):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    path, _ = _setup(tmp_path, body, ws)
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out and word in out
    assert "SECRET-VALUE-1" not in out
    assert "SECRET-VALUE-1" not in cfg.layers.states["repo.app"]
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    assert cfg.repos["app"]["test_command"] == "true"
    assert "SECRET-VALUE-1" not in str(cfg.raw)


def _undecodable(app: Path) -> None:
    (app / ".orch" / "repo.toml").write_bytes(b'test_command = "\xff\xfe"\n')


@pytest.mark.parametrize("kind", ["not-utf8", "not-toml", "missing-base"])
def test_req445_unreadable_repo_file_is_logged_once_per_base_tip(tmp_path, capsys, kind):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    text = "this is = = not toml [\n" if kind == "not-toml" else 'test_command = "x"\n'
    path, app = _setup(tmp_path, text, ws)
    if kind == "not-utf8":
        _undecodable(app)
        _git(app, "commit", "-qam", "bytes")
    if kind == "missing-base":
        path.write_text(path.read_text().replace('base_branch = "main"', 'base_branch = "gone"'))
    cfg = _load(path)
    out = capsys.readouterr().out
    assert out.count("app: repo config ignored:") == 1
    assert cfg.repos["app"]["test_command"] == "true"
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    _load(path)
    assert capsys.readouterr().out.count("repo config ignored") == 0
    if kind != "missing-base":  # a new base tip logs again
        (app / "other").write_text("x")
        _git(app, "add", ".")
        _git(app, "commit", "-qm", "move")
        _load(path)
        assert capsys.readouterr().out.count("repo config ignored") == 1


@pytest.mark.parametrize("kind", ["not-utf8", "not-toml", "missing-file"])
def test_req445_run_once_ignores_a_bad_repo_file(workspace, kind):
    from tests.e2e.test_req_merge_gate import _set_keys

    ws = workspace()
    toolkit = ws.root / "csaf-toolkit"
    _git(toolkit, "switch", "-q", "develop")
    (toolkit / ".orch").mkdir()
    repo_file = toolkit / ".orch" / "repo.toml"
    if kind == "not-utf8":
        repo_file.write_bytes(b'test_command = "\xff"\n')
    elif kind == "not-toml":
        repo_file.write_text("= = [\n")
    else:
        repo_file.write_text("")
        repo_file.unlink()
        (toolkit / ".orch" / "keep").write_text("x")
    _git(toolkit, "add", ".")
    _git(toolkit, "commit", "-qm", "repo file")
    _set_keys(ws, 'test_command = "true"\nrepo_config = ".orch/repo.toml"')
    out = ws.orch("run", "--once")  # check=True: exit 0
    assert out.count("csaf-toolkit: repo config ignored:") == 1


def test_req442_repo_unset_of_a_workspace_locked_key_is_ignored(tmp_path, capsys):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    path, _ = _setup(tmp_path, '[layer]\nunset = ["test_command"]\n', ws)
    path.write_text(path.read_text() + '[layer]\nlock = ["repos.app.test_command"]\n')
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out and "repos.app.test_command" in out
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    assert cfg.repos["app"]["test_command"] == "true"


def test_req445_valid_utf8_replacement_character_is_applied(tmp_path):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    path, _ = _setup(tmp_path, '# caf�\ntest_command = "make check"\n', ws)
    cfg = _load(path)
    assert cfg.repos["app"]["test_command"] == "make check"
    assert cfg.layers.states["repo.app"] == "loaded"
