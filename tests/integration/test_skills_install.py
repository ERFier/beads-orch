from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch.adapters import skills

pytestmark = pytest.mark.component("runner")

NAMES = [s.name for s in skills.bundled()]


def orch(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "skills", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def path(root: Path, tool: str, name: str) -> Path:
    return root / f".{tool}" / "skills" / name / "SKILL.md"


def test_req474_list_without_config(tmp_path):
    r = orch(tmp_path, "list")
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert len(lines) == 5
    assert all(n in ln and "bundled" in ln for n, ln in zip(NAMES, lines, strict=True))


def test_req475_fresh_install(tmp_path):
    r = orch(tmp_path, "install")
    assert r.returncode == 0, r.stderr
    for tool in ("claude", "agents"):
        for n in NAMES:
            assert path(tmp_path, tool, n).is_file()
    assert r.stdout.count("written") == 10
    assert not (tmp_path / ".git").exists()


def test_req475_second_run(tmp_path):
    orch(tmp_path, "install")
    r = orch(tmp_path, "install")
    assert r.returncode == 0 and r.stdout.count("unchanged") == 10


def test_req475_edited_copy_kept(tmp_path):
    orch(tmp_path, "install")
    f = path(tmp_path, "claude", NAMES[0])
    f.write_text("mine", encoding="utf-8")
    r = orch(tmp_path, "install")
    assert r.returncode == 1 and "differs" in r.stdout
    assert f.read_text(encoding="utf-8") == "mine"


def test_req475_forced_install(tmp_path):
    orch(tmp_path, "install")
    f = path(tmp_path, "claude", NAMES[0])
    f.write_text("mine", encoding="utf-8")
    r = orch(tmp_path, "install", "--force")
    assert r.returncode == 0
    assert f.read_text(encoding="utf-8") == skills.bundled()[0].text


def test_req475_one_target(tmp_path):
    r = orch(tmp_path, "install", "--target", "agents", "--dir", str(tmp_path / "d"))
    assert r.returncode == 0
    assert (tmp_path / "d" / ".agents" / "skills").is_dir()
    assert not (tmp_path / "d" / ".claude").exists()


def test_req475_check_reports_stale_copies(tmp_path):
    r = orch(tmp_path, "install", "--check")
    assert r.returncode == 1 and r.stdout.count("missing") == 10
    assert not (tmp_path / ".claude").exists()
    orch(tmp_path, "install")
    assert orch(tmp_path, "install", "--check").returncode == 0
    f = path(tmp_path, "agents", NAMES[1])
    f.write_text("old", encoding="utf-8")
    r = orch(tmp_path, "install", "--check")
    assert r.returncode == 1 and "differs" in r.stdout
    assert f.read_text(encoding="utf-8") == "old"


def test_req475_other_skills_untouched(tmp_path):
    other = path(tmp_path, "claude", "beads")
    other.parent.mkdir(parents=True)
    other.write_text("beads skill", encoding="utf-8")
    orch(tmp_path, "install")
    assert other.read_text(encoding="utf-8") == "beads skill"


def test_req475_check_on_empty_dir_lists_all_missing(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    r = orch(d, "install", "--check")
    assert r.returncode == 1
    lines = r.stdout.splitlines()
    assert len(lines) == 10 and all(ln.startswith("missing") for ln in lines)
    assert list(d.iterdir()) == []


def _symlinked(tmp_path: Path) -> tuple[Path, Path, Path]:
    d = tmp_path / "d"
    outside = tmp_path / "outside.md"
    outside.write_text("outside", encoding="utf-8")
    link = path(d, "claude", NAMES[0])
    link.parent.mkdir(parents=True)
    link.symlink_to(outside)
    return d, link, outside


def test_req475_symlink_not_followed_without_force(tmp_path):
    d, link, outside = _symlinked(tmp_path)
    r = orch(d, "install")
    assert r.returncode == 1 and "differs" in r.stdout
    assert link.is_symlink() and outside.read_text(encoding="utf-8") == "outside"


def test_req475_force_replaces_symlink_not_target(tmp_path):
    d, link, outside = _symlinked(tmp_path)
    r = orch(d, "install", "--force")
    assert r.returncode == 0, r.stdout
    assert not link.is_symlink()
    assert link.read_text(encoding="utf-8") == skills.bundled()[0].text
    assert outside.read_text(encoding="utf-8") == "outside"


def test_req476_broken_orch_toml_still_lists_bundled(tmp_path):
    (tmp_path / "orch.toml").write_text("[workspace\nbroken = \n", encoding="utf-8")
    r = orch(tmp_path, "list")
    assert r.returncode == 0, r.stderr
    assert len(r.stdout.splitlines()) == 5
    assert "orch skills:" in r.stderr and "bundled" in r.stderr
