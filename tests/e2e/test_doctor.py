"""`orch doctor` end to end: scenarios, exit codes and REQ-123 (b), (c) (ADR-0023 Decision 7)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell scripts"),
    pytest.mark.component("ops"),
]

PLUGIN = """
from beads_orch.app import doctor


def _remote(ctx):
    return [doctor.Result("ok", "reachable")]


def _boom(ctx):
    raise RuntimeError("kaputt")


doctor.register(doctor.Check("remote-access", "repo", _remote, doc="Each repo's remote answers."))
doctor.register(doctor.Check("raiser", "host", _boom, doc="Always raises."))
"""

# Sets up the opt-in features so `config-coverage` has nothing to warn about (ADR-0065).
HEALTHY_ROLES = (
    '\n[roles.rank]\nlevel = "system"\nkind = "rank"\ntool = "fake"\nprompt = "ranker.md"\n'
)
HEALTHY_TOML = '\n[repos.csaf-toolkit.pipeline]\nsteps = ["close-candidates", "follow-up"]\n\n[notify]\nntfy_url = { secret = "ntfy-url" }\n\n[repos.csaf-toolkit.review_requests]\nprovider = "github"\nproject = "acme/app"\napi_url = "http://127.0.0.1:9"\ntoken = { secret = "gh-token" }\napprovers = ["alice"]\n'


def run(ws, *args, env=None, cwd=None, config=None):
    cmd = [sys.executable, "-m", "beads_orch", *(["--config", config] if config else []), *args]
    r = subprocess.run(
        cmd,
        cwd=cwd or ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ | (env or {}),
    )
    return r.returncode, r.stdout, r.stderr


def lines_of(out):
    """The doctor lines; a plugin load prints its own log line first."""
    return [r for r in out.splitlines() if r.startswith(("ok", "warn", "fail", "doctor:"))]


@pytest.fixture
def plugin_ws(workspace):
    ws = workspace(plugin_files=["doctor_plugin.py"])
    (ws.sys / "doctor_plugin.py").write_text(PLUGIN)
    return ws


def test_healthy_workspace(workspace, tmp_path):
    ws = workspace(extra_roles=HEALTHY_ROLES)
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    subprocess.run(
        ["git", "remote", "add", "origin", str(bare)], cwd=ws.root / "csaf-toolkit", check=True
    )
    toml = ws.sys / "orch.toml"
    base = toml.read_text(encoding="utf-8").replace(
        "[repos.csaf-toolkit]\n",
        '[repos.csaf-toolkit]\nfix_command = "true"\nstandalone_test_command = "true"\n',
        1,
    )
    # architecture-review is opt-in; doctor reports it as not set up without a trigger.
    toml.write_text(
        base + HEALTHY_TOML + "\n[repos.csaf-toolkit.architecture_review]\nevery = 5\n",
        encoding="utf-8",
    )
    code, out, _ = run(
        ws,
        "doctor",
        env={"ORCH_SECRET_NTFY_URL": "http://127.0.0.1:9/orch-test", "ORCH_SECRET_GH_TOKEN": "x"},
    )
    rows = lines_of(out)
    # `install` warns in a dev checkout: the orch on PATH is not this source tree's version.
    # `role-catalog` warns: the fixture's system roles have no description (ADR-0027 D4).
    # `skills-installed` warns: no orch skills are installed in the test home.
    skip = (
        "warn install",
        "ok   install",
        "warn role-catalog",
        "warn decisions-file",
        "warn skills-installed",
    )
    body = [r for r in rows[:-1] if not r.startswith(skip)]
    assert body and all(r.startswith("ok") for r in body), out
    assert rows[-1].startswith("doctor: ") and ", 0 fail" in rows[-1]
    assert code == 0


def test_missing_tool_fails_and_later_checks_still_print(workspace, tmp_path):
    ws = workspace()
    bin_dir = tmp_path / "bin"
    narrow = tmp_path / "narrow"
    narrow.mkdir()
    for f in bin_dir.iterdir():
        if f.name != "agent":
            (narrow / f.name).symlink_to(f)
    path = os.pathsep.join([str(narrow), *os.environ["PATH"].split(os.pathsep)[1:]])
    assert shutil.which("agent", path=path) is None
    code, out, _ = run(ws, "doctor", env={"PATH": path})
    rows = lines_of(out)
    assert code == 1
    fails = [r for r in rows if r.startswith("fail tool:")]
    assert fails and all("agent" in r for r in fails)
    # the failing programs line comes before the repo and tool checks, which still ran
    assert any(r.startswith("fail programs") for r in rows)
    assert any(r.startswith("ok   repo:") for r in rows)
    assert rows[-1].startswith("doctor: ") and ", 0 fail" not in rows[-1]


def test_plugin_check_listed_and_run_per_repo(plugin_ws):
    ws = plugin_ws
    code, out, _ = run(ws, "doctor", "--list")
    assert code == 0
    assert any(
        r.startswith("remote-access repo  Each repo's remote answers.") for r in out.splitlines()
    )
    assert "plugin checks not listed" not in out
    code, out, _ = run(ws, "doctor", "--only", "remote-access")
    labels = [r.split()[1] for r in lines_of(out)[:-1]]
    assert labels == [
        "remote-access:sys",
        "remote-access:csaf-toolkit",
        "remote-access:csaf-pipeline",
    ]
    assert code == 0


def test_raising_check_fails_and_others_run(plugin_ws):
    code, out, _ = run(plugin_ws, "doctor")
    assert code == 1
    assert "fail raiser  check raised RuntimeError: kaputt" in out
    assert any(r.startswith("ok   remote-access:sys") for r in lines_of(out))


def test_list_without_config_and_flag_suffix(tmp_path):
    class W:
        sys = tmp_path

    code, out, _ = run(W, "doctor", "--list")
    rows = out.splitlines()
    assert code == 0
    assert rows[-1] == "(plugin checks not listed: configuration not loaded)"
    gate = next(r for r in rows if r.startswith("gate "))
    assert gate.endswith(" (--gate)")
    assert any(r.startswith("python        host  ") for r in rows)


def test_only_unknown_and_flagless(workspace):
    ws = workspace()
    code, _, err = run(ws, "doctor", "--only", "nope")
    assert code == 2
    assert "orch doctor: unknown check 'nope'; see orch doctor --list" in err
    code, _, err = run(ws, "doctor", "--only", "gate")
    assert code == 2
    assert "orch doctor: check 'gate' needs --gate" in err
    code, out, _ = run(ws, "doctor", "--only", "git")
    assert code == 0 and lines_of(out)[0].startswith("ok   git")


def test_invalid_config_is_a_fail_line_with_skipped_checks(workspace):
    ws = workspace()
    (ws.sys / "orch.toml").write_text("this is [not toml\n")
    code, out, _ = run(ws, "doctor")
    rows = lines_of(out)
    assert code == 1
    cfg = next(r for r in rows if r.startswith("fail config"))
    assert cfg.endswith("— hint: fix orch.toml or pass --config")
    assert "checks skipped (configuration not loaded)" in rows[-1]
    assert "1 fail" in rows[-1]


def test_outside_a_workspace_fails_config(tmp_path):
    class W:
        sys = tmp_path

    code, out, _ = run(W, "doctor", env={"ORCH_CONFIG": ""})
    assert code == 1
    assert any(r.startswith("fail config") for r in lines_of(out))


def test_plugin_load_failure_is_a_config_error(workspace):
    ws = workspace(plugin_files=["bad_plugin.py"])
    (ws.sys / "bad_plugin.py").write_text("raise ValueError('nope')\n")
    code, out, _ = run(ws, "doctor")
    assert code == 1
    assert "plugin loading failed: ValueError: nope" in out


def snapshot(ws):
    """Hashes of every file below the data dir, every .beads and every .git."""
    out = {}
    roots = [ws.root / "sys" / ".orchestra"]
    for repo in ws.root.iterdir():
        roots += [repo / ".beads", repo / ".git"]
    for r in roots:
        for dirpath, _, files in os.walk(r):
            for f in files:
                p = Path(dirpath) / f
                if p.is_file():
                    out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_req123_b_c_doctor_writes_nothing(workspace, tmp_path):
    ws = workspace()
    shutil.rmtree(ws.sys / ".orchestra", ignore_errors=True)
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    env = {"TMPDIR": str(tmp)}
    before = snapshot(ws)
    code, out, err = run(ws, "doctor", "--gate", "--live", env=env)
    assert "Traceback" not in err, err
    assert snapshot(ws) == before
    assert not (ws.sys / ".orchestra").exists()
    assert list(tmp.iterdir()) == []


def test_req123_b_bd_sees_only_read_subcommands(workspace, tmp_path):
    import json

    ws = workspace()
    log = tmp_path / "bd.log"
    code, _out, err = run(ws, "doctor", "--gate", "--live", env={"FAKE_BD_LOG": str(log)})
    assert "Traceback" not in err, err
    argvs = [json.loads(x)["argv"] for x in log.read_text().splitlines()] if log.exists() else []
    assert argvs, "doctor should have probed bd"
    writes = {"create", "update", "close", "reopen", "comment", "comments", "label", "dep", "init"}
    assert all(a[0] == "list" for a in argvs), argvs
    assert not writes & {w for a in argvs for w in a}


def test_req123_c_plain_doctor_leaves_tmpdir_and_data_dir_alone(workspace, tmp_path):
    ws = workspace()
    shutil.rmtree(ws.sys / ".orchestra", ignore_errors=True)
    tmp = tmp_path / "tmp2"
    tmp.mkdir()
    before = snapshot(ws)
    run(ws, "doctor", env={"TMPDIR": str(tmp)})
    assert snapshot(ws) == before and list(tmp.iterdir()) == []
    assert not (ws.sys / ".orchestra").exists()
