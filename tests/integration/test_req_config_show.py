"""`orch config show` selects by repo, role and ticket and writes nothing (REQ-450, REQ-452)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from beads_orch.app.loop.recovery import _acquire_lock
from beads_orch.platform.config import C
from tests.conftest import git, run_with_deadline

pytestmark = pytest.mark.component("foundation")

RULES = """
[[repos.csaf-toolkit.gate_rules]]
name = "docs"
paths = ["docs/**"]
command = "make docs"
"""
TOOLKIT = "csaf-toolkit"


def setup(ws, label="role:impl-simple"):
    """A ticket of csaf-toolkit with a branch that changed docs/a.md, and a `docs` gate rule."""
    toml = ws.sys / "orch.toml"
    text = (
        toml.read_text(encoding="utf-8")
        .replace("[general]\n", '[general]\ngate_shell = ["bash", "-lc"]\n', 1)
        .replace("max_attempts = 2", "max_attempts = 5", 1)
    )
    toml.write_text(text + RULES, encoding="utf-8")
    tid = ws.bd(TOOLKIT, "create", "Docs change", "-l", label)["id"]
    repo = ws.root / TOOLKIT
    git("switch", "-qc", f"feature/{tid}-docs-change", "develop", cwd=repo)
    (repo / "docs").mkdir()
    (repo / "docs" / "a.md").write_text("a\n", encoding="utf-8")
    git("add", "docs", cwd=repo)
    git("commit", "-qm", "Change docs", cwd=repo)
    git("switch", "-q", "develop", cwd=repo)
    return tid


def show(ws, *args):
    return run_with_deadline(
        [sys.executable, "-m", "beads_orch", "config", "show", *args],
        timeout=60,
        what=f"orch config show {args}",
        cwd=ws.sys,
    )


def test_req450_ticket_selection(workspace):
    ws = workspace()
    tid = setup(ws)
    r = show(ws, "--ticket", tid)
    assert r.returncode == 0, r.stderr
    keys = [line.split(" = ")[0] for line in r.stdout.splitlines() if " = " in line]
    assert any(k.startswith("repos.csaf-toolkit.") for k in keys)
    assert not any(k.startswith("repos.csaf-pipeline.") for k in keys)
    assert any(k.startswith("roles.impl-simple.") for k in keys)
    assert not any(k.startswith("roles.review.") for k in keys)
    gate = next(x for x in r.stdout.splitlines() if x.startswith("component gate attempt:"))
    assert "rules docs" in gate and "make docs" in gate


def test_req450_conflicting_selector(workspace):
    ws = workspace()
    tid = setup(ws)
    r = show(ws, "--ticket", tid, "--role", "review")
    assert r.returncode == 2
    assert "impl-simple" in r.stderr and "review" in r.stderr


def test_req450_unknown_repo(workspace):
    ws = workspace()
    r = show(ws, "--repo", "nope")
    assert r.returncode == 2
    assert "csaf-toolkit" in r.stderr and "csaf-pipeline" in r.stderr


def test_req450_only_differences(workspace):
    ws = workspace()
    setup(ws)
    r = show(ws, "--diff")
    assert r.returncode == 0, r.stderr
    assert "general.max_attempts = 5" in r.stdout
    assert "general.gate_shell" not in r.stdout


def test_req450_hostile_role_label(workspace):
    ws = workspace()
    tid = setup(ws, "role:$(touch x)")
    r = show(ws, "--ticket", tid)
    assert r.returncode == 2
    assert "no configured role" in r.stderr
    assert not (ws.sys / "x").exists() and not (ws.root / TOOLKIT / "x").exists()


def snapshot(ws):
    state = ws.sys / ".orchestra" / "state.json"
    refs = subprocess.run(
        ["git", "for-each-ref"],
        cwd=ws.root / TOOLKIT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    db = (ws.root / TOOLKIT / ".beads" / "db.json").read_bytes()
    return (state.read_bytes() if state.exists() else None, db, refs)


def test_req452_beside_the_dispatcher(workspace):
    ws = workspace()
    tid = setup(ws)
    (ws.sys / ".orchestra").mkdir(exist_ok=True)
    (ws.sys / ".orchestra" / "state.json").write_text("{}", encoding="utf-8")
    before = snapshot(ws)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    release = _acquire_lock(C.data / "orch.lock")
    try:
        r = show(ws, "--ticket", tid)
    finally:
        release()
    assert r.returncode == 0, r.stderr
    assert snapshot(ws) == before


# ---------------------------------------------------------------- security edge cases (4.1)


def run_show(ws, env_extra, *args):
    env = {**os.environ, **env_extra}
    return run_with_deadline(
        [sys.executable, "-m", "beads_orch", "config", "show", *args],
        timeout=60,
        what=f"orch config show {args}",
        cwd=ws.sys,
        env=env,
    )


def test_req451_no_secret_value_in_any_output(workspace, tmp_path):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    base = toml.read_text(encoding="utf-8")
    fake = tmp_path / "fakekeyring"
    fake.mkdir()
    (fake / "keyring.py").write_text(
        "def get_password(service, name):\n"
        "    if name == 'boom':\n"
        "        raise RuntimeError('backend says KR_BOOM_SECRET')\n"
        "    return 'KR_RESOLVED_SECRET'\n",
        encoding="utf-8",
    )
    user = tmp_path / "user.toml"
    env = {
        "ORCH_USER_CONFIG": str(user),
        "ORCH_MACHINE_CONFIG": str(tmp_path / "no-machine.toml"),
        "PYTHONPATH": os.pathsep.join(filter(None, [str(fake), os.environ.get("PYTHONPATH")])),
    }
    plain = (
        '[notify]\nntfy_url = "https://ntfy.sh/topic?token=tk_URLSECRET"\n'
        'ntfy_token = "plain_OLDSECRET"\n'
    )
    refs = '[notify]\nntfy_token = { secret = "boom" }\nntfy_url = { secret = "ok" }\n'
    # (user file, workspace addition): plain only, then plain values overridden by references
    states = [(None, plain), (plain, refs)]
    leaks = ["tk_URLSECRET", "plain_OLDSECRET", "KR_BOOM_SECRET", "KR_RESOLVED_SECRET"]
    for user_text, ws_text in states:
        user.unlink(missing_ok=True)
        if user_text is not None:
            user.write_text(user_text, encoding="utf-8")
        toml.write_text(base + "\n" + ws_text, encoding="utf-8")
        for args in (
            [],
            ["--json"],
            ["--diff"],
            ["--key", "notify"],
            ["--key", "notify", "--json"],
        ):
            r = run_show(ws, env, *args)
            assert r.returncode == 0, r.stderr
            assert "notify.ntfy_token" in r.stdout
            for leak in leaks:
                assert leak not in r.stdout + r.stderr, (user_text, args, leak)
    # the keyring failure shows as a source that does not resolve, not as its message
    r = run_show(ws, env, "--key", "notify.ntfy_token")
    assert "does not resolve" in r.stdout and "overrides user" in r.stdout


def _bd_log(ws, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    return log


def _logged_argv(log):
    if not log.exists():
        return []
    return [json.loads(line)["argv"] for line in log.read_text(encoding="utf-8").splitlines()]


def _tree(root):
    """Every file under `root` outside `.git` with its bytes, to compare before and after."""
    out = {}
    for p in sorted(root.rglob("*")):
        if ".git" in p.relative_to(root).parts or not p.is_file():
            continue
        out[str(p.relative_to(root))] = p.read_bytes()
    return out


HOSTILE_LABELS = [
    pytest.param("role:../x", id="dotdot"),
    pytest.param("role:impl-simple\nreview", id="newline"),
    pytest.param("role:\x1b[31mred\x1b[0m", id="ansi"),
    pytest.param("role:impl-simple,role:review", id="two-role-labels"),
    pytest.param("role:", id="empty"),
]


@pytest.mark.parametrize("label", HOSTILE_LABELS)
def test_req450_hostile_role_label_is_only_a_lookup_key(workspace, tmp_path, monkeypatch, label):
    ws = workspace()
    tid = setup(ws, label)
    log = _bd_log(ws, tmp_path, monkeypatch)
    before = _tree(ws.root)
    r = show(ws, "--ticket", tid)
    assert r.returncode in (0, 2), r.stderr
    assert "\x1b" not in r.stdout + r.stderr
    if r.returncode == 0:  # a clean selection: exactly one configured role
        roles = {k.split(".")[1] for k in r.stdout.split() if k.startswith("roles.")}
        assert len(roles) == 1 and roles <= {"impl-simple", "review"}
    else:
        assert "no configured role" in r.stderr
    assert _tree(ws.root) == before
    for argv in _logged_argv(log):
        assert argv[0] in {"show", "list"}, argv
        assert all("../x" not in a for a in argv)


@pytest.mark.parametrize("bad", ["--all", "a b", "$(touch x)", "../x", "-h"])
def test_req450_bad_ticket_id_never_reaches_bd(workspace, tmp_path, monkeypatch, bad):
    ws = workspace()
    setup(ws)
    log = _bd_log(ws, tmp_path, monkeypatch)
    before = _tree(ws.root)
    r = show(ws, f"--ticket={bad}")
    assert r.returncode in (1, 2)
    assert not any(bad in a for argv in _logged_argv(log) for a in argv)
    assert _logged_argv(log) == []
    assert _tree(ws.root) == before
    assert not (ws.sys / "x").exists()


def test_req450_ticket_id_is_the_only_argument_to_bd_show(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = setup(ws)
    log = _bd_log(ws, tmp_path, monkeypatch)
    r = show(ws, "--ticket", tid)
    assert r.returncode == 0, r.stderr
    argvs = _logged_argv(log)
    assert argvs, "the ticket is read through bd"
    for argv in argvs:
        assert argv[0] in {"show", "list"}, argv  # read-only bd verbs only
        assert not {"update", "create", "close", "set-state", "label"} & set(argv)
    assert any(argv[:2] == ["show", tid] for argv in argvs)


HOOK_PLUGIN = """
from pathlib import Path
from beads_orch.platform.hooks import EVENTS, on

LOG = Path(__file__).with_name("events.log")

def make(event):
    def hook(**kw):
        with open(LOG, "a") as f:
            f.write(event + "\\n")
    hook.__name__ = "hook_" + event
    return hook

for _e in sorted(EVENTS):
    on(_e)(make(_e))
"""


def test_req452_read_only_with_ticket_and_path(workspace):
    ws = workspace(plugin_files=["plugins/all.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "all.py").write_text(HOOK_PLUGIN, encoding="utf-8")
    tid = setup(ws)
    (ws.sys / ".orchestra").mkdir(exist_ok=True)
    (ws.sys / ".orchestra" / "state.json").write_text("{}", encoding="utf-8")
    (ws.sys / ".orchestra" / "extra.txt").write_text("keep\n", encoding="utf-8")
    before_tree = _tree(ws.root)
    before_refs = snapshot(ws)
    for args in (
        ["--ticket", tid, "--path", "docs/a.md"],
        ["--ticket", tid, "--json"],
        ["--repo", TOOLKIT, "--path", "docs/b.md", "--diff"],
    ):
        r = show(ws, *args)
        assert r.returncode == 0, r.stderr
        assert _tree(ws.root) == before_tree, args
        assert snapshot(ws) == before_refs, args
    assert not (ws.sys / "plugins" / "events.log").exists()
    assert not (ws.sys / ".orchestra" / "orch.lock").exists()


def test_req452_json_parses_with_hostile_repo_file_notes(workspace):
    ws = workspace()
    repo = ws.root / TOOLKIT
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            "[repos.csaf-toolkit]\n", '[repos.csaf-toolkit]\nrepo_config = ".orch/repo.toml"\n', 1
        ),
        encoding="utf-8",
    )
    hostile = 'q\\"uote \\\\ back\\\\slash \\u001b[31mred\\u0007bell\\nnew\\u2028sep \\u0000nul'
    git("switch", "-q", "develop", cwd=repo)
    (repo / ".orch").mkdir()
    (repo / ".orch" / "repo.toml").write_text(f'notes = "{hostile}"\n', encoding="utf-8")
    git("add", ".orch", cwd=repo)
    git("commit", "-qm", "Add repo config", cwd=repo)
    r = show(ws, "--repo", TOOLKIT, "--json")
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    notes = next(k for k in doc["keys"] if k["key"] == f"repos.{TOOLKIT}.notes")
    assert notes["value"] == ('q"uote \\ back\\slash \x1b[31mred\x07bell\nnew sep \x00nul')
    assert notes["scope"] == "repo"
    text = show(ws, "--repo", TOOLKIT)
    assert text.returncode == 0, text.stderr
    assert not any(c in text.stdout for c in "\x1b\x07\x00")


def test_req452_json_stays_parseable_when_a_repo_file_is_ignored(workspace):
    ws = workspace()
    repo = ws.root / TOOLKIT
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            "[repos.csaf-toolkit]\n", '[repos.csaf-toolkit]\nrepo_config = ".orch/repo.toml"\n', 1
        ),
        encoding="utf-8",
    )
    git("switch", "-q", "develop", cwd=repo)
    (repo / ".orch").mkdir()
    (repo / ".orch" / "repo.toml").write_text('notes = "unterminated\n', encoding="utf-8")
    git("add", ".orch", cwd=repo)
    git("commit", "-qm", "Add a broken repo config", cwd=repo)
    r = show(ws, "--json")
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)  # log lines belong on stderr, never in front of the JSON
    state = next(s for s in doc["scopes"] if s["scope"] == f"repo.{TOOLKIT}")
    assert state["state"] == "ignored"
