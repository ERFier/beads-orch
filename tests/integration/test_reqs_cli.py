"""`orch reqs` as processes on the checkout of a workspace repo (ADR-0177, REQ-755..757)."""

from __future__ import annotations

import subprocess
import sys

import pytest

from beads_orch.core import itemdocs
from beads_orch.core.itemdocs import REQ, Item
from beads_orch.platform.util import git

pytestmark = pytest.mark.component("runner")

SINGLE = (
    "# Security requirements\n\n## Requirement index\n\nIntro.\n\n"
    "| ID | class | where |\n|---|---|---|\n| REQ-7 | obsolete | gone: no longer needed |\n\n"
    "| ID | Requirement | Security test case | Blocks release |\n|---|---|---|---|\n"
    "| **REQ-49** (the title) | MUST do it. | Offline: (a) one; (b) two | Yes |\n\n"
)


def orch(ws, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "reqs", *args, "--repo", "csaf-toolkit"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def sec_of(ws):
    sec = ws.root / "csaf-toolkit" / "docs" / "security"
    sec.mkdir(parents=True, exist_ok=True)
    (sec / "risk-register.md").write_text("| **R-1** | a risk (REQ-49) |\n")
    return sec


def new_item(n: int) -> str:
    headers = (("Class", "security"), ("Risks", "R-1"), ("Blocks release", "yes"))
    return itemdocs.render_item(REQ, Item(f"REQ-{n}", f"T{n}", headers, "MUST.", (("a", "One."),)))


def test_req757_split_then_check_passes(workspace):
    ws = workspace()
    sec = sec_of(ws)
    (sec / "security-requirements.md").write_text(SINGLE)
    done = orch(ws, "split")
    assert done.returncode == 0, done.stderr
    assert (sec / "requirements" / "REQ-49.md").is_file()
    checked = orch(ws, "index", "--check")
    assert checked.returncode == 0, checked.stderr


def test_req755_lines_added_on_two_branches_merge_cleanly(workspace):
    ws = workspace()
    repo = ws.root / "csaf-toolkit"
    sec = sec_of(ws)
    (sec / "security-requirements.md").write_text(SINGLE)
    assert orch(ws, "split").returncode == 0
    (sec / ".gitattributes").write_text("requirements/README.md merge=union\n")
    for key, value in (("user.email", "t@example.com"), ("user.name", "T")):
        git("config", key, value, cwd=repo)
    git("config", "commit.gpgsign", "false", cwd=repo)
    git("add", "-A", cwd=repo)
    git("commit", "-q", "-m", "split", cwd=repo)
    base = git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo).stdout.strip()
    for n in (100, 101):
        git("checkout", "-q", "-b", f"add-{n}", base, cwd=repo)
        (sec / "requirements" / f"REQ-{n}.md").write_text(new_item(n))
        assert orch(ws, "index", "--write").returncode == 0
        git("add", "-A", cwd=repo)
        git("commit", "-q", "-m", f"add {n}", cwd=repo)
    merged = git("merge", "--no-edit", "add-100", cwd=repo, check=False)
    assert merged.returncode == 0, merged.stdout + merged.stderr
    checked = orch(ws, "index", "--check")
    assert checked.returncode == 0, checked.stderr
    assert {"REQ-100", "REQ-101"} <= {p.stem for p in (sec / "requirements").glob("REQ-*.md")}


def test_req755_ids_in_the_folder_are_reserved(workspace):
    ws = workspace()
    repo = ws.root / "csaf-toolkit"
    sec = sec_of(ws)
    (sec / "requirements").mkdir()
    (sec / "requirements" / "REQ-120.md").write_text(new_item(120))
    for key, value in (("user.email", "t@example.com"), ("user.name", "T")):
        git("config", key, value, cwd=repo)
    git("config", "commit.gpgsign", "false", cwd=repo)
    git("add", "-A", cwd=repo)
    git("commit", "-q", "-m", "req", cwd=repo)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "ids", "REQ-", "--repo", "csaf-toolkit"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout == "REQ-121\n"


def test_req756_lookup_works_outside_a_workspace(tmp_path):
    sec = tmp_path / "sec"
    sec.mkdir()
    (sec / "security-requirements.md").write_text(SINGLE)
    out = tmp_path / "elsewhere"
    out.mkdir()
    for action in (("list",), ("show", "REQ-49"), ("index", "--check"), ("split",)):
        r = subprocess.run(
            [sys.executable, "-m", "beads_orch", "reqs", action[0], "--dir", str(sec), *action[1:]],
            cwd=out,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert "No orch.toml" not in r.stderr, (action, r.stderr)
    assert (sec / "requirements" / "REQ-49.md").is_file()
