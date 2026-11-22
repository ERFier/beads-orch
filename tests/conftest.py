"""A throw-away workspace: three git repos, fake `bd` and a fake agent on PATH."""

from __future__ import annotations

import collections
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from distlib.scripts import ScriptMaker

pytest_plugins = ["pytester"]

TESTS = Path(__file__).resolve().parent
TIERS = ("unit", "integration", "e2e")
FAKES = Path(__file__).parent / "fakes"
FAKES_BIN = FAKES / "bin"
SRC = Path(__file__).resolve().parents[1] / "src"

# Seconds to wait on a process that is expected to finish or exit. It exists to fail on a hang,
# not to time the work, so it is far above what a loaded machine (12 workers) needs.
PROC_DEADLINE = 60

# Default deadline of `Workspace.orch`, which exists to fail a hung e2e test instead of hanging the
# test session and the merge gate. A single orch command (approve, pending, status, ...) takes
# seconds; `run` is a loop pass that runs the fake agents and the gate, so it gets far more. The
# slowest whole e2e tests need about 70 s for dozens of passes. Override per call with `timeout=`.
ORCH_DEADLINE = 120
ORCH_RUN_DEADLINE = 900


def _pinned_pythonpath(existing: str | None, cwd: str) -> str:
    """Return PYTHONPATH with this checkout's src first (test-harness spec, gate-correctness)."""
    rest = [
        os.path.abspath(os.path.join(cwd, entry))
        for entry in (existing or "").split(os.pathsep)
        if entry
    ]
    return os.pathsep.join([str(SRC), *rest])


@pytest.fixture
def safe_argcomplete_debug_stream(monkeypatch):
    """Keep in-process argcomplete calls from taking ownership of pytest's fd 9."""
    argcomplete = pytest.importorskip("argcomplete")
    monkeypatch.setattr(
        argcomplete.CompletionFinder,
        "_init_debug_stream",
        lambda self: setattr(argcomplete.io, "debug_stream", sys.stderr),
    )


# Flow tests start `python -m beads_orch` from a temp workspace, where a relative PYTHONPATH
# does not exist and an editable install of another checkout would win.
os.environ["PYTHONPATH"] = _pinned_pythonpath(os.environ.get("PYTHONPATH"), os.getcwd())


QUIET_GIT_CONFIG = (("maintenance.auto", "false"), ("gc.auto", "0"))


def _quiet_git_environ(env: dict[str, str]) -> dict[str, str]:
    """Return env with GIT_CONFIG_COUNT/KEY_n/VALUE_n extended to switch off background git work.

    Git >= 2.47 detaches `maintenance run --auto` after commits; it holds .git/objects/maintenance.lock
    and adds load while a test snapshots or times a repo. Existing GIT_CONFIG_* entries are kept and the
    settings are appended once (worker processes inherit what the main process already set).
    """
    try:
        count = int(env.get("GIT_CONFIG_COUNT", "0"))
    except ValueError:
        count = 0
    present = {
        env.get(f"GIT_CONFIG_KEY_{i}"): env.get(f"GIT_CONFIG_VALUE_{i}") for i in range(count)
    }
    out = {}
    for key, value in QUIET_GIT_CONFIG:
        if present.get(key) == value:
            continue
        out[f"GIT_CONFIG_KEY_{count}"] = key
        out[f"GIT_CONFIG_VALUE_{count}"] = value
        count += 1
    out["GIT_CONFIG_COUNT"] = str(count)
    return out


# Every git call of the suite and every orch process it starts inherits this environment.
os.environ.update(_quiet_git_environ(dict(os.environ)))

# Keep the operator's personal orch config out of the suite: ~/.config/orch/user.toml (since v0.47.0
# it holds [notify] with ntfy_url = { secret = "ntfy-url" }) leaked into tests through
# layers.user_path and schedule.settings_path. An empty, suite-owned XDG_CONFIG_HOME makes the
# per-user lookup find nothing; HOME stays unchanged (the gate venv lives under ~/.venvs). Tests that
# set XDG_CONFIG_HOME, ORCH_USER_CONFIG or ORCH_MACHINE_CONFIG via monkeypatch keep working.
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="orch-test-xdg-")
for _name in ("ORCH_USER_CONFIG", "ORCH_MACHINE_CONFIG", "APPDATA"):
    os.environ.pop(_name, None)

# The fake agent's session store (tests/fakes/agent); set per session by `_fake_session_store`.
FAKE_SESSIONS = "ORCH_TEST_FAKE_SESSIONS"


@pytest.fixture(autouse=True, scope="session")
def _fake_session_store(tmp_path_factory):
    """Keep the fake agent's sessions in this session's basetemp, never in the system temp dir.

    Every orch process and fake agent the suite starts inherits the variable; pytest removes
    the basetemp with its old runs (beads-orch-12f6).
    """
    old = os.environ.get(FAKE_SESSIONS)
    store = tmp_path_factory.mktemp("fake-sessions")
    os.environ[FAKE_SESSIONS] = str(store)
    yield store
    if old is None:
        os.environ.pop(FAKE_SESSIONS, None)
    else:
        os.environ[FAKE_SESSIONS] = old


def _manifest_binary_hashes(manifest: Path) -> dict[str, str] | None:
    """Return {relpath: sha256} from the 'binary <relpath> <sha256>' lines of SOURCE.sha256, or None if the manifest is unreadable."""
    try:
        text = manifest.read_text(encoding="utf-8")
    except OSError:
        return None
    result = {}
    for line in text.splitlines():
        tokens = line.split()
        if len(tokens) == 3 and tokens[0] == "binary":
            result[tokens[1]] = tokens[2]
    return result


def _verify_native_bd(binary: Path, rel_name: str, manifest: Path) -> bool:
    """True iff `binary`'s SHA-256 equals the per-binary hash recorded for `rel_name` in `manifest`. Fails closed (returns False) on an unreadable manifest, a missing entry for `rel_name`, or a hash mismatch."""
    hashes = _manifest_binary_hashes(manifest)
    if hashes is None:
        return False
    recorded = hashes.get(rel_name)
    if recorded is None:
        return False
    try:
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    except OSError:
        return False
    return digest == recorded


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

[repos.csaf-toolkit]
path = "csaf-toolkit"
base_branch = "develop"
require_approval = true
test_command = "true"
adr_dir = "docs/adr"
security_dir = "docs/security"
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

SINGLE_CONFIG = (
    CONFIG.split("[repos.sys]")[0].replace('system_repo = "sys"', 'system_repo = "app"')
    + """[repos.app]
path = "app"
level = "repo"
base_branch = "develop"
require_approval = true
test_command = "true"
adr_dir = "docs/adr"
security_dir = "docs/security"
changelog_dir = "changelog.d"
role_notes_dir = "docs/agents"

"""
    + "[tools.fake]"
    + CONFIG.split("[tools.fake]")[1]
)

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


def roles_toml(extra_roles="", level=None):
    out = []
    for name, (role_level, kind, prompt, opts) in ROLES.items():
        if level is not None and role_level != level:
            continue
        out.append(
            f'[roles.{name}]\nlevel = "{role_level}"\nkind = "{kind}"\ntool = "{opts.get("tool", "fake")}"'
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


def _native_bd_dir() -> Path | None:
    """Return the native-binary dir for this platform, or None when the Python fallback applies."""
    sys_map = {"Windows": "windows", "Linux": "linux", "Darwin": "darwin"}
    arch_map = {"AMD64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
    goos = sys_map.get(platform.system())
    goarch = arch_map.get(platform.machine())
    if goos and goarch:
        rel = f"{goos}-{goarch}"
        candidate = FAKES_BIN / rel
        ext = ".exe" if goos == "windows" else ""
        rel_name = f"{rel}/bd{ext}"
        binary = candidate / f"bd{ext}"
        if (
            candidate.is_dir()
            and os.environ.get("ORCH_TEST_FAKE_BD") != "python"
            and _verify_native_bd(binary, rel_name, FAKES_BIN / "SOURCE.sha256")
        ):
            return candidate
    return None


def install_fakes(bin_dir: Path, *, fallback: bool) -> None:
    """Wrap agent and openspec (always) and bd (fallback only) as runnable scripts in bin_dir."""
    maker = ScriptMaker(str(FAKES), str(bin_dir), add_launchers=True)
    maker.executable = sys.executable
    maker.variants = {""}
    for f in FAKES.iterdir():
        if not f.is_file():
            continue
        if f.name == "bd" and not fallback:
            continue
        maker.make(f.name)


def path_behind_fakes(path: str, *behind: Path) -> list[str]:
    """Split a workspace PATH and insert `behind` right after the fake dirs the fixture put first."""
    entries = path.split(os.pathsep)
    native = _native_bd_dir()
    n = 2 if native is not None and len(entries) > 1 and entries[1] == str(native) else 1
    return [*entries[:n], *map(str, behind), *entries[n:]]


def write_failing_bd(directory: Path) -> None:
    """Put a `bd` into directory that fails loudly, standing in for a real bd on PATH."""
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "bd"
    script.write_text("#!/bin/sh\necho 'real bd must not run' >&2\nexit 1\n")
    script.chmod(0o755)


def install_blocked_close_refuser(tmp_path: Path, monkeypatch) -> None:
    """Put a `bd` wrapper first on PATH that refuses `close <id>` without --force like real bd.

    Active for the id in FAKE_BD_REFUSE_BLOCKED_CLOSE; names FAKE_BD_BLOCKER as the blocker and
    logs the refused call to FAKE_BD_LOG in the fake's row shape. Everything else runs the fake.
    """
    real = shutil.which("bd")
    assert real
    wrapbin = tmp_path / "wrapbin"
    wrapbin.mkdir()
    wrapper = wrapbin / "bd"
    wrapper.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "a = sys.argv[1:]\n"
        "if a[:1] == ['close'] and a[1:2] == [os.environ.get('FAKE_BD_REFUSE_BLOCKED_CLOSE')]"
        " and '--force' not in a:\n"
        "    if os.environ.get('FAKE_BD_LOG'):\n"
        "        with open(os.environ['FAKE_BD_LOG'], 'a') as f:\n"
        "            f.write(json.dumps({'argv': a, 'beads_dir': os.environ.get('BEADS_DIR')})"
        " + '\\n')\n"
        '    print(f"Error: cannot close blocked issue {a[1]} (blocked by "\n'
        "          f\"{os.environ.get('FAKE_BD_BLOCKER')}) (use --force to override)\","
        " file=sys.stderr)\n"
        "    sys.exit(1)\n"
        f"os.execv({real!r}, [{real!r}, *a])\n"
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{wrapbin}{os.pathsep}{os.environ['PATH']}")


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


TREE_MARK = "BEADS_ORCH_TEST_TREE"
SURVIVOR_GRACE = (
    5.0  # seconds an already-exiting marked process may linger before it counts as a leak
)


def _marked_pids(mark: str) -> list[int]:
    """PIDs of our own processes whose environment holds TREE_MARK=<mark> (Linux; else none)."""
    needle = f"{TREE_MARK}={mark}".encode()
    found = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            if entry.stat().st_uid == os.getuid() and needle in (
                entry / "environ"
            ).read_bytes().split(b"\0"):
                found.append(int(entry.name))
        except OSError:
            continue
    return found


def _is_exiting(pid: int) -> bool:
    """True when pid is a zombie, dead, or already flagged PF_EXITING (Linux); a gone pid too."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return True
    fields = stat[stat.rindex(")") + 2 :].split()  # state is fields[0], flags fields[6]
    if fields[0] in ("Z", "X", "x") or bool(int(fields[6]) & 0x4):
        return True
    return _sigkill_pending(pid)


def _sigkill_pending(pid: int) -> bool:
    """True when SIGKILL is queued for pid but the starved process has not yet run to exit."""
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith(("SigPnd:", "ShdPnd:")) and int(line.split()[1], 16) & (1 << 8):
                return True
    except (OSError, ValueError):
        pass
    return False


def _describe(pids: list[int]) -> str:
    out = []
    for pid in pids:
        try:
            cmd = (
                Path(f"/proc/{pid}/cmdline")
                .read_bytes()
                .replace(b"\0", b" ")
                .decode("utf-8", "replace")
            )
            fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            st, flags = fields[0], fields[6]
        except (OSError, IndexError):  # the process vanished meanwhile
            cmd, st, flags = "?", "?", "?"
        out.append(f"  {pid} state={st} flags={flags} {cmd.strip()}")
    return "\n".join(out)


def _kill_tree(proc: subprocess.Popen, mark: str) -> None:
    """SIGKILL proc's group and every process that inherited the mark, even from other sessions.

    orch starts agents, the gate, bd and git in sessions of their own, so a group kill alone would
    leave them running; the unique mark in the environment finds exactly what this run started.
    """
    import signal

    for _ in range(3):  # a killed parent may have spawned once more before it died
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        pids = _marked_pids(mark)
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        if not pids:
            break
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _die_with_parent(parent_pid):
    """preexec_fn body (Linux): SIGKILL this child when the pytest worker parent_pid dies.

    PR_SET_PDEATHSIG is not retroactive: a worker killed before the call has already
    orphaned this child, so the parent is compared afterwards and the child ends itself."""
    import ctypes
    import signal

    ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    if os.getppid() != parent_pid:
        os.kill(os.getpid(), signal.SIGKILL)


def run_with_deadline(cmd, *, timeout, what, cwd=None, env=None):
    """subprocess.run(capture_output, text) that fails the test with a clear message on a hang.

    The child is killed with its tree when the test fails, times out, or when the pytest worker
    itself is SIGKILLed (Linux: PR_SET_PDEATHSIG). A marked process still alive after a normal
    exit is a leak: the call fails and the survivors are killed.
    """
    import uuid

    mark = uuid.uuid4().hex
    kwargs = {}
    if sys.platform == "linux":
        worker_pid = os.getpid()
        kwargs["preexec_fn"] = lambda: _die_with_parent(worker_pid)
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=(os.environ if env is None else env) | {TREE_MARK: mark},
        start_new_session=True,
        **kwargs,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc, mark)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired as e2:  # a survivor still holds the pipes
            out = (
                (e2.stdout or b"").decode("utf-8", "replace") if e2.stdout else "output unavailable"
            )
            err = (
                (e2.stderr or b"").decode("utf-8", "replace") if e2.stderr else "output unavailable"
            )
        pytest.fail(
            f"{what} hung: no exit within {timeout} s; process tree killed.\n"
            f"stdout:\n{out}\nstderr:\n{err}",
            pytrace=False,
        )
    except BaseException:
        _kill_tree(proc, mark)
        raise
    # A child that is already exiting (a zombie or a task past exit_signals) may still show for a
    # moment; wait briefly for those only. A live marked process is a leak at once.
    survivors = _marked_pids(mark)
    grace_end = time.monotonic() + SURVIVOR_GRACE
    while survivors and all(_is_exiting(pid) for pid in survivors):
        if time.monotonic() >= grace_end:
            break
        time.sleep(0.02)
        survivors = _marked_pids(mark)
    if survivors:
        detail = _describe(survivors)
        _kill_tree(proc, mark)
        pytest.fail(
            f"{what} exited but left processes running (pids {survivors}); they were killed.\n"
            f"{detail}",
            pytrace=False,
        )
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


# What `orch run --once` prints when it finds nothing to do.
IDLE_LINE = re.compile(r"^\[orch [\d:]+\] (plugin file .* loaded|preflight: .*)$")


class Workspace:
    def __init__(self, root: Path, sys_repo: Path | None = None):
        self.root = root
        self.sys = sys_repo or root / "sys"

    def orch(self, *args, check=True, timeout=None):
        """Run `orch <args>` in the system repo; fail the test (not hang it) after `timeout` s."""
        if timeout is None:
            timeout = ORCH_RUN_DEADLINE if args[:1] == ("run",) else ORCH_DEADLINE
        r = run_with_deadline(
            [sys.executable, "-m", "beads_orch", *args],
            timeout=timeout,
            what=f"orch {args}",
            cwd=self.sys,
        )
        if check and r.returncode:
            raise AssertionError(f"orch {args} failed:\n{r.stdout}\n{r.stderr}")
        return r.stdout + r.stderr

    def approve_and_run(self, *ids):
        """orch approve, then one loop pass that merges the approved units (ADR-0030)."""
        return self.orch("approve", *ids) + self.orch("run", "--once")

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

    def approve_all(self, *, merge=False):
        out = self.orch("pending")
        ids = [
            line.split()[0]
            for line in out.splitlines()
            if "(" in line and ":" in line and not line.startswith(" ")
        ]
        if ids:
            self.orch("approve", *ids)
            if merge:
                self.orch("run", "--once")
        return ids

    def drive(self, rounds=6):
        """Run, approve and merge for up to `rounds` rounds; stop at a round that did nothing.

        Returns the output of the passes. A round did nothing when its pass printed only the
        start-up lines and no ticket was waiting for approval.
        """
        out = []
        for _ in range(rounds):
            one = self.orch("run", "--once")
            out.append(one)
            approved = self.approve_all()
            if not approved and all(IDLE_LINE.match(x) for x in one.splitlines() if x.strip()):
                break
        return "\n".join(out)

    def passes(self, n=3):
        """Run `orch run --once` up to n times and return the output; stop at the first idle pass.

        A pass that only prints the start-up lines did nothing, and nothing changes between two
        passes unless the test changes it, so more passes would print the same.
        """
        out = ""
        for _ in range(n):
            one = self.orch("run", "--once")
            out += one
            if all(IDLE_LINE.match(x) for x in one.splitlines() if x.strip()):
                break
        return out

    def cycle(self, rounds=5):
        for _ in range(rounds):
            self.orch("run", "--once")
            if not self.approve_all(merge=True):
                break


@pytest.fixture(autouse=True)
def _scrub_orch_env(monkeypatch, tmp_path_factory):
    """Drop inherited ORCH_* variables, so a run under an orch gate or agent changes no result.

    ORCH_TEST_* are the suite's own switches (e.g. ORCH_TEST_FAKE_BD) and stay.
    """
    for name in [k for k in os.environ if k.startswith("ORCH_") and not k.startswith("ORCH_TEST_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv(
        "ORCH_MACHINE_CONFIG", str(tmp_path_factory.getbasetemp() / "no-machine.toml")
    )
    # The user layer is found through XDG_CONFIG_HOME / APPDATA / $HOME/.config: point both at an
    # empty directory so a personal ~/.config/orch/user.toml never changes a result.
    empty = tmp_path_factory.getbasetemp() / "no-user-config"
    empty.mkdir(exist_ok=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(empty))
    monkeypatch.setenv("APPDATA", str(empty))
    # Without XDG_CONFIG_HOME (a test may unset it) the lookup falls back to $HOME/.config.
    monkeypatch.setenv("HOME", str(empty))


@pytest.fixture(autouse=True)
def _isolate_global_config():
    """Reset the global `beads_orch.platform.config.C` to an unloaded Config around every test.

    A test that reads `C` must load a config itself; otherwise it would pass or fail by
    whatever an earlier test in the same xdist worker loaded (beads-orch-218b).
    """
    from beads_orch.platform import config

    config.C.__dict__.clear()
    yield
    config.C.__dict__.clear()


@pytest.fixture(autouse=True)
def _isolate_pipeline_agent_hold(monkeypatch):
    """Reset the pipeline's process-global agent hold around every test (beads-orch-78uk.1.1)."""
    from beads_orch.app.pipeline import run as pipeline

    monkeypatch.setattr(pipeline, "_install_changed", False)
    monkeypatch.setattr(pipeline, "_agent_hold", set())
    monkeypatch.setattr(pipeline, "_restart_pending", set())
    yield


@pytest.fixture(autouse=True)
def _isolate_beads_claims():
    """Reset the claims `beads` keeps per process around every test (beads-orch-lu55a).

    `beads._held` is keyed by (db, ticket id) and the fake `bd` numbers tickets the same in
    every test, so a claim left by an earlier test in the same xdist worker made `set_status`
    add `--assignee ""` to a later test's write.
    """
    from beads_orch.adapters.beads import bd as beads

    beads._held.clear()
    beads._no_claim_flag.clear()
    yield
    beads._held.clear()
    beads._no_claim_flag.clear()


TEMPLATE_BUILDS: collections.Counter = collections.Counter()


def _init_repo(d, base):
    d.mkdir(parents=True)
    git("init", "-q", "-b", "main", cwd=d)
    git("config", "user.email", "t@example.invalid", cwd=d)
    git("config", "user.name", "Test", cwd=d)
    (d / "README").write_text("init\n")
    git("add", ".", cwd=d)
    git("commit", "-qm", "Initial commit", cwd=d)
    if base != "main":
        git("switch", "-qc", base, cwd=d)


def _build_workspace(ws: Path, files: str, extra_roles: str, single: bool) -> Workspace:
    if single:
        app = ws / "app"
        _init_repo(app, "develop")
        (app / "orch.toml").write_text(
            SINGLE_CONFIG.replace("{plugin_files}", files) + roles_toml(extra_roles, "repo")
        )
        (app / ".gitignore").write_text(".orchestra/\n.beads/\n")
        git("add", ".", cwd=app)
        git("commit", "-qm", "Add orch config", cwd=app)
        return Workspace(ws, app)
    for name, base in [
        ("sys", "main"),
        ("csaf-toolkit", "develop"),
        ("csaf-pipeline", "develop"),
    ]:
        _init_repo(ws / name, base)
    (ws / "sys" / "orch.toml").write_text(
        CONFIG.replace("{plugin_files}", files) + roles_toml(extra_roles)
    )
    (ws / "sys" / ".gitignore").write_text(".orchestra/\n.beads/\n")
    git("add", ".", cwd=ws / "sys")
    git("commit", "-qm", "Add orch config", cwd=ws / "sys")
    return Workspace(ws)


@pytest.fixture(scope="session")
def workspace_template(tmp_path_factory):
    """Return a function giving the template directory of a variant, built once per session."""
    templates: dict[tuple[str, bool], Path] = {}

    def template(extra_roles: str, single: bool) -> Path:
        variant = (extra_roles, single)
        if variant not in templates:
            d = tmp_path_factory.mktemp("ws-template")
            _build_workspace(d / "ws", "[]", extra_roles, single)
            TEMPLATE_BUILDS[variant] += 1
            templates[variant] = d / "ws"
        return templates[variant]

    return template


@pytest.fixture
def workspace(tmp_path, monkeypatch, workspace_template):
    def make(plugin_files=(), extra_roles="", single=False):
        native_bd = _native_bd_dir()
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        install_fakes(bin_dir, fallback=native_bd is None)
        if native_bd is not None:
            path = f"{bin_dir}{os.pathsep}{native_bd}{os.pathsep}{os.environ['PATH']}"
        else:
            path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
        monkeypatch.setenv("PATH", path)
        ws = tmp_path / "ws"
        if plugin_files:
            files = "[" + ", ".join(f'"{f}"' for f in plugin_files) + "]"
            return _build_workspace(ws, files, extra_roles, single)
        shutil.copytree(workspace_template(extra_roles, single), ws, symlinks=True)
        return Workspace(ws, ws / "app" if single else None)

    return make


@pytest.fixture
def orch_agent_on_path(tmp_path, monkeypatch):
    """Put this checkout's orch-agent wrapper first on PATH and return its directory.

    Tests that call orch's run paths directly (kinds.process_review and similar, without loop.py)
    never reach loop.py, the only code that writes the wrapper, so the fake agent's `orch-agent
    result` would otherwise find whatever orch-agent the ambient PATH holds. Opt-in only: not
    autouse, so other tests keep their PATH.
    """
    from beads_orch.adapters.agents import write_agent_wrapper

    bin_dir = tmp_path / "orch-agent-bin"
    write_agent_wrapper(bin_dir)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return bin_dir


def tier_of(path: Path) -> str | None:
    """Return the tier named by the first directory below tests/, or None."""
    try:
        parts = path.resolve().relative_to(TESTS).parts
    except ValueError:
        return None
    if len(parts) > 1 and parts[0] in TIERS:
        return parts[0]
    return None


def req_ids(name: str) -> list[str]:
    """Return ["REQ-<n>"] for a test name starting with test_req<n>, else []."""
    m = re.match(r"test_req(\d+)", name)
    return [f"REQ-{m.group(1)}"] if m else []


def _marked_req_ids(item: pytest.Item) -> list[str]:
    return [str(m.args[0]) for m in item.iter_markers("req") if m.args]


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--req-report",
        action="store_true",
        default=False,
        help="print one line per REQ id with the number of selected tests (not a gate)",
    )
    parser.addoption(
        "--orch-affected",
        action="store_true",
        default=False,
        help="keep the unit tier and the integration/e2e modules affected by ORCH_GATE_CHANGED",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        tier = tier_of(Path(str(item.path)))
        if tier:
            item.add_marker(getattr(pytest.mark, tier))
        have = _marked_req_ids(item)
        for rid in req_ids(getattr(item, "originalname", None) or item.name):
            if rid not in have:
                item.add_marker(pytest.mark.req(rid))
    if config.getoption("--orch-affected"):
        _deselect_unaffected(config, items)


def _contract_keeps(item: pytest.Item, comps: frozenset[str]) -> bool:
    """Keep an item whose contract marker is affected or cannot be matched to a component.

    A marker with no args, a non-str first arg, or a str that is not a known component
    is kept conservatively: the selector never narrows away a test it cannot classify.
    """
    from tests.components import COMPONENTS

    for marker in item.iter_markers("contract"):
        if not marker.args:
            return True
        first = marker.args[0]
        if not isinstance(first, str) or first not in COMPONENTS or first in comps:
            return True
    return False


def _deselect_unaffected(config: pytest.Config, items: list[pytest.Item]) -> None:
    from tests.affected import affected_components, changed_paths, selection

    root = TESTS.parent
    keep = selection(os.environ, root)
    if keep is None:
        return
    comps = affected_components(changed_paths(os.environ), root) or frozenset()
    kept, removed = [], []
    for item in items:
        path = Path(str(item.path)).resolve()
        rel = path.relative_to(root) if path.is_relative_to(root) else path
        tier = tier_of(path)
        if tier in (None, "unit") or rel in keep or _contract_keeps(item, comps):
            kept.append(item)
        else:
            removed.append(item)
    if removed:
        config.hook.pytest_deselected(items=removed)
        items[:] = kept
        config._orch_affected_removed = True


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """An affected selection with nothing left to run (e.g. no serial test) is a pass, not exit 5."""
    config = session.config
    if (
        exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED
        and config.getoption("--orch-affected", default=False)
        and getattr(config, "_orch_affected_removed", False)
    ):
        session.exitstatus = pytest.ExitCode.OK


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    if not config.getoption("--req-report"):
        return
    counts: dict[str, int] = {}
    for item in terminalreporter._session.items:
        for rid in set(_marked_req_ids(item)):
            counts[rid] = counts.get(rid, 0) + 1

    def key(rid: str) -> tuple[int, str]:
        digits = rid.rpartition("-")[2]
        return (int(digits), rid) if digits.isdigit() else (1 << 60, rid)

    for rid in sorted(counts, key=key):
        terminalreporter.write_line(f"{rid} {counts[rid]}")
