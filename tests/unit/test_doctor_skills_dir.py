"""The skills-dir doctor check detects stale workspace skill overrides."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from beads_orch import __version__
from beads_orch.adapters import skills
from beads_orch.app import doctor
from beads_orch.app.doctor import Context, Result


def _ctx(skills_dir):
    cfg = SimpleNamespace(skills_dir=skills_dir)
    return Context(cfg=cfg, config_error=None, repos=(), tools=())


def _bundled(name):
    return next(s for s in skills.bundled() if s.name == name).text


def _skill_file(skills_dir, name):
    (skills_dir / name).mkdir(parents=True)
    return skills_dir / name / "SKILL.md"


def test_req476_stale_override(tmp_path):
    _skill_file(tmp_path, "orch-operate").write_text(
        _bundled("orch-operate") + "\nEdited.\n", encoding="utf-8"
    )
    results = doctor._skills_dir(_ctx(tmp_path))
    assert len(results) == 1
    assert results[0].status == "warn"
    assert "orch-operate" in results[0].message
    assert __version__ in results[0].message
    assert "orch-operate" in results[0].hint


def test_req476_no_skills_dir():
    assert doctor._skills_dir(_ctx(None)) == [Result("ok", "no skills_dir")]


def test_req476_matching_override(tmp_path):
    _skill_file(tmp_path, "orch-operate").write_text(_bundled("orch-operate"), encoding="utf-8")
    _skill_file(tmp_path, "my-own").write_text("custom", encoding="utf-8")
    assert doctor._skills_dir(_ctx(tmp_path)) == [
        Result("ok", "1 overrides match the bundled skills")
    ]


def test_req476_fifo_override(tmp_path):
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO files are not supported on this platform")
    os.mkfifo(_skill_file(tmp_path, "orch-operate"))
    results = doctor._skills_dir(_ctx(tmp_path))
    assert [r.status for r in results] == ["warn"]
    assert "orch-operate" in results[0].message


def test_req476_check_registered_after_prompts_dir():
    names = [c.name for c in doctor._BUILTINS]
    check = doctor._BUILTINS[names.index("skills-dir")]
    assert names.index("skills-dir") == names.index("prompts-dir") + 1
    assert (check.scope, check.fn, check.needs_config, check.flag) == (
        "host",
        doctor._skills_dir,
        True,
        None,
    )
    assert check.doc == "skills_dir copies match the bundled skills."


def _installed_ctx(root):
    cfg = SimpleNamespace(skills_dir=None, root=root, repos={})
    return Context(cfg=cfg, config_error=None, repos=(), tools=())


def _install(base, target, edit=""):
    for s in skills.bundled():
        _skill_file(base / target / "skills", s.name).write_text(s.text + edit, encoding="utf-8")


@pytest.mark.parametrize("target", [".claude", ".agents"])
def test_skills_installed_ok_in_home_or_repo(tmp_path, monkeypatch, target):
    home = tmp_path / "home"
    root = tmp_path / "ws"
    home.mkdir()
    root.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    _install(home, target)
    assert [r.status for r in doctor._skills_installed(_installed_ctx(root))] == ["ok"]


@pytest.mark.parametrize("edit", [None, "\nEdited.\n"])
def test_skills_installed_warns_when_missing_or_stale(tmp_path, monkeypatch, edit):
    home = tmp_path / "home"
    root = tmp_path / "ws"
    home.mkdir()
    root.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    if edit:
        _install(root, ".claude", edit)
    results = doctor._skills_installed(_installed_ctx(root))
    assert [r.status for r in results] == ["warn"]
    assert "orch skills install --target claude --dir ~" in results[0].hint


@pytest.mark.parametrize(("installed_resolved", "status"), [(True, "ok"), (False, "warn")])
def test_skills_installed_compares_with_resolved_skills(
    tmp_path, monkeypatch, installed_resolved, status
):
    home = tmp_path / "home"
    root = tmp_path / "ws"
    home.mkdir()
    root.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    override = root / "skills"
    edited = _bundled("orch-operate") + "\nEdited.\n"
    _skill_file(override, "orch-operate").write_text(edited, encoding="utf-8")
    for s in skills.resolved(override)[0]:
        text = s.text if installed_resolved else _bundled(s.name)
        _skill_file(home / ".claude" / "skills", s.name).write_text(text, encoding="utf-8")
    cfg = SimpleNamespace(skills_dir=override, root=root, repos={})
    ctx = Context(cfg=cfg, config_error=None, repos=(), tools=())
    assert [r.status for r in doctor._skills_installed(ctx)] == [status]


def test_skills_installed_check_is_registered():
    checks = [c for c in doctor._BUILTINS if c.name == "skills-installed"]
    assert len(checks) == 1
    assert checks[0].scope == "host"
    assert checks[0].doc == "The bundled skills are installed for interactive agents."
