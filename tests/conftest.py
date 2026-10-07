"""A throw-away workspace: three git repos, fake `bd` and a fake agent on PATH."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from distlib.scripts import ScriptMaker

FAKES = Path(__file__).parent / "fakes"

CONFIG = """
[workspace]
root = ".."
system_repo = "sys"

[general]
max_attempts = 2
max_review_rounds = 2
timeout_s = 60
poll_s = 1
security_review_role = "security-review"
[general.branch_prefixes]
feature = "feature"
task = "feature"
bug = "fix"
chore = "chore"
docs = "docs"

[plugins]
modules = []
files = {plugin_files}

[repos.sys]
path = "sys"
level = "system"
base_branch = "main"
require_approval = false
adr_dir = "adr"
security_dir = "security"
contracts_file = "contracts.md"
decisions_file = "decisions.md"

[repos.csaf-toolkit]
path = "csaf-toolkit"
base_branch = "develop"
require_approval = true
test_command = "true"
adr_dir = "docs/adr"
security_dir = "docs/security"
decisions_file = "docs/decisions.md"
changelog_dir = "changelog.d"
role_notes_dir = "docs/agents"

[repos.csaf-pipeline]
path = "csaf-pipeline"
base_branch = "develop"
require_approval = true
test_command = "true"

[tools.fake]
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Fake Model <fake@example.invalid>"

[tools.qwen]
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Qwen3.8 27B <noreply@localhost>"
"""

ROLES = {
    "system-plan": ("system", "plan", "system-planner.md", {}),
    "system-arch": (
        "system",
        "work",
        "system-architect.md",
        {"reference": "all", "run_tests": False, "review_role": ""},
    ),
    "system-security-arch": (
        "system",
        "work",
        "system-security-architect.md",
        {"reference": "all", "run_tests": False, "review_role": ""},
    ),
    "delegate": ("system", "delegate", None, {}),
    "answer-system": ("system", "answer", "answerer.md", {}),
    "plan": ("repo", "plan", "planner.md", {}),
    "replan": ("repo", "replan", "replanner.md", {}),
    "arch": ("repo", "work", "architect.md", {"reference": "all", "review_role": ""}),
    "security-arch": (
        "repo",
        "work",
        "security-architect.md",
        {"reference": "all", "review_role": ""},
    ),
    "impl-simple": (
        "repo",
        "work",
        "worker.md",
        {"review_role": "review", "escalate_to": "impl-complex", "tool": "qwen"},
    ),
    "impl-complex": (
        "repo",
        "work",
        "worker.md",
        {"review_role": "review-opus", "escalate_to": "replan"},
    ),
    "test": ("repo", "work", "tester.md", {"review_role": "review-opus", "escalate_to": ""}),
    "review": ("repo", "review", "reviewer.md", {}),
    "review-opus": ("repo", "review", "reviewer.md", {}),
    "security-review": ("repo", "review", "security-review.md", {}),
    "answer-opus": ("repo", "answer", "answerer.md", {}),
    "spec-archive": ("repo", "openspec-archive", None, {}),
    "system-spec-archive": ("system", "openspec-archive", None, {}),
}


def roles_toml(extra_roles=""):
    out = []
    for name, (level, kind, prompt, opts) in ROLES.items():
        out.append(
            f'[roles.{name}]\nlevel = "{level}"\nkind = "{kind}"\ntool = "{opts.get("tool", "fake")}"'
        )
        if prompt:
            out.append(f'prompt = "{prompt}"')
        for k, v in opts.items():
            if k == "tool":
                continue
            out.append(
                f"{k} = {str(v).lower() if isinstance(v, bool) else repr(v).replace(chr(39), chr(34))}"
            )
        out.append("")
    return "\n".join(out) + extra_roles


def install_fakes(bin_dir: Path) -> None:
    """Put the fakes on PATH as commands that run with this interpreter.

    The code under test starts `bd`, `openspec` and the agent by name without a shell. On
    POSIX the fakes are copied with their shebang pointed at sys.executable; on Windows,
    which cannot start an extensionless script, each one is wrapped in an .exe launcher.
    """
    maker = ScriptMaker(str(FAKES), str(bin_dir), add_launchers=True)
    maker.executable = sys.executable
    maker.variants = {""}
    for f in FAKES.iterdir():
        if f.is_file():  # tests/fakes/ also holds the Go fake's source directory
            maker.make(f.name)


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


class Workspace:
    def __init__(self, root: Path):
        self.root = root
        self.sys = root / "sys"

    def orch(self, *args, check=True):
        r = subprocess.run(
            [sys.executable, "-m", "beads_orch", *args],
            cwd=self.sys,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if check and r.returncode:
            raise AssertionError(f"orch {args} failed:\n{r.stdout}\n{r.stderr}")
        return r.stdout + r.stderr

    def bd(self, repo, *args):
        import json
        import os

        env = os.environ | {"BEADS_DIR": str(self.root / repo / ".beads")}
        r = subprocess.run(
            ["bd", *args, "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=True,
        )
        return json.loads(r.stdout) if r.stdout.strip().startswith(("[", "{")) else r.stdout

    def issues(self, repo):
        import json

        f = self.root / repo / ".beads" / "db.json"
        return json.loads(f.read_text(encoding="utf-8"))["i"] if f.exists() else {}

    def open_ids(self, repo):
        return [i for i, x in self.issues(repo).items() if x["status"] != "closed"]

    def approve_all(self):
        out = self.orch("pending")
        ids = [line.split()[0] for line in out.splitlines() if "(" in line and ":" in line]
        if ids:
            self.orch("approve", *ids)
        return ids

    def cycle(self, rounds=5):
        for _ in range(rounds):
            self.orch("run", "--once")
            if not self.approve_all():
                break


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    def make(plugin_files=(), extra_roles=""):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        install_fakes(bin_dir)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.delenv("ORCH_CONFIG", raising=False)
        ws = tmp_path / "ws"
        for name, base in [
            ("sys", "main"),
            ("csaf-toolkit", "develop"),
            ("csaf-pipeline", "develop"),
        ]:
            d = ws / name
            d.mkdir(parents=True)
            git("init", "-q", "-b", "main", cwd=d)
            git("config", "user.email", "t@example.invalid", cwd=d)
            git("config", "user.name", "Test", cwd=d)
            (d / "README").write_text("init\n")
            git("add", ".", cwd=d)
            git("commit", "-qm", "Initial commit", cwd=d)
            if base != "main":
                git("switch", "-qc", base, cwd=d)
        files = "[" + ", ".join(f'"{f}"' for f in plugin_files) + "]"
        (ws / "sys" / "orch.toml").write_text(
            CONFIG.replace("{plugin_files}", files) + roles_toml(extra_roles)
        )
        (ws / "sys" / ".gitignore").write_text(".orchestra/\n.beads/\n")
        git("add", ".", cwd=ws / "sys")
        git("commit", "-qm", "Add orch config", cwd=ws / "sys")
        return Workspace(ws)

    return make
