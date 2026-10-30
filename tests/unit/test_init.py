"""Tests for orch init and orch init --workspace."""

from __future__ import annotations

import string
import tomllib
from importlib import resources

import pytest

from beads_orch.cli import detect_gate, toml_str
from beads_orch.config import Config
from beads_orch.doctor import Context, _check_secrets
from tests.integration.test_init import _run_init, _scan_for_denylist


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


def test_workspace_neutral_names(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "my-system" in text
    assert "my-app" in text
    assert "my-lib" in text
    assert "csaf" not in text.lower()


def test_req380_template_examples(tmp_path, monkeypatch):
    runners = ("pytest", "go test", "vitest", "cargo", "mvn")
    for workspace in (False, True):
        directory = tmp_path / ("workspace" if workspace else "single-repo")
        directory.mkdir()
        target = _render(directory, monkeypatch, workspace)
        cfg = Config().load(target)
        text = target.read_text(encoding="utf-8")
        comments = "\n".join(
            line for line in text.splitlines() if line.strip().startswith("#")
        )
        for runner in runners:
            assert runner in comments
        assert "ORCH_GATE_REPORT" in comments
        assert "Gates in other languages" in comments
        if workspace:
            assert cfg.repos["my-lib"]["test_command"] == "go test ./..."
        else:
            assert "$$" not in text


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


def test_single_repo_special_name_round_trip(tmp_path):
    """Names with TOML-special chars produce a valid quoted-key round-trip in the written file."""
    special = 'my"repo'
    quoted = toml_str(special)
    snippet = f"[repos.{quoted}]\npath = {quoted}\n"
    (tmp_path / "check.toml").write_text(snippet, encoding="utf-8")
    data = tomllib.loads((tmp_path / "check.toml").read_text(encoding="utf-8"))
    assert data["repos"][special]["path"] == special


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


# ---------------------------------------------------------------- denylist guard


def test_denylist_matcher_catches_poison():
    """The matcher flags a string that contains a denylist term."""
    assert _scan_for_denylist("this prompt is tailored for csaf workflows") == "csaf"
    assert _scan_for_denylist("CSAF integration") == "csaf"
    assert _scan_for_denylist("no project names here") is None


# ---------------------------------------------------------------- max_replans comment in template


def test_bundled_template_contains_max_replans_comment():
    """The bundled orch.toml template contains the commented max_replans line."""
    from importlib import resources

    tmpl = resources.files("beads_orch").joinpath("templates/orch.toml").read_text(encoding="utf-8")
    assert "# max_replans" in tmpl


def test_architecture_doc_states_codex_trust_model():
    from pathlib import Path

    doc = Path(__file__).resolve().parents[2] / "docs" / "architecture.md"
    assert "--dangerously-bypass-approvals-and-sandbox" in doc.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["orch.toml", "orch-workspace.toml"])
def test_readonly_claude_tool_disallows_bash_and_edit(name):
    """The read-only tool pre-approves read tools and Write, and denies Bash and Edit."""
    from importlib import resources

    text = resources.files("beads_orch").joinpath(f"templates/{name}").read_text(encoding="utf-8")
    section = text.split("[tools.claude-opus-readonly]")[1].split("\n[")[0]
    assert '"--allowedTools", "Read,Glob,Grep,Write"' in section
    assert '"--disallowedTools", "Bash,Edit,NotebookEdit"' in section


GATE_SCOPE_LINES = (
    "# integration_test_command = ",
    "# gate_target_s = 300",
    "# gate_target_window = 10",
    '# gate_debt_role = "test"',
)


def _render(tmp_path, monkeypatch, workspace):
    """Write the orch.toml that `orch init` renders; the single-repo one without git probing."""
    path = tmp_path / "orch.toml"
    if workspace:
        _run_init(monkeypatch, tmp_path, workspace=True)
    else:
        tmpl = string.Template(
            resources.files("beads_orch").joinpath("templates", "orch.toml").read_text("utf-8")
        )
        path.write_text(
            tmpl.substitute(
                repo=toml_str("proj"), base_branch=toml_str("main"), test_command=toml_str("pytest")
            ),
            encoding="utf-8",
        )
    return path


@pytest.mark.parametrize("workspace", [False, True])
def test_templates_show_gate_scope_keys_commented(tmp_path, monkeypatch, workspace):
    path = _render(tmp_path, monkeypatch, workspace)
    text = path.read_text(encoding="utf-8")
    for line in GATE_SCOPE_LINES:
        assert line in text
    assert "# integration_test_command" in text
    Config().load(path)


@pytest.mark.parametrize("workspace", [False, True])
def test_templates_show_secret_examples_and_doctor_check(tmp_path, monkeypatch, workspace):
    path = _render(tmp_path, monkeypatch, workspace)
    cfg = Config().load(path)
    assert _check_secrets(Context(cfg, None, (), ())) == [("ok", "no secret references", "")]

    text = path.read_text(encoding="utf-8")
    ntfy_auth_line = '# ntfy_token = { secret = "ntfy-token" }   # optional ntfy access token'
    secrets_line = "# [secrets]"
    service_line = '# keyring_service = "beads-orch"   # keyring service name; default beads-orch'
    assert ntfy_auth_line in text
    assert secrets_line in text
    assert service_line in text
    text = text.replace(ntfy_auth_line, 'ntfy_token = { secret = "ntfy-token" }')
    text = text.replace("# [secrets]", "[secrets]")
    text = text.replace(service_line, 'keyring_service = "beads-orch"')
    path.write_text(text, encoding="utf-8")
    cfg = Config().load(path)
    assert cfg.notify["ntfy_token"] == {"secret": "ntfy-token"}
    assert cfg.keyring_service == "beads-orch"


@pytest.mark.parametrize("workspace", [False, True])
def test_templates_gate_scope_keys_load_uncommented(tmp_path, monkeypatch, workspace):
    path = _render(tmp_path, monkeypatch, workspace)
    text = path.read_text(encoding="utf-8")
    for line in GATE_SCOPE_LINES:
        text = text.replace(line, line[2:], 1)
    path.write_text(text, encoding="utf-8")
    cfg = Config()
    cfg.load(path)
    assert cfg.roles["test"]["kind"] == "work"


@pytest.mark.parametrize("workspace", [False, True])
def test_templates_notify_lines_load_uncommented(tmp_path, monkeypatch, workspace):
    path = _render(tmp_path, monkeypatch, workspace)
    text = path.read_text(encoding="utf-8")
    for line in ('# channels = ["ntfy"]', "# [notify.events.info]", "# enabled = false"):
        assert line in text
        text = text.replace(line, line[2:], 1)
    path.write_text(text, encoding="utf-8")
    cfg = Config().load(path)
    assert cfg.notify["channels"] == ["ntfy"]
    assert cfg.notify["events"] == {"info": {"enabled": False}}
