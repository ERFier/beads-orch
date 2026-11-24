"""The shared version parser of the doctor checks (ADR-0023 D4)."""

from __future__ import annotations

import os

import pytest

from beads_orch.adapters.beads.bd import missing_metadata_flags
from beads_orch.app.doctor import version_of


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("git version 2.45.1.windows.1", "2.45.1"),
        ("bd version 1.3.1 (c1c4b642a: x)", "1.3.1"),
        ("2.1.296 (Claude Code)", "2.1.296"),
        ("codex-cli 0.46.0", "0.46.0"),
        ("v1.2", "1.2"),
        ("no version here", None),
        ("", None),
        ("1.", None),
    ],
)
def test_version_of(text, want):
    assert version_of(text) == want


def test_version_of_cuts_to_60_characters():
    v = version_of("1.2.3-" + "a" * 100)
    assert v is not None
    assert len(v) <= 60


def test_orch_candidates_skip_empty_and_relative_entries():
    from beads_orch.app.doctor import _orch_candidates

    assert _orch_candidates(os.pathsep.join(["", ".", "rel/bin"])) == []


@pytest.mark.parametrize(
    "url",
    [
        "file:%5C%3F%3F%5CUNC%5Cattacker%5Cshare",
        "file:///%5C%5Cattacker%5Cshare",
        "file:///a|b|c",
    ],
)
def test_editable_text_windows_forms_are_text_only(monkeypatch, url):
    import nturl2path

    from beads_orch.app import doctor

    monkeypatch.setattr(doctor, "_NT", True)
    monkeypatch.setattr(doctor, "url2pathname", nturl2path.url2pathname)

    def boom(path):
        raise AssertionError(path)

    monkeypatch.setattr(os.path, "isdir", boom)
    assert doctor._editable_text(url) == f"an editable install of {url}"


def test_editable_text_windows_drive_path_is_checked(monkeypatch):
    import nturl2path

    from beads_orch.app import doctor

    monkeypatch.setattr(doctor, "_NT", True)
    monkeypatch.setattr(doctor, "url2pathname", nturl2path.url2pathname)
    monkeypatch.setattr(os.path, "isdir", lambda p: False)
    assert (
        doctor._editable_text("file:///C:/src/orch")
        == "an editable install of C:\\src\\orch (missing)"
    )


def test_help_word_regex_is_linear_on_blank_lines():
    import re

    from beads_orch.app.doctor import _HELP_WORD_RE
    from tests.linearity import assert_linear

    pattern = re.compile(_HELP_WORD_RE.format("auth"), re.MULTILINE)
    assert assert_linear(lambda t: pattern.search(t), lambda n: "\n" * n, 1024, 64 * 1024) is None
    assert re.search(_HELP_WORD_RE.format("auth"), "x\n  auth  y", re.MULTILINE)
    assert not re.search(_HELP_WORD_RE.format("auth"), "x\n\n\n  oauth", re.MULTILINE)


@pytest.mark.parametrize(
    ("v", "older"), [("0.9.9", True), ("1.0.0", False), ("1.3.1", False), ("1.0.0-rc1", False)]
)
def test_bd_dolt_min(v, older):
    from beads_orch.app.doctor import BD_DOLT_MIN, _version_tuple

    assert (_version_tuple(v) < BD_DOLT_MIN) is older


def test_req120_a_orch_exe_is_looked_up_only_on_windows(tmp_path, monkeypatch):
    """The candidate name follows the platform: `orch.exe` on Windows, `orch` elsewhere."""
    import types

    from beads_orch.app import doctor

    d = tmp_path / "bin"
    d.mkdir()
    (d / "orch.exe").write_text("MZ")
    (d / "orch.exe").chmod(0o755)
    # POSIX: orch.exe is never a candidate (patched, so a Windows host behaves the same)
    with monkeypatch.context() as m:
        m.setattr(
            doctor,
            "os",
            types.SimpleNamespace(
                name="posix", pathsep=os.pathsep, path=os.path, access=os.access, X_OK=os.X_OK
            ),
        )
        assert doctor._orch_candidates(str(d)) == []
    # Windows: only orch.exe is (a file is enough there, no X_OK test); plain `orch` is not
    (d / "orch").write_text("#!/bin/sh\n")
    (d / "orch").chmod(0o755)
    fake_os = types.SimpleNamespace(
        name="nt",
        pathsep=os.pathsep,
        path=os.path,
        access=lambda *a: False,
        X_OK=os.X_OK,
    )
    monkeypatch.setattr(doctor, "os", fake_os)
    assert doctor._orch_candidates(str(d)) == [d / "orch.exe"]
    (d / "orch.exe").unlink()
    assert doctor._orch_candidates(str(d)) == []


@pytest.mark.parametrize(
    ("command", "want"),
    [
        ("ruff check . && ruff format --check .", "ruff"),
        ("FOO=1 pytest -q", "pytest"),
        ("python -m pytest", "python"),
        ('a "b', None),
        ("$(x)", None),
        ("-x y", None),
        ("FOO=1", None),
        ("", None),
    ],
)
def test_first_program(command, want):
    from beads_orch.app.doctor import _first_program

    assert _first_program(command) == want


CREATE = "  -d <text>\n  --metadata <json object>\n"
UPDATE = "  --set-metadata <k=v>\n  --unset-metadata <k>\n  --title <text>\n"


@pytest.mark.parametrize(
    ("create", "update", "want"),
    [
        (CREATE, UPDATE, []),
        (CREATE.replace("--metadata", "--meta"), UPDATE, ["--metadata"]),
        (CREATE, UPDATE.replace("--set-metadata", "--set"), ["--set-metadata"]),
        (CREATE, UPDATE.replace("--unset-metadata", "--unset"), ["--unset-metadata"]),
        ("", "", ["--metadata", "--set-metadata", "--unset-metadata"]),
        # `--metadata` must not be matched inside `--set-metadata`
        ("--set-metadata", UPDATE, ["--metadata"]),
    ],
)
def test_missing_metadata_flags(create, update, want):
    assert missing_metadata_flags(create, update) == want


def test_req453_config_layer_lines(tmp_path, monkeypatch):
    from beads_orch.app import doctor
    from beads_orch.platform.config import Config

    monkeypatch.setenv("ORCH_USER_CONFIG", str(tmp_path / "user.toml"))
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "machine.toml"))
    path = tmp_path / "orch.toml"
    path.write_text('[workspace]\nsystem_repo = "app"\n[repos.app]\npath = "app"\n[roles]\n')
    cfg = Config().load(path)
    monkeypatch.setattr("beads_orch.app.doctor.all_dbs", lambda: ["app"])
    lines = doctor.run(doctor.make_context(cfg), only=["config-layers"])
    assert [(line.status, line.message) for line in lines] == [
        ("ok", "orch: catalog: loaded"),
        ("ok", "team: not configured: absent"),
        ("ok", f"user: {tmp_path / 'user.toml'}: absent"),
        ("ok", f"machine: {tmp_path / 'machine.toml'}: absent"),
        ("ok", f"workspace: {path}: loaded"),
    ]


def test_req453_unresolved_team_pin():
    from beads_orch.app import doctor

    error = "team.rev: commit 0123456789ab is missing"
    [line] = doctor.run(doctor.make_context(None, error), only=["config-layers"])
    assert line.status == "fail"
    assert line.message == f"team: {error}"


def test_req453_config_layers_contains_exceptions():
    from beads_orch.app import doctor

    class BrokenConfig:
        @property
        def layers(self):
            raise ValueError("broken metadata")

    ctx = doctor.Context(BrokenConfig(), None, (), ())
    assert doctor._config_layers(ctx) == [
        doctor.Result("fail", "check raised ValueError: broken metadata")
    ]


def _bd_check_with_help(monkeypatch, create, update):
    from beads_orch.app import doctor

    def probe(argv, extra_env=None, unset=()):
        if argv == ["bd", "version"]:
            return 0, "bd version 1.3.1 (c1c4b642a: x)", ""
        if argv == ["bd", "create", "--help"]:
            return 0, create, ""
        if argv == ["bd", "update", "--help"]:
            return 0, update, ""
        raise AssertionError(argv)

    monkeypatch.setattr(doctor, "_probe", probe)
    return doctor._bd(None)


@pytest.mark.parametrize(
    ("create", "update", "flag"),
    [
        (CREATE.replace("  --metadata <json object>\n", ""), UPDATE, "--metadata"),
        (CREATE, UPDATE.replace("  --set-metadata <k=v>\n", ""), "--set-metadata"),
        (CREATE, UPDATE.replace("  --unset-metadata <k>\n", ""), "--unset-metadata"),
    ],
)
def test_req420_missing_flag_fails(monkeypatch, create, update, flag):
    (r,) = _bd_check_with_help(monkeypatch, create, update + "  --claim\n")
    assert r.status == "fail"
    assert r.message == f"bd lacks {flag}; orch cannot set gate commands"


def test_req420_missing_claim_keeps_the_old_message(monkeypatch):
    (r,) = _bd_check_with_help(monkeypatch, CREATE, UPDATE)
    assert (r.status, r.message) == ("fail", "bd lacks --claim")


def test_req420_all_flags_present_is_ok(monkeypatch):
    (r,) = _bd_check_with_help(monkeypatch, CREATE, UPDATE + "  --claim\n")
    assert (r.status, r.message) == ("ok", "bd 1.3.1 (Dolt-based)")
