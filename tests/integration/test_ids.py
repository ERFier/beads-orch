"""Id scans over local branches of temporary offline git repositories."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from beads_orch.app import gitops
from beads_orch.platform.config import C
from beads_orch.platform.util import git
from beads_orch.store.state import IdNumber

pytestmark = pytest.mark.component("foundation")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git("init", "-q", "-b", "develop", cwd=tmp_path)
    git("config", "user.email", "t@example.com", cwd=tmp_path)
    git("config", "user.name", "T", cwd=tmp_path)
    git("config", "commit.gpgsign", "false", cwd=tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "initial", cwd=tmp_path)
    for branch in ("feature/one", "docs/two"):
        git("branch", branch, cwd=tmp_path)
    monkeypatch.setattr(
        C,
        "repos",
        {
            "db": {
                "adr_dir": "docs/adr",
                "security_dir": "docs/security",
                "base_branch": "develop",
            }
        },
        raising=False,
    )
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: tmp_path)
    return tmp_path


def commit(repo, branch, path, text):
    git("checkout", "-q", branch, cwd=repo)
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    git("add", path, cwd=repo)
    git("commit", "-q", "-m", "ids", cwd=repo)


def test_req288_id_on_another_branch(repo):
    commit(repo, "develop", "docs/security/ids.md", "REQ-12 REQ-40\n")
    commit(repo, "feature/one", "docs/security/model.md", "REQ-50 REQ-0052\n")
    commit(repo, "docs/two", "docs/adr/0001-x.md", "REQ-42\n")
    assert gitops.id_scan("db", "REQ-") == {
        "refs/heads/develop": {IdNumber(12, 2), IdNumber(40, 2)},
        "refs/heads/feature/one": {IdNumber(50, 2), IdNumber(52, 4)},
        "refs/heads/docs/two": {IdNumber(42, 2)},
    }


def test_req288_adr_file_name_without_id_text(repo):
    commit(repo, "feature/one", "docs/adr/0007-x.md", "A decision without an id.\n")
    assert gitops.id_scan("db", "ADR-") == {"refs/heads/feature/one": {IdNumber(7, 4)}}


def test_req288_ids_outside_configured_paths_are_ignored(repo):
    commit(repo, "feature/one", "openspec/changes/example.md", "REQ-999\n")
    commit(repo, "develop", "docs/security/ids.md", "REQ-40\n")
    assert gitops.id_scan("db", "REQ-") == {"refs/heads/develop": {IdNumber(40, 2)}}


def test_scan_no_match_anywhere(repo):
    assert gitops.id_scan("db", "REQ-") == {}


def test_req290_unreadable_branches(repo, monkeypatch):
    non_repo = repo.with_name(repo.name + "-not-a-repo")
    non_repo.mkdir()
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: non_repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: non_repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: non_repo)
    with pytest.raises(RuntimeError) as error:
        gitops.id_scan("db", "REQ-")
    message = str(error.value)
    assert message.startswith("ids: cannot read the branches of db: ")
    assert len(message.splitlines()) == 1


def ids_ws(workspace):
    ws = workspace()
    repo = ws.root / "csaf-toolkit"
    for branch in ("feature/a", "feature/b"):
        git("branch", branch, cwd=repo)
    return ws, repo, ws.sys / ".orchestra" / "state.json"


def run_ids(ws, *args, check=True):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "ids", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    if check and r.returncode:
        raise AssertionError(f"orch ids {args} failed:\n{r.stdout}\n{r.stderr}")
    return r


def test_req288_command_id_on_another_branch(workspace):
    ws, repo, _ = ids_ws(workspace)
    commit(repo, "develop", "docs/security/ids.md", "REQ-12\n")
    commit(repo, "feature/a", "docs/security/model.md", "REQ-13\n")
    commit(repo, "feature/b", "openspec/x.md", "REQ-999\n")
    r = run_ids(ws, "REQ-", "--count", "2", "--repo", "csaf-toolkit")
    assert r.stdout.splitlines() == ["REQ-14", "REQ-15"]


def test_req288_example_ids_beyond_the_sequence(workspace):
    ws, repo, _ = ids_ws(workspace)
    sequence = " ".join(f"REQ-{n}" for n in range(1, 293))
    commit(repo, "develop", "docs/security/ids.md", sequence + "\n")
    commit(repo, "develop", "docs/adr/0001-x.md", "REQ-999 REQ-999999\n")
    git("branch", "-f", "main", "develop", cwd=repo)
    assert run_ids(ws, "REQ-", "--repo", "csaf-toolkit").stdout == "REQ-293\n"


@pytest.mark.parametrize("second,expected", [(140, "REQ-141"), (141, "REQ-41")])
def test_req288_gap_bounds(workspace, second, expected):
    ws, repo, _ = ids_ws(workspace)
    commit(repo, "feature/a", "docs/security/ids.md", "REQ-40\n")
    commit(repo, "feature/b", "docs/security/ids.md", f"REQ-{second}\n")
    assert run_ids(ws, "REQ-", "--repo", "csaf-toolkit").stdout == expected + "\n"


def test_req288_command_adr_padding_from_file_name(workspace):
    ws, repo, _ = ids_ws(workspace)
    commit(repo, "feature/a", "docs/adr/0007-x.md", "No id here.\n")
    assert run_ids(ws, "ADR-", "--repo", "csaf-toolkit").stdout == "ADR-0008\n"


def test_req288_concurrent_calls_get_distinct_ids(workspace):
    ws, repo, _ = ids_ws(workspace)
    commit(repo, "develop", "docs/security/ids.md", "R-4\n")
    cmd = [
        sys.executable,
        "-m",
        "beads_orch",
        "ids",
        "R-",
        "--count",
        "3",
        "--repo",
        "csaf-toolkit",
    ]
    procs = [
        subprocess.Popen(cmd, cwd=ws.sys, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(2)
    ]
    outs = [p.communicate(timeout=60) for p in procs]
    assert [p.returncode for p in procs] == [0, 0]
    got = sorted(int(line[2:]) for out, _ in outs for line in out.splitlines())
    assert got == [5, 6, 7, 8, 9, 10]


def test_req289_command_proposal_ids_stay_reserved_until_merged(workspace):
    ws, repo, _ = ids_ws(workspace)
    assert run_ids(ws, "ADR-", "--repo", "csaf-toolkit").stdout == "ADR-0001\n"
    commit(repo, "develop", "docs/adr/0050-x.md", "x\n")
    assert run_ids(ws, "ADR-", "--repo", "csaf-toolkit").stdout == "ADR-0051\n"
    assert run_ids(ws, "ADR-", "--repo", "csaf-toolkit").stdout == "ADR-0052\n"
    commit(repo, "develop", "docs/adr/0052-y.md", "y\n")
    assert run_ids(ws, "ADR-", "--repo", "csaf-toolkit").stdout == "ADR-0053\n"
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text())
    assert [k for k in state["ids"] if k.startswith("csaf-toolkit:ADR-")] == [
        "csaf-toolkit:ADR-0053"
    ]


def test_req290_command_repo_without_id_paths(workspace):
    ws, _, state = ids_ws(workspace)
    r = run_ids(ws, "REQ-", "--repo", "csaf-pipeline", check=False)
    assert r.returncode == 2
    assert r.stderr.strip() == (
        "orch ids: repo csaf-pipeline configures no adr_dir or security_dir"
    )
    assert r.stdout == ""
    assert not state.exists()


def test_req366_ids_ignore_a_legacy_decisions_file(repo, monkeypatch):
    repo_cfg = {**C.repos["db"], "decisions_file": "docs/decisions.md"}
    monkeypatch.setattr(C, "repos", {"db": repo_cfg}, raising=False)
    commit(repo, "develop", "docs/decisions.md", "REQ-77\n")
    assert gitops.id_scan("db", "REQ-") == {}
    monkeypatch.setattr(C, "repos", {"db": {"decisions_file": "docs/decisions.md"}}, raising=False)
    with pytest.raises(ValueError, match="configures no adr_dir or security_dir"):
        gitops.id_scan("db", "REQ-")


def test_req290_command_unreadable_branches(workspace):
    ws, repo, state = ids_ws(workspace)
    shutil.rmtree(repo / ".git")
    r = run_ids(ws, "REQ-", "--repo", "csaf-toolkit", check=False)
    assert r.returncode == 1
    assert "ids: cannot read the branches of csaf-toolkit: " in r.stderr
    assert r.stdout == ""
    assert not state.exists()


@pytest.mark.parametrize("args", [["REQ-"], ["REQ-", "--repo", "nope"]])
def test_req290_command_repo_selection_errors(workspace, args):
    ws, _, state = ids_ws(workspace)
    r = run_ids(ws, *args, check=False)
    assert r.returncode == 2
    assert r.stderr.startswith("orch ids: ")
    assert r.stdout == ""
    assert not state.exists()


SEED = {
    "ids": {"csaf-toolkit:REQ-2": {"ticket": "t", "at": "then"}},
    "tickets": {"csaf-toolkit:x": {"state": "open"}},
    "notified": ["n1"],
    "running": "marker",
}


@pytest.mark.parametrize(
    "prefix", ["--open-files-in-pager=touch x", "-e", "REQ-;x", "--x", "R.*", "REQ-$(id)"]
)
def test_req14_f_option_like_prefixes_change_nothing(workspace, prefix):
    ws, repo, state = ids_ws(workspace)
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps(SEED), encoding="utf-8")
    before = state.read_bytes()
    r = run_ids(ws, prefix, "--repo", "csaf-toolkit", check=False)
    assert r.returncode == 2
    assert r.stdout == ""
    assert state.read_bytes() == before
    assert not (ws.sys / "x").exists() and not (repo / "x").exists()


@pytest.mark.parametrize("count", ["21", "0", "x", "-1"])
def test_req14_f_bad_counts_change_nothing(workspace, count):
    ws, _, state = ids_ws(workspace)
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps(SEED), encoding="utf-8")
    before = state.read_bytes()
    r = run_ids(ws, "REQ-", f"--count={count}", "--repo", "csaf-toolkit", check=False)
    assert r.returncode == 2
    assert r.stdout == ""
    assert state.read_bytes() == before


@pytest.mark.parametrize(
    "escaped",
    [
        "\x1b[31mREQ-3 \x1b[31m REQ-5",
        "\x1b[31mREQ-5",
    ],
)
def test_req290_command_hostile_branch_content_yields_only_the_number(workspace, escaped):
    ws, repo, state = ids_ws(workspace)
    commit(repo, "feature/a", "docs/security/ids.md", "REQ-1234567 REQ-0000005\n")
    commit(repo, "feature/b", "docs/security/model.md", escaped + "\n")
    r = run_ids(ws, "REQ-", "--repo", "csaf-toolkit")
    assert r.stdout == "REQ-6\n"
    assert r.stderr == ""
    assert "\x1b" not in r.stdout + r.stderr


def test_req290_command_only_ids_changes_in_state(workspace):
    ws, _, state = ids_ws(workspace)
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps(SEED), encoding="utf-8")
    run_ids(ws, "REQ-", "--repo", "csaf-toolkit")
    after = json.loads(state.read_text(encoding="utf-8"))
    assert after.pop("ids").keys() == {"csaf-toolkit:REQ-2", "csaf-toolkit:REQ-3"}
    assert after == {k: v for k, v in SEED.items() if k != "ids"}


def test_req290_command_number_at_the_bound_is_refused_every_time(workspace):
    ws, repo, state = ids_ws(workspace)
    numbers = [*range(100, 999901, 100), 999999]
    commit(repo, "feature/a", "docs/security/ids.md", " ".join(f"REQ-{n}" for n in numbers) + "\n")
    errors = []
    for _ in range(2):
        r = run_ids(ws, "REQ-", "--repo", "csaf-toolkit", check=False)
        assert r.returncode == 1
        assert r.stdout == ""
        errors.append(r.stderr)
    assert errors[0] == errors[1] != ""
    assert "no REQ- ids of 6 digits left in csaf-toolkit" in errors[0]
    assert not state.exists()


def test_req288_hostile_branch_ids_do_not_move_the_sequence(workspace):
    ws, repo, _ = ids_ws(workspace)
    commit(
        repo, "develop", "docs/security/ids.md", " ".join(f"REQ-{n}" for n in range(1, 6)) + "\n"
    )
    for n in range(1, 4):
        commit(repo, "develop", f"docs/adr/{n:04d}-real.md", "A decision.\n")
    commit(repo, "feature/a", "docs/security/model.md", "REQ-999999\n")
    commit(repo, "feature/a", "docs/adr/999999-x.md", "ADR-999999\n")
    req = run_ids(ws, "REQ-", "--repo", "csaf-toolkit")
    adr = run_ids(ws, "ADR-", "--repo", "csaf-toolkit")
    assert (req.stdout, req.stderr) == ("REQ-6\n", "")
    assert (adr.stdout, adr.stderr) == ("ADR-0004\n", "")
