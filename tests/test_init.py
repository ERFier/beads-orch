"""Tests for orch init and orch init --workspace."""

from __future__ import annotations

import re
import subprocess
import tomllib
import types
from importlib import resources

import pytest

from beads_orch.cli import cmd_init, detect_base_branch, detect_gate, toml_str
from beads_orch.config import Config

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


def test_workspace_writes_valid_toml(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    orch_toml = tmp_path / "orch.toml"
    assert orch_toml.exists()
    data = tomllib.loads(orch_toml.read_text(encoding="utf-8"))
    assert "workspace" in data
    assert "repos" in data
    assert "roles" in data


def test_workspace_config_loads(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    Config().load(tmp_path / "orch.toml")


def test_single_repo_template_mentions_gate_setup(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "# gate_setup" in text
    Config().load(tmp_path / "orch.toml")


def test_workspace_neutral_names(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "my-system" in text
    assert "my-app" in text
    assert "my-lib" in text
    assert "csaf" not in text.lower()


def test_workspace_gitignore_appended(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    gi = tmp_path / ".gitignore"
    assert gi.exists()
    assert ".orchestra/" in gi.read_text(encoding="utf-8").splitlines()


def test_workspace_gitignore_not_duplicated(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    _run_init(monkeypatch, tmp_path, workspace=True, force=True)
    lines = (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines.count(".orchestra/") == 1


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


@pytest.mark.parametrize(
    "files,expected",
    [
        (
            {"pyproject.toml": "[tool.ruff]\nline-length = 100\n"},
            ("ruff check . && ruff format --check . && pytest", True),
        ),
        (
            {".pre-commit-config.yaml": "repos: []\n", "package.json": "{}"},
            ("pre-commit run --all-files", True),
        ),
        (
            {"package.json": "{}"},
            ("npm test", True),
        ),
        (
            {"go.mod": "module example\n"},
            ("go test ./...", True),
        ),
        (
            {"pyproject.toml": "[tool.pytest.ini_options]\n"},
            ("pytest", True),
        ),
        (
            {},
            ("", False),
        ),
    ],
)
def test_detect_gate(tmp_path, files, expected):
    for name, content in files.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    assert detect_gate(tmp_path) == expected


def test_toml_str_plain():
    assert toml_str("widget") == '"widget"'


def test_toml_str_round_trip():
    name = r'odd"name\x'
    quoted = toml_str(name)
    doc = tomllib.loads(f"path = {quoted}")
    assert doc["path"] == name


def test_toml_str_rejects_control_characters():
    with pytest.raises(ValueError):
        toml_str("bad\x01name")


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


def test_single_repo_special_name_round_trip(tmp_path):
    """Names with TOML-special chars produce a valid quoted-key round-trip in the written file."""
    special = 'my"repo'
    quoted = toml_str(special)
    snippet = f"[repos.{quoted}]\npath = {quoted}\n"
    (tmp_path / "check.toml").write_text(snippet, encoding="utf-8")
    data = tomllib.loads((tmp_path / "check.toml").read_text(encoding="utf-8"))
    assert data["repos"][special]["path"] == special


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


def test_toml_str_injection_value_is_data():
    """A value crafted to inject TOML structure is written as data, not structure.

    The newline-injection vector (close the string on one line, add a key on the
    next) is stopped by the control-character check.  The quote-only vector is
    stopped by escaping; tomllib confirms no extra key is created.
    """
    with pytest.raises(ValueError):
        toml_str('"}\nmalicious = "injected"')

    value = '"end"'
    doc = tomllib.loads(f"path = {toml_str(value)}\n")
    assert doc["path"] == value
    assert "malicious" not in doc


def test_toml_str_backslash_only_roundtrip():
    """A value that is purely a Windows-style path (backslashes) round-trips exactly."""
    value = r"C:\Users\test\repo"
    doc = tomllib.loads(f"path = {toml_str(value)}\n")
    assert doc["path"] == value


@pytest.mark.parametrize("char", ["\x00", "\x1f"])
def test_toml_str_rejects_boundary_control_chars(char):
    """Control characters at the boundary of the rejected range (U+0000 and U+001F) raise."""
    with pytest.raises(ValueError):
        toml_str(f"value{char}end")


def test_toml_str_del_character_rejected():
    """DEL (U+007F) is a TOML control character and must be rejected with ValueError.

    The TOML spec forbids U+007F unescaped in a basic string.  The guard
    `ord(c) < 0x20` misses 0x7F; without rejection the output is invalid TOML
    (tomllib raises TOMLDecodeError on it).
    """
    with pytest.raises(ValueError):
        toml_str("value\x7fend")


def test_toml_str_space_allowed():
    """Space (U+0020) is not a control character and must not raise."""
    result = toml_str("hello world")
    doc = tomllib.loads(f"key = {result}\n")
    assert doc["key"] == "hello world"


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


def test_detect_gate_ruff_in_dependency_string(tmp_path):
    """pyproject.toml mentioning ruff only in a dependency string still triggers the ruff gate.

    The rule is substring-based, so any occurrence of 'ruff' in pyproject.toml matches,
    including entries like dependencies = ["ruff==0.6"] with no [tool.ruff] section.
    """
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["ruff==0.6"]\n',
        encoding="utf-8",
    )
    assert detect_gate(tmp_path) == ("ruff check . && ruff format --check . && pytest", True)


def test_detect_gate_pre_commit_only(tmp_path):
    """pre-commit-config.yaml alone (without package.json) selects the pre-commit gate."""
    (tmp_path / ".pre-commit-config.yaml").write_text("repos: []\n", encoding="utf-8")
    assert detect_gate(tmp_path) == ("pre-commit run --all-files", True)


def test_detect_gate_ruff_beats_pre_commit(tmp_path):
    """When ruff (in pyproject.toml) and pre-commit are both present, ruff wins."""
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n", encoding="utf-8")
    (tmp_path / ".pre-commit-config.yaml").write_text("repos: []\n", encoding="utf-8")
    assert detect_gate(tmp_path) == ("ruff check . && ruff format --check . && pytest", True)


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


def test_bundled_content_no_project_names(tmp_path, monkeypatch):
    """No bundled prompt, template, or init output contains a project-specific name."""
    pkg = resources.files("beads_orch")
    texts: dict[str, str] = {}

    for subdir in ("prompts", "templates"):
        for item in pkg.joinpath(subdir).iterdir():
            if item.is_file():
                texts[f"{subdir}/{item.name}"] = item.read_text(encoding="utf-8")

    widget_path = tmp_path / "widget"
    widget_path.mkdir()
    _make_single_repo(widget_path)
    _run_init(monkeypatch, widget_path)
    texts["init output"] = (widget_path / "orch.toml").read_text(encoding="utf-8")

    ws_path = tmp_path / "ws"
    ws_path.mkdir()
    _run_init(monkeypatch, ws_path, workspace=True)
    texts["init --workspace output"] = (ws_path / "orch.toml").read_text(encoding="utf-8")

    failures = [
        f"{name!r}: found denylist term {hit!r}"
        for name, text in texts.items()
        if (hit := _scan_for_denylist(text)) is not None
    ]
    assert not failures, "Project-specific names in shipped content:\n" + "\n".join(failures)


def test_denylist_matcher_catches_poison():
    """The matcher flags a string that contains a denylist term."""
    assert _scan_for_denylist("this prompt is tailored for csaf workflows") == "csaf"
    assert _scan_for_denylist("CSAF integration") == "csaf"
    assert _scan_for_denylist("no project names here") is None


# ---------------------------------------------------------------- max_replans comment in template


def test_single_repo_init_contains_max_replans_comment(tmp_path, monkeypatch):
    """orch init writes a commented max_replans line under [general]."""
    _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "# max_replans" in text


def test_bundled_template_contains_max_replans_comment():
    """The bundled orch.toml template contains the commented max_replans line."""
    from importlib import resources

    tmpl = resources.files("beads_orch").joinpath("templates/orch.toml").read_text(encoding="utf-8")
    assert "# max_replans" in tmpl


def test_template_mentions_gate_shell_and_loads(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "# gate_shell" in text
    Config().load(tmp_path / "orch.toml")


def test_single_repo_template_mentions_gate_stage_keys(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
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
    from beads_orch import config, strategies

    if not workspace:
        _make_single_repo(tmp_path)
    _run_init(monkeypatch, tmp_path, workspace=workspace)
    cfg = Config().load(tmp_path / "orch.toml")
    cfg = cfg if cfg is not None else config.C
    monkeypatch.setattr(config, "C", cfg)
    assert config.tool_strategy("codex", cfg) == "codex"
    assert strategies.provider_of("codex") == "openai"


def test_architecture_doc_states_codex_trust_model():
    from pathlib import Path

    doc = Path(__file__).resolve().parent.parent / "docs" / "architecture.md"
    assert "--dangerously-bypass-approvals-and-sandbox" in doc.read_text(encoding="utf-8")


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


@pytest.mark.parametrize("workspace", [False, True])
def test_templates_offer_integration_branches(tmp_path, monkeypatch, workspace):
    _run_init(monkeypatch, tmp_path, workspace=workspace)
    path = tmp_path / "orch.toml"
    text = path.read_text(encoding="utf-8")
    assert "# integration_branches = false" in text
    Config().load(path)
    path.write_text(
        text.replace("# integration_branches = false", "integration_branches = true", 1),
        encoding="utf-8",
    )
    Config().load(path)
