"""Tests for orch init and orch init --workspace."""

from __future__ import annotations

import json
import string
import tomllib
from importlib import resources

import pytest

from beads_orch.app.cli.setup import detect_gate, toml_str
from beads_orch.app.doctor import Context, _check_secrets
from beads_orch.platform.config import Config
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
        comments = "\n".join(line for line in text.splitlines() if line.strip().startswith("#"))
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
            ("", False),
        ),
        (
            {"package.json": '{"scripts": {"test": "vitest run"}}'},
            ("npm test", True),
        ),
        (
            {
                "package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}'
            },
            ("", False),
        ),
        (
            {"package.json": "not json"},
            ("", False),
        ),
        (
            {"go.mod": "module example\n"},
            ("go test ./...", True),
        ),
        ({"Cargo.toml": ""}, ("cargo test", True)),
        ({"pom.xml": ""}, ("mvn -B test", True)),
        ({"build.gradle.kts": "", "gradlew": ""}, ("./gradlew test", True)),
        ({"build.gradle": ""}, ("gradle test", True)),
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


def test_detect_gate_ignores_oversized_package_json(tmp_path):
    (tmp_path / "package.json").write_text(
        '{"scripts":{"test":"vitest run"},"padding":"' + "x" * 1_048_576 + '"}',
        encoding="utf-8",
    )
    assert detect_gate(tmp_path) == ("", False)


def test_req379_hint_after_detection(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("beads_orch.app.cli.setup.detect_base_branch", lambda cwd: ("main", True))
    (tmp_path / "go.mod").write_text("module example\n", encoding="utf-8")
    _run_init(monkeypatch, tmp_path)
    output = capsys.readouterr().out
    assert "ORCH_GATE_REPORT" in output
    assert "Gates in other languages" in output

    no_marker = tmp_path / "empty"
    no_marker.mkdir()
    _run_init(monkeypatch, no_marker)
    output = capsys.readouterr().out
    assert "Hint: set test_command in orch.toml." in output
    assert "ORCH_GATE_REPORT" not in output


def test_req379_pointer_in_written_file(tmp_path, monkeypatch):
    monkeypatch.setattr("beads_orch.app.cli.setup.detect_base_branch", lambda cwd: ("main", True))
    _run_init(monkeypatch, tmp_path)
    Config().load(tmp_path / "orch.toml")
    comments = [
        line
        for line in (tmp_path / "orch.toml").read_text(encoding="utf-8").splitlines()
        if line.lstrip().startswith("#")
    ]
    comment_text = "\n".join(comments)
    assert "ORCH_GATE_REPORT" in comment_text
    assert "Gates in other languages" in comment_text


def test_detected_package_json_is_written_as_data(tmp_path, monkeypatch):
    monkeypatch.setattr("beads_orch.app.cli.setup.detect_base_branch", lambda cwd: ("main", True))
    (tmp_path / "package.json").write_text(
        '{"scripts": {"test": "jest; touch pwned"}}', encoding="utf-8"
    )
    _run_init(monkeypatch, tmp_path)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert 'test_command     = "npm test"' in text
    assert "pwned" not in text
    assert "jest" not in text


def test_package_json_without_test_script_writes_empty_gate(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("beads_orch.app.cli.setup.detect_base_branch", lambda cwd: ("main", True))
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    _run_init(monkeypatch, tmp_path)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert 'test_command     = ""' in text
    assert "Hint: set test_command in orch.toml." in capsys.readouterr().out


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


# ---------------------------------------------------------------- package.json hostile inputs (REQ-379)


def _hostile_package_json(tmp_path, kind):
    """Create package.json in tmp_path for a hostile case; return the expected detect_gate result."""
    path = tmp_path / "package.json"
    none = ("", False)
    npm = ("npm test", True)
    if kind == "directory":
        path.mkdir()
        return none
    if kind == "symlink_to_big_file":
        big = tmp_path / "big.json"
        big.write_text(
            '{"scripts":{"test":"SCRIPTMARK"},"pad":"' + "x" * 1_048_576 + '"}', encoding="utf-8"
        )
        path.symlink_to(big)
        return none
    if kind == "dangling_symlink":
        path.symlink_to(tmp_path / "missing.json")
        return none
    if kind == "invalid_utf8":
        path.write_bytes(b'{"scripts":{"test":"SCRIPTMARK\xff\xfe"}}')
        return none
    if kind == "deep_nesting":
        path.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
        return none
    if kind == "top_level_array":
        path.write_text('[{"scripts":{"test":"SCRIPTMARK"}}]', encoding="utf-8")
        return none
    if kind == "scripts_list":
        path.write_text('{"scripts":["SCRIPTMARK"]}', encoding="utf-8")
        return none
    if kind == "test_number":
        path.write_text('{"scripts":{"test":42}}', encoding="utf-8")
        return none
    if kind == "test_empty":
        path.write_text('{"scripts":{"test":""}}', encoding="utf-8")
        return none
    if kind == "test_whitespace":
        path.write_text('{"scripts":{"test":" \\t\\n "}}', encoding="utf-8")
        return none
    payloads = {
        "newline": "SCRIPTMARK\nrm -rf /",
        "quotes": "SCRIPTMARK \"x\" 'y'",
        "subst": "SCRIPTMARK $(touch pwned)",
        "backticks": "SCRIPTMARK `touch pwned`",
        "triple": 'SCRIPTMARK """\nmalicious = "injected"\n"""',
    }
    path.write_text(json.dumps({"scripts": {"test": payloads[kind]}}), encoding="utf-8")
    return npm


_HOSTILE_KINDS = [
    "directory",
    "symlink_to_big_file",
    "dangling_symlink",
    "invalid_utf8",
    "deep_nesting",
    "top_level_array",
    "scripts_list",
    "test_number",
    "test_empty",
    "test_whitespace",
    "newline",
    "quotes",
    "subst",
    "backticks",
    "triple",
]


@pytest.mark.parametrize("kind", _HOSTILE_KINDS)
def test_req379_hostile_package_json_is_data(tmp_path, monkeypatch, kind):
    monkeypatch.setattr("beads_orch.app.cli.setup.detect_base_branch", lambda cwd: ("main", True))
    expected = _hostile_package_json(tmp_path, kind)
    assert detect_gate(tmp_path) == expected
    _run_init(monkeypatch, tmp_path)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    tomllib.loads(text)
    Config().load(tmp_path / "orch.toml")
    assert f'test_command     = "{expected[0]}"' in text
    for fragment in ("SCRIPTMARK", "pwned", "rm -rf", "injected", "touch"):
        assert fragment not in text


# ---------------------------------------------------------------- marker precedence


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["go.mod", "Cargo.toml"], "go test ./..."),
        (["Cargo.toml", "pom.xml"], "cargo test"),
        (["pom.xml", "build.gradle"], "mvn -B test"),
        (["build.gradle", "pyproject.toml"], "gradle test"),
        (["build.gradle.kts", "gradlew", "pyproject.toml"], "./gradlew test"),
    ],
)
def test_detect_gate_marker_precedence(tmp_path, files, expected):
    for name in files:
        (tmp_path / name).write_text("", encoding="utf-8")
    assert detect_gate(tmp_path) == (expected, True)


def test_detect_gate_gradlew_alone_is_no_gradle_rule(tmp_path):
    (tmp_path / "gradlew").write_text("", encoding="utf-8")
    assert detect_gate(tmp_path) == ("", False)
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    assert detect_gate(tmp_path) == ("pytest", True)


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
def test_templates_show_standalone_gate_keys_commented(tmp_path, monkeypatch, workspace):
    """Both base-gate keys (ADR-0175) are listed, commented, next to integration_test_command."""
    path = _render(tmp_path, monkeypatch, workspace)
    lines = path.read_text(encoding="utf-8").splitlines()
    key = "# integration_test_command = "
    anchor = next(i for i, line in enumerate(lines) if line.startswith(key))
    assert lines[anchor + 1].startswith("# standalone_test_command = ")
    assert lines[anchor + 2].startswith("# base_gate_every = 10")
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


def test_req480_agent_programs(tmp_path, monkeypatch):
    import subprocess

    from beads_orch.app.cli import setup
    from beads_orch.platform import util

    def no_process(*a, **k):
        raise AssertionError("process started")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    monkeypatch.setattr(
        util, "program_path", lambda p: "/usr/bin/claude" if p == "claude" else None
    )
    monkeypatch.setattr(setup, "detect_base_branch", lambda cwd: ("main", False))
    inv = setup.detect_inventory(tmp_path)
    assert inv["agent_programs"] == {"claude": True, "codex": False}


def test_req480_nothing_detected(tmp_path, monkeypatch):
    from beads_orch.app.cli import setup

    monkeypatch.setattr(setup, "detect_base_branch", lambda cwd: ("main", False))
    inv = setup.detect_inventory(tmp_path)
    assert inv["test_command"] == {"value": "", "detected": False}
    assert inv["spec_formats"] == []
    assert inv["decision_sources"] == []
    assert inv["beads"] is False


def _inventory(tmp_path, monkeypatch):
    from beads_orch.app.cli import setup

    monkeypatch.setattr(setup, "detect_base_branch", lambda cwd: ("main", False))
    return setup.detect_inventory(tmp_path)


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"\xff\xfe\x00",
        b"[1, 2]",
        b'{"scripts": {"test": "x"}, "pad": "' + b"a" * (1_048_576 + 10) + b'"}',
        b"[" * 100000,
    ],
    ids=["invalid", "not-utf8", "not-object", "over-1-MiB", "deeply-nested"],
)
def test_req480_hostile_package_json(tmp_path, monkeypatch, content):
    (tmp_path / "package.json").write_bytes(content)
    inv = _inventory(tmp_path, monkeypatch)
    assert inv["test_command"] == {"value": "", "detected": False}


def test_req480_valid_package_json_is_detected(tmp_path, monkeypatch):
    (tmp_path / "package.json").write_text('{"scripts": {"test": "jest"}}', encoding="utf-8")
    inv = _inventory(tmp_path, monkeypatch)
    assert inv["test_command"] == {"value": "npm test", "detected": True}


def test_req480_symlink_and_fifo_reported_by_path_only(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("SECRET", encoding="utf-8")
    cwd = tmp_path / "proj"
    (cwd / "docs").mkdir(parents=True)
    (cwd / "docs" / "adr").symlink_to(outside, target_is_directory=True)
    os.mkfifo(cwd / "DECISIONS.md")

    def no_read(*a, **k):
        raise AssertionError("content read")

    for name in ("read_text", "read_bytes", "open", "iterdir"):
        monkeypatch.setattr(Path, name, no_read)
    inv = _inventory(cwd, monkeypatch)
    assert inv["decision_sources"] == ["docs/adr", "DECISIONS.md"]
    assert "SECRET" not in json.dumps(inv)


def test_req480_non_ascii_directory_names_are_valid_json(tmp_path, monkeypatch):
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "specs" / "äöü-日本語").mkdir(parents=True)
    (tmp_path / "specs" / "äöü-日本語" / "spec.md").write_text("x", encoding="utf-8")
    inv = _inventory(tmp_path, monkeypatch)
    raw = json.dumps(inv, indent=2).encode("utf-8")
    assert json.loads(raw.decode("utf-8")) == inv
    assert inv["spec_formats"] == ["speckit"]
