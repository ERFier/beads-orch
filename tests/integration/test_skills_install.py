from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from beads_orch import skills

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
