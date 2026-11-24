"""Tests for orch init and orch init --workspace."""

from __future__ import annotations

import re
import subprocess
import tomllib
import types
from importlib import resources

import pytest

from beads_orch.app.cli.setup import cmd_init, detect_base_branch
from beads_orch.platform.config import Config
from tests.cli_modules import having as cli_having

pytestmark = pytest.mark.component("ops")

DENYLIST = ("csaf", "kunbus", "apt-inventory", "package_finder", "keycloak")


def _scan_for_denylist(text: str) -> str | None:
    """Return the first DENYLIST term found (case-insensitive), or None."""
    for term in DENYLIST:
        if re.search(term, text, re.IGNORECASE):
            return term
    return None


def _run_init(monkeypatch, tmp_path, workspace=False, force=False):
    monkeypatch.chdir(tmp_path)
    cmd_init(types.SimpleNamespace(workspace=workspace, force=force))


def test_single_repo_template_mentions_gate_setup(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "# gate_setup" in text
    Config().load(tmp_path / "orch.toml")


def test_default_init_single_repo(tmp_path, monkeypatch):
    """Default (no --workspace) produces the single-repo template."""
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "single-repo" in text
    assert "csaf" not in text.lower()


def test_workspace_flag_false_does_not_write_workspace_template(tmp_path, monkeypatch):
    """Explicit workspace=False behaves identically to the default."""
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "my-system" not in text


def _make_repo(path, initial_branch="main"):
    """Initialize a git repo with one commit on the given branch."""
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "symbolic-ref", "HEAD", f"refs/heads/{initial_branch}"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.name", "Test"],
        check=True,
        capture_output=True,
    )
    (path / "f.txt").write_text("x")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "commit", "-m", "init"], check=True, capture_output=True
    )


def test_detect_base_branch_prefers_develop(tmp_path):
    _make_repo(tmp_path, initial_branch="main")
    subprocess.run(
        ["git", "-C", str(tmp_path), "branch", "develop"], check=True, capture_output=True
    )
    assert detect_base_branch(tmp_path) == ("develop", True)


def test_detect_base_branch_only_main(tmp_path):
    _make_repo(tmp_path, initial_branch="main")
    assert detect_base_branch(tmp_path) == ("main", True)


def test_detect_base_branch_current_branch_fallback(tmp_path):
    _make_repo(tmp_path, initial_branch="trunk")
    assert detect_base_branch(tmp_path) == ("trunk", True)


def test_detect_base_branch_not_a_repo(tmp_path):
    assert detect_base_branch(tmp_path) == ("main", False)


# ---------------------------------------------------------------- single-repo init tests


def _make_single_repo(path, branch="develop"):
    """Git repo with a develop branch and a pyproject.toml mentioning ruff."""
    _make_repo(path, initial_branch=branch)
    (path / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n", encoding="utf-8")


def test_single_repo_init_loads(tmp_path, monkeypatch):
    """orch init writes orch.toml that Config().load() accepts without error."""
    _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    Config().load(tmp_path / "orch.toml")


def test_single_repo_roles_all_repo_level(tmp_path, monkeypatch):
    """All roles in the single-repo config have level='repo'; none have level='system'."""
    _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    data = tomllib.loads((tmp_path / "orch.toml").read_text(encoding="utf-8"))
    roles = data["roles"]
    required = {
        "plan",
        "replan",
        "arch",
        "security-arch",
        "review",
        "security-review",
        "answer-opus",
        "spec-archive",
    }
    assert required.issubset(roles.keys()), f"missing roles: {required - roles.keys()}"
    assert not any(r.get("level") == "system" for r in roles.values()), (
        "found a role with level='system'"
    )
    assert all(r["level"] == "repo" for r in roles.values() if "level" in r), (
        "found a non-repo level"
    )
    assert (
        not {
            "system-plan",
            "system-arch",
            "system-security-arch",
            "system-spec-archive",
            "answer-system",
            "delegate",
        }
        & roles.keys()
    )
    cfg = Config().load(tmp_path / "orch.toml")
    assert len(cfg.repos) == 1
    assert cfg.repos[cfg.system].get("level", "repo") == "repo"


def test_single_repo_role_prompts_exist(tmp_path, monkeypatch):
    """Each role's prompt field names a file that exists in the bundled prompts directory."""
    _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    data = tomllib.loads((tmp_path / "orch.toml").read_text(encoding="utf-8"))
    prompts_ref = resources.files("beads_orch").joinpath("prompts")
    for role_name, role in data["roles"].items():
        if "prompt" in role:
            assert prompts_ref.joinpath(role["prompt"]).is_file(), (
                f"role {role_name!r}: prompt {role['prompt']!r} not found in bundled prompts"
            )


def test_single_repo_force_and_gitignore(tmp_path, monkeypatch):
    """--force overwrites; .orchestra/ is appended to .gitignore exactly once."""
    _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    with pytest.raises(SystemExit):
        _run_init(monkeypatch, tmp_path)
    _run_init(monkeypatch, tmp_path, force=True)
    assert (tmp_path / "orch.toml").exists()
    lines = (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines.count(".orchestra/") == 1


def test_single_repo_no_marker(tmp_path, monkeypatch, capsys):
    """No-marker repo writes test_command='' and stdout hints to set it."""
    _make_repo(tmp_path, initial_branch="develop")
    _run_init(monkeypatch, tmp_path)
    data = tomllib.loads((tmp_path / "orch.toml").read_text(encoding="utf-8"))
    name = tmp_path.name
    assert data["repos"][name]["test_command"] == ""
    out = capsys.readouterr().out
    assert "set test_command" in out


# ---------------------------------------------------------------- toml_str injection / values-as-data


# ---------------------------------------------------------------- base-branch precedence / robustness


def test_detect_base_branch_all_three_present(tmp_path):
    """With develop, main, and master all present, develop wins (full precedence check)."""
    _make_repo(tmp_path, initial_branch="main")
    subprocess.run(
        ["git", "-C", str(tmp_path), "branch", "develop"], check=True, capture_output=True
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "branch", "master"], check=True, capture_output=True
    )
    assert detect_base_branch(tmp_path) == ("develop", True)


def test_detect_base_branch_main_beats_master(tmp_path):
    """With main and master present (no develop), main wins."""
    _make_repo(tmp_path, initial_branch="master")
    subprocess.run(["git", "-C", str(tmp_path), "branch", "main"], check=True, capture_output=True)
    assert detect_base_branch(tmp_path) == ("main", True)


def _make_empty_repo(path, initial_branch="main"):
    """git init with no commits; HEAD points to the given unborn branch."""
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "symbolic-ref", "HEAD", f"refs/heads/{initial_branch}"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.name", "Test"],
        check=True,
        capture_output=True,
    )


def test_detect_base_branch_no_commits(tmp_path):
    """A repo with no commits returns ('main', False) without raising.

    An unborn branch (HEAD exists, no commits, no refs) is not a reliable signal
    of the intended base branch, so detected must be False.
    """
    _make_empty_repo(tmp_path, initial_branch="main")
    result = detect_base_branch(tmp_path)
    assert result == ("main", False)


def test_cmd_init_non_repo_prints_warning(tmp_path, monkeypatch, capsys):
    """cmd_init in a non-git directory prints a base-branch warning."""
    _run_init(monkeypatch, tmp_path)
    out = capsys.readouterr().out
    assert "Warning" in out
    assert "base branch" in out


def test_detect_base_branch_empty_repo_on_develop(tmp_path):
    """An empty repo whose HEAD points to 'develop' still returns ('main', False).

    An unborn branch is not a reliable signal: no commit means no ref yet,
    so the loop over (develop, main, master) finds nothing and the HEAD fallback
    also fails at rev-parse --verify HEAD, giving ('main', False).
    """
    _make_empty_repo(tmp_path, initial_branch="develop")
    assert detect_base_branch(tmp_path) == ("main", False)


def test_cmd_init_empty_repo_writes_valid_toml(tmp_path, monkeypatch):
    """cmd_init in a repo with no commits writes valid, parseable TOML without raising."""
    _make_empty_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    data = tomllib.loads((tmp_path / "orch.toml").read_text(encoding="utf-8"))
    assert "repos" in data


def test_cmd_init_empty_repo_both_warnings(tmp_path, monkeypatch, capsys):
    """An empty repo with no marker files triggers both the base-branch and gate warnings."""
    _make_empty_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    out = capsys.readouterr().out
    assert "Warning" in out
    assert "base branch" in out
    assert "set test_command" in out


# ---------------------------------------------------------------- gate edge cases


# ---------------------------------------------------------------- regression: template substitution


def test_single_repo_no_unsubstituted_placeholders(tmp_path, monkeypatch):
    """The generated orch.toml contains no literal string.Template placeholders.

    Confirms that string.Template.substitute() was called (not skipped or partially applied).
    """
    _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "$repo" not in text
    assert "$base_branch" not in text
    assert "$test_command" not in text


# ---------------------------------------------------------------- denylist guard


def _spec_context_outputs(tmp_path, monkeypatch) -> dict[str, str]:
    """`orch spec-context` output in both formats for a neutral configuration."""
    import contextlib
    import io

    from beads_orch.adapters import openspec, speckit
    from beads_orch.app.cli import work as cli_work
    from beads_orch.platform import config

    d = tmp_path / "ctx"
    d.mkdir()
    _make_single_repo(d)
    _run_init(monkeypatch, d)
    cfg = Config().load(d / "orch.toml")
    for mod in (config, *cli_having("C"), speckit, openspec):
        monkeypatch.setattr(mod, "C", cfg)
    out = {}
    for fmt in ("speckit", "openspec"):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_work.cmd_spec_context(types.SimpleNamespace(repo=None, format=fmt))
        assert rc == 0
        out[f"spec-context --format {fmt}"] = buf.getvalue()
    return out


def _bundled_texts(root, prefix: str) -> dict[str, str]:
    """Every regular file below ``root``, recursively, keyed by its relative path."""
    out: dict[str, str] = {}
    for item in root.iterdir():
        name = f"{prefix}/{item.name}"
        if item.is_file():
            out[name] = item.read_text(encoding="utf-8")
        elif item.is_dir() and item.name != "__pycache__":
            out.update(_bundled_texts(item, name))
    return out


def _denylist_failures(texts: dict[str, str]) -> list[str]:
    return [
        f"{name!r}: found denylist term {hit!r}"
        for name, text in texts.items()
        if (hit := _scan_for_denylist(text)) is not None
    ]


def test_bundled_content_guard_names_file_and_match_in_nested_file(tmp_path):
    """A planted term in a nested bundled file is reported with its relative path and term."""
    nested = tmp_path / "skills" / "one" / "deep"
    nested.mkdir(parents=True)
    (tmp_path / "skills" / "top.md").write_text("fine\n", encoding="utf-8")
    (nested / "note.md").write_text("see Kunbus docs\n", encoding="utf-8")
    texts = _bundled_texts(tmp_path / "skills", "skills")
    assert set(texts) == {"skills/top.md", "skills/one/deep/note.md"}
    failures = _denylist_failures(texts)
    assert len(failures) == 1
    assert "skills/one/deep/note.md" in failures[0] and "kunbus" in failures[0]


def test_bundled_content_no_project_names(tmp_path, monkeypatch):
    """No bundled prompt, template, or init output contains a project-specific name."""
    pkg = resources.files("beads_orch")
    texts: dict[str, str] = {}

    for subdir in ("prompts", "templates", "skills"):
        texts.update(_bundled_texts(pkg.joinpath(subdir), subdir))

    widget_path = tmp_path / "widget"
    widget_path.mkdir()
    _make_single_repo(widget_path)
    _run_init(monkeypatch, widget_path)
    texts["init output"] = (widget_path / "orch.toml").read_text(encoding="utf-8")

    ws_path = tmp_path / "ws"
    ws_path.mkdir()
    _run_init(monkeypatch, ws_path, workspace=True)
    texts["init --workspace output"] = (ws_path / "orch.toml").read_text(encoding="utf-8")

    texts.update(_spec_context_outputs(tmp_path, monkeypatch))

    failures = _denylist_failures(texts)
    assert not failures, "Project-specific names in shipped content:\n" + "\n".join(failures)


# ---------------------------------------------------------------- max_replans comment in template


def test_single_repo_init_contains_max_replans_comment(tmp_path, monkeypatch):
    """orch init writes a commented max_replans line under [general]."""
    _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "# max_replans" in text


def test_template_mentions_gate_shell_and_loads(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "# gate_shell" in text
    Config().load(tmp_path / "orch.toml")


def test_single_repo_template_mentions_gate_stage_keys(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "# attempt_check_command" in text
    assert "# attempt_test_command" in text
    assert "# reuse_gate_results" in text
    assert "# gate_rerun" in text
    Config().load(tmp_path / "orch.toml")


_CODEX_CMD = ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]


def _template_texts(tmp_path, monkeypatch):
    """The `orch init` output of both templates (the single-repo one is a string.Template)."""
    out = {}
    for name, workspace in (("orch.toml", False), ("orch-workspace.toml", True)):
        d = tmp_path / name.removesuffix(".toml")
        d.mkdir()
        if not workspace:
            _make_single_repo(d)
        _run_init(monkeypatch, d, workspace=workspace)
        out[name] = (d / "orch.toml").read_text(encoding="utf-8")
    return out


def test_templates_codex_cmd(tmp_path, monkeypatch):
    for text in _template_texts(tmp_path, monkeypatch).values():
        assert tomllib.loads(text)["tools"]["codex"]["cmd"] == _CODEX_CMD


def test_templates_have_no_full_auto_resume_or_last(tmp_path, monkeypatch):
    base = resources.files("beads_orch").joinpath("templates")
    for f in base.iterdir():
        if f.is_file():
            assert "--full-auto" not in f.read_text(encoding="utf-8")
    for text in _template_texts(tmp_path, monkeypatch).values():
        for tool in tomllib.loads(text)["tools"].values():
            assert "resume" not in tool["cmd"]
            assert "--last" not in tool["cmd"]


def test_templates_codex_comment_names_version_and_trust_model(tmp_path, monkeypatch):
    for text in _template_texts(tmp_path, monkeypatch).values():
        head = text.split("[tools.codex]")[0]
        comment = "\n".join(head.splitlines()[-4:])
        assert "0.160" in comment
        assert "container" in comment
        assert "sandbox" in comment


@pytest.mark.parametrize("workspace", [True, False])
def test_init_codex_tool_resolves_to_codex_strategy(tmp_path, monkeypatch, workspace):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    if not workspace:
        _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path, workspace=workspace)
    cfg = Config().load(tmp_path / "orch.toml")
    cfg = cfg if cfg is not None else config.C
    monkeypatch.setattr(config, "C", cfg)
    assert config.tool_strategy("codex", cfg) == "codex"
    assert strategies.provider_of("codex") == "openai"


_MAX_SENDBACKS_LINE = (
    "# max_sendbacks        = 3    # send-backs per ticket before it goes to needs-human"
)


@pytest.mark.parametrize("workspace", [True, False])
def test_templates_show_commented_max_sendbacks(tmp_path, monkeypatch, workspace):
    if not workspace:
        _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path, workspace=workspace)
    path = tmp_path / "orch.toml"
    assert _MAX_SENDBACKS_LINE in path.read_text(encoding="utf-8")
    config = Config()
    config.load(path)
    assert "max_sendbacks" not in config.general


_WIP_LIMIT_LINE = (
    "# wip_limit            = 2    # new work waits while more tickets are in review or merge; "
    "0 = off"
)


@pytest.mark.parametrize("workspace", [True, False])
def test_templates_show_commented_wip_limit(tmp_path, monkeypatch, workspace):
    if not workspace:
        _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path, workspace=workspace)
    path = tmp_path / "orch.toml"
    assert _WIP_LIMIT_LINE in path.read_text(encoding="utf-8")
    config = Config()
    config.load(path)
    assert "wip_limit" not in config.general


@pytest.mark.parametrize("workspace", [False, True])
def test_templates_offer_integration_branches(tmp_path, monkeypatch, workspace):
    _run_init(monkeypatch, tmp_path, workspace=workspace)
    path = tmp_path / "orch.toml"
    text = path.read_text(encoding="utf-8")
    assert (
        "# require_approval: true = stop at ready-to-merge until `orch approve` records an approval; "
        "`orch run` then merges it; false = merge after review;"
    ) in text
    assert (
        "# integration_branches: true = one feature/<change> branch per planned change, "
        "merged once by `orch run` after `orch approve <epic>` (default false)"
    ) in text
    assert "# integration_branches = false" in text
    assert "# test_budget_s = 30" in text
    assert "# test_budget_e2e = 5" in text
    assert '# test_budget_e2e_group = "tests/e2e"' in text
    Config().load(path)
    path.write_text(
        text.replace("# integration_branches = false", "integration_branches = true", 1),
        encoding="utf-8",
    )
    Config().load(path)


@pytest.mark.parametrize("workspace", [False, True])
def test_templates_rank_role_and_commented_candidates(tmp_path, monkeypatch, workspace):
    if not workspace:
        _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path, workspace=workspace)
    path = tmp_path / "orch.toml"
    text = path.read_text(encoding="utf-8")
    config = Config()
    config.load(path)
    assert config.roles["rank"] == {
        "level": "system" if workspace else "repo",
        "kind": "rank",
        "tool": "claude-opus-readonly",
        "prompt": "ranker.md",
    }
    assert "candidates" not in config.raw
    assert "# [candidates]" in text
    assert "# autonomy = 0" in text


@pytest.mark.parametrize("workspace", [False, True])
def test_init_templates_describe_every_work_and_plan_role(tmp_path, monkeypatch, workspace):
    _run_init(monkeypatch, tmp_path, workspace=workspace)
    cfg = Config().load(tmp_path / "orch.toml")
    for name, rc in cfg.roles.items():
        if rc.get("kind") in ("work", "plan"):
            desc = rc.get("description")
            assert desc, name
            assert len(desc) <= 500 and "\n" not in desc, name


def _git_main(path):
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        cwd=path,
        check=True,
    )


def test_req480_inventory_of_a_project(tmp_path, monkeypatch, capsys):
    import json

    _git_main(tmp_path)
    (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")
    for d in (".beads", "openspec", "docs/adr"):
        (tmp_path / d).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    cmd_init(types.SimpleNamespace(workspace=False, force=False, detect=True, json=True))
    inv = json.loads(capsys.readouterr().out)
    assert inv["base_branch"] == {"value": "main", "detected": True}
    assert inv["test_command"] == {"value": "go test ./...", "detected": True}
    assert inv["beads"] is True
    assert inv["spec_formats"] == ["openspec"]
    assert inv["decision_sources"] == ["docs/adr"]
    assert not (tmp_path / "orch.toml").exists()


@pytest.mark.parametrize("opts", [{"detect": True}, {"json": True}])
def test_req480_incomplete_options(tmp_path, monkeypatch, opts):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as e:
        cmd_init(types.SimpleNamespace(workspace=False, force=False, **opts))
    assert e.value.code == 2
    assert not (tmp_path / "orch.toml").exists()


def _detect(monkeypatch, capsys):
    import json

    cmd_init(types.SimpleNamespace(workspace=False, force=False, detect=True, json=True))
    return json.loads(capsys.readouterr().out)


def test_req480_only_git_is_started(tmp_path, monkeypatch, capsys):
    import os
    import stat

    _git_main(tmp_path)
    marker = tmp_path / "marker"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for prog in ("claude", "codex"):
        fake = bin_dir / prog
        fake.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    started: list[str] = []
    real_popen = subprocess.Popen

    def recording(args, *a, **k):
        started.append(args[0] if not isinstance(args, str) else args)
        return real_popen(args, *a, **k)

    monkeypatch.setattr(subprocess, "Popen", recording)
    monkeypatch.chdir(tmp_path)
    inv = _detect(monkeypatch, capsys)
    assert started
    assert {os.path.basename(p) for p in started} == {"git"}
    assert not marker.exists()
    assert inv["agent_programs"] == {"claude": True, "codex": True}


def test_req480_non_git_directory(tmp_path, monkeypatch, capsys):
    work = tmp_path / "plain"
    work.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.chdir(work)
    inv = _detect(monkeypatch, capsys)
    assert inv["base_branch"]["detected"] is False


def test_req480_existing_orch_toml_untouched(tmp_path, monkeypatch, capsys):
    _git_main(tmp_path)
    (tmp_path / "orch.toml").write_text("# mine\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    inv = _detect(monkeypatch, capsys)
    assert inv["base_branch"]["detected"] is True
    assert (tmp_path / "orch.toml").read_text(encoding="utf-8") == "# mine\n"


def test_req480_hostile_layout_does_not_hang(tmp_path, monkeypatch, capsys):
    import os

    outside = tmp_path / "outside"
    outside.mkdir()
    cwd = tmp_path / "proj"
    (cwd / "docs").mkdir(parents=True)
    _git_main(cwd)
    (cwd / "docs" / "adr").symlink_to(outside, target_is_directory=True)
    os.mkfifo(cwd / "DECISIONS.md")
    (cwd / "ünï").mkdir()
    monkeypatch.chdir(cwd)
    inv = _detect(monkeypatch, capsys)
    assert inv["decision_sources"] == ["docs/adr", "DECISIONS.md"]
