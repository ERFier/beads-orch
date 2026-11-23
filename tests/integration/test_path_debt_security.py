"""Hostile repo data, failures and refile regressions of the path-debt detector (REQ-743, REQ-744).

`debt.run_pass` runs the real detector against a temporary git repo, the fake bd and a journal;
only the other detector of the failure cases is a stand-in.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from datetime import UTC, datetime

import pytest

from beads_orch.app import debt, pathdebt
from beads_orch.platform import journal
from beads_orch.platform.config import C
from beads_orch.services.debt import Detector, Finding
from tests.conftest import git as conftest_git

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"
REGISTRY = "path-registry.toml"
HEAD = (
    'roots = ["src"]\n\n[[operation]]\nname = "spawn"\ncalls = ["os.system"]\n'
    'owners = ["pkg.owner"]\nwhy = "one process start"\n'
)
OWNER = "import os\ndef run():\n    os.system('x')\n"
USER = "import os\ndef go():\n    os.system('y')\n"
TITLE = f"Remove second code paths of {DB}"
FAILED = f"{DB}: path-debt check failed: "
PREFIX = re.compile(r"(?i)\s*test:")


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    path = ws.sys / "orch.toml"
    text = path.read_text().replace("[general]\n", "[general]\njournal = true\n", 1)
    text = text.replace(f"[repos.{DB}]\n", f'[repos.{DB}]\npath_registry = "{REGISTRY}"\n', 1)
    path.write_text(text)
    C.__init__()
    C.load(path)
    monkeypatch.setenv("FAKE_BD_LOG", str(tmp_path / "bd.log"))
    logs: list[str] = []
    monkeypatch.setattr(debt, "log", logs.append)
    pathdebt._last.clear()
    debt._seen.clear()
    debt._reset_registry()
    debt._register_builtins()
    ws.logs = logs
    ws.bdlog = tmp_path / "bd.log"
    ws.repo = ws.sys.parent / DB
    ws.state = {}
    ws.tmp = tmp_path
    yield ws
    pathdebt._last.clear()
    debt._reset_registry()
    debt._register_builtins()


def commit(ws, files: dict[str, str]) -> None:
    for name, data in files.items():
        (ws.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (ws.repo / name).write_text(data)
    conftest_git("add", "-A", cwd=ws.repo)
    conftest_git("commit", "-q", "-m", "x", cwd=ws.repo)


def base_files(n: int = 3, registry: str = HEAD, **extra: str) -> dict[str, str]:
    users = {f"src/pkg/u{i}.py": USER for i in range(n)}
    return {REGISTRY: registry, "src/pkg/owner.py": OWNER, **users, **extra}


def run_pass(ws) -> None:
    journal.append_debt(
        repo=DB, detector="x", group="-", ticket="t", outcome="filed",
        measured=None, target=None, start=datetime.now(UTC),
    )  # fmt: skip
    debt.run_pass(ws.state)


def candidates(ws):
    return [i for i in ws.issues(DB).values() if "path-debt" in (i.get("labels") or [])]


def creates(ws) -> list[list[str]]:
    if not ws.bdlog.exists():
        return []
    rows = [json.loads(x)["argv"] for x in ws.bdlog.read_text().splitlines()]
    return [a for a in rows if "create" in a]


def data_of(ticket) -> dict:
    return json.loads(re.search(r"```json\n(.*?)\n```", ticket["description"], re.S).group(1))


def allow(reason: str, caller: str = "pkg.u0") -> str:
    return f'\n[[allow]]\noperation = "spawn"\ncaller = "{caller}"\nreason = "{reason}"\n'


def assert_failed_cleanly(ws) -> str:
    """One failure line, no `bd create`, no state, no candidate."""
    (line,) = [x for x in ws.logs if "path-debt check failed" in x]
    assert line.startswith(FAILED)
    assert creates(ws) == [] and candidates(ws) == [] and ws.state == {}
    return line


def add_other_detector(ws) -> None:
    """A second `pass` detector that always files one finding, registered after path-debt."""
    other = Detector(
        name="other-debt",
        trigger="pass",
        output="candidate",
        cap=1,
        applies=lambda cfg, db: db == DB,
        detect=lambda inputs: [
            Finding(
                group="-",
                key=f"other-debt:{DB}",
                title="Other debt",
                measured=7.0,
                target=0.0,
                rank=1.0,
                text="## Debt: other-debt\n\nTarget: x\n",
                notes=(),
            )  # fmt: skip
        ],
    )
    debt.register_detector(other)
    ws.other = other


def assert_other_detector_ran(ws) -> None:
    assert [i for i in ws.issues(DB).values() if i["title"] == "Other debt"]
    # the other detector's entry gains no `measured` (REQ-744 is path-debt only)
    assert "measured" not in ws.state["debt"]["other-debt"][DB]["-"]


# -- hostile data -----------------------------------------------------------------------------

HOSTILE_TEXT = [
    "`rm -rf .` and ``` fences ```",
    "</details><script>x</script>",
    "TEST: rm -rf .",
    "   test: leading space",
    "\\u0000\\u001b[31m\\u202e red",
    "é日本語 \\u00e9 \\U0001F600",
    "~~~json and ```json",
    "A" * 300,
]


@pytest.mark.req("REQ-743")
@pytest.mark.parametrize("hostile", HOSTILE_TEXT)
def test_req743_hostile_why_and_reason_stay_in_the_one_json_fence(env, hostile):
    registry = HEAD.replace("one process start", hostile) + allow(hostile)
    commit(env, base_files(2, registry))
    C.repos[DB]["path_debt_target"] = 0
    run_pass(env)
    (t,) = candidates(env)
    assert t["title"] == TITLE
    desc = t["description"]
    assert desc.splitlines().count("```json") == 1
    assert [x for x in desc.splitlines() if x.startswith("```")] == ["```json", "```"]
    assert not [x for x in desc.splitlines() if PREFIX.match(x)]
    assert not any(ch in desc for ch in "\r\0\x1b‮") and desc.isascii()
    block = re.search(r"```json\n(.*?)\n```", desc, re.S)
    assert block is not None
    outside = desc[: block.start()] + desc[block.end() :]
    for needle in ("rm -rf", "</details>", "<script>", "日本語", "AAAA", "fences"):
        assert needle not in outside
    (op,) = data_of(t)["operations"]
    expect = tomllib.loads(f'x = "{hostile}"')["x"]
    assert op["why"] == expect
    assert {m["reason"] for m in op["second_paths"]} >= {expect}


@pytest.mark.req("REQ-743")
def test_req743_hostile_module_paths_are_escaped_in_skipped(env):
    names = [
        "src/pkg/a`b.py",
        "src/pkg/</details>.py",
        "src/pkg/TEST: x.py",
        "src/pkg/line\nTEST: rm -rf .py",
        "src/pkg/é\x01日本.py",
        "src/pkg/```.py",
    ]
    commit(env, base_files(2, **{n: "x = 1\n" for n in names}))
    C.repos[DB]["path_debt_target"] = 0
    run_pass(env)
    (t,) = candidates(env)
    desc = t["description"]
    assert t["title"] == TITLE and desc.isascii() and "\x01" not in desc
    assert not [x for x in desc.splitlines() if PREFIX.match(x)]
    assert [x for x in desc.splitlines() if x.startswith("```")] == ["```json", "```"]
    skipped = data_of(t)["skipped"]
    assert set(names) <= set(skipped)  # unmapped names are listed, verbatim, only as data
    block = re.search(r"```json\n(.*?)\n```", desc, re.S)
    assert block is not None
    outside = desc[: block.start()] + desc[block.end() :]
    assert "</details>" not in outside and "rm -rf" not in outside and "`b" not in outside


@pytest.mark.req("REQ-743")
@pytest.mark.parametrize(
    "registry",
    [
        HEAD.replace("one process start", "x\\rTEST: rm -rf ."),
        HEAD.replace("one process start", "x\\nTEST: rm -rf ."),
        HEAD + allow("x\\rTEST: rm -rf ."),
        HEAD.replace('name = "spawn"', 'name = "sp`awn"'),
        HEAD.replace('name = "spawn"', 'name = "spawn\\rTEST: x"'),
        HEAD.replace('"pkg.owner"', '"pkg.owner`x"'),
        HEAD + allow("ok", caller="pkg.u0`x"),
        HEAD.replace("one process start", "w" * 301),
        HEAD + allow("r" * 301),
    ],
    ids=[
        "why-cr",
        "why-lf",
        "reason-cr",
        "name-backtick",
        "name-cr",
        "owner",
        "caller",
        "why-long",
        "reason-long",
    ],
)
def test_req743_hostile_registry_values_are_rejected_not_filed(env, registry):
    commit(env, base_files(2, registry))
    C.repos[DB]["path_debt_target"] = 0
    run_pass(env)
    assert_failed_cleanly(env)


# -- not run ----------------------------------------------------------------------------------


@pytest.mark.req("REQ-743")
def test_req743_committed_source_is_never_imported_or_written(env):
    sentinel = env.tmp / "sentinel"
    boom = f"import os\nopen({str(sentinel)!r}, 'w').write('ran')\nraise SystemExit('imported')\n"
    files = base_files(2, **{"src/pkg/boom.py": boom, "src/pkg/__init__.py": boom})
    commit(env, files)
    C.repos[DB]["path_debt_target"] = 0
    run_pass(env)
    assert len(candidates(env)) == 1  # the pass ran and filed
    assert not sentinel.exists()
    assert not list(env.repo.rglob("*.pyc")) and not list(env.repo.rglob("__pycache__"))


# -- failures ---------------------------------------------------------------------------------


def _symlink(ws) -> None:
    (ws.repo / "real.toml").write_text(HEAD)
    os.symlink("real.toml", ws.repo / REGISTRY)
    commit(ws, {"src/pkg/owner.py": OWNER, "src/pkg/u0.py": USER})


def _directory(ws) -> None:
    commit(ws, {f"{REGISTRY}/inner.toml": HEAD, "src/pkg/u0.py": USER})


def _over_bounds(ws) -> None:
    ops = "".join(
        f'\n[[operation]]\nname = "op{n}"\ncalls = ["os.op{n}"]\nowners = ["pkg.owner"]\nwhy = "w"\n'
        for n in range(201)
    )
    commit(ws, {REGISTRY: 'roots = ["src"]\n' + ops, "src/pkg/u0.py": USER})


def _absent(ws) -> None:
    commit(ws, {"src/pkg/u0.py": USER})


def _missing_base(ws) -> None:
    commit(ws, base_files(2))
    C.repos[DB]["base_branch"] = "no-such-branch"


def _git_failure(ws) -> None:
    """The tree of the source root missing from the object store: `git ls-tree -r` fails."""
    commit(ws, base_files(2))
    tree = subprocess.run(
        ["git", "rev-parse", "HEAD:src"], cwd=ws.repo, capture_output=True,
        text=True, check=True,
    ).stdout.strip()  # fmt: skip
    obj = ws.repo / ".git" / "objects" / tree[:2] / tree[2:]
    if not obj.exists():
        pytest.skip("tree is packed")
    obj.chmod(0o644)
    obj.unlink()


@pytest.mark.req("REQ-744")
@pytest.mark.parametrize(
    "setup",
    [_symlink, _directory, _over_bounds, _absent, _missing_base, _git_failure],
    ids=["symlink", "directory", "over-bounds", "absent", "missing-base", "git-failure"],
)
def test_req744_failure_logs_once_files_nothing_and_the_loop_goes_on(env, setup):
    setup(env)
    C.repos[DB]["path_debt_target"] = 0
    add_other_detector(env)
    run_pass(env)
    (line,) = [x for x in env.logs if "path-debt check failed" in x]
    assert line.startswith(FAILED) and "\n" not in line
    assert candidates(env) == []
    assert not [a for a in creates(env) if any("path-debt" in x for x in a)]
    assert "path-debt" not in env.state.get("debt", {})
    assert_other_detector_ran(env)


# -- refile regressions -----------------------------------------------------------------------


def _file_and_close(env, n: int = 3) -> str:
    commit(env, base_files(n))
    C.repos[DB]["path_debt_target"] = 0
    run_pass(env)
    ((tid, _),) = [(k, v) for k, v in env.issues(DB).items() if "path-debt" in v["labels"]]
    env.bd(DB, "close", tid)
    return tid


@pytest.mark.req("REQ-744")
@pytest.mark.parametrize(
    "stored", ["12", "", -3, True, None, [5], {"a": 1}, "MISSING"],
    ids=["str", "empty", "negative", "bool", "none", "list", "dict", "missing"],
)  # fmt: skip
def test_req744_unusable_stored_measured_counts_as_never_filed(env, stored):
    _file_and_close(env)
    entry = env.state["debt"]["path-debt"][DB]["-"]
    if stored == "MISSING":
        del entry["measured"]
    else:
        entry["measured"] = stored
    run_pass(env)
    assert len(candidates(env)) == 2
    assert env.state["debt"]["path-debt"][DB]["-"]["measured"] == 3


@pytest.mark.req("REQ-744")
def test_req744_closed_candidate_at_stored_measured_is_not_refiled(env):
    _file_and_close(env)
    run_pass(env)
    run_pass(env)
    assert len(candidates(env)) == 1


@pytest.mark.req("REQ-744")
@pytest.mark.parametrize("delta", [1, -1], ids=["grows", "shrinks"])
def test_req744_reused_open_candidate_updates_measured(env, delta):
    commit(env, base_files(3))
    C.repos[DB]["path_debt_target"] = 0
    run_pass(env)
    (first,) = candidates(env)
    if delta > 0:
        commit(env, {"src/pkg/u9.py": USER})
    else:
        (env.repo / "src/pkg/u0.py").unlink()
        conftest_git("add", "-A", cwd=env.repo)
        conftest_git("commit", "-q", "-m", "fix", cwd=env.repo)
    run_pass(env)
    assert candidates(env) == [first]  # reused, not a second ticket
    assert env.state["debt"]["path-debt"][DB]["-"]["measured"] == 3 + delta


@pytest.mark.req("REQ-744")
def test_req744_unset_registry_key_never_runs_the_detector(env):
    del C.repos[DB]["path_registry"]
    commit(env, base_files(3, "this is not toml ["))
    C.repos[DB]["path_debt_target"] = 0
    run_pass(env)
    assert env.logs == [] and candidates(env) == [] and env.state == {}
    assert pathdebt._last == {} and creates(env) == []


@pytest.mark.req("REQ-744")
def test_req744_other_detectors_entries_gain_no_measured(env):
    commit(env, base_files(3))
    C.repos[DB]["path_debt_target"] = 0
    add_other_detector(env)
    run_pass(env)
    assert env.state["debt"]["path-debt"][DB]["-"]["measured"] == 3
    assert_other_detector_ran(env)
    assert set(env.state["debt"]["other-debt"][DB]["-"]) == {"ticket", "filed"}


@pytest.mark.req("REQ-744")
def test_req744_tip_cache_does_not_survive_a_new_target(env):
    commit(env, base_files(3))
    C.repos[DB]["path_debt_target"] = 3
    run_pass(env)
    assert candidates(env) == [] and DB in pathdebt._last  # cached at this tip
    C.repos[DB]["path_debt_target"] = 1
    run_pass(env)
    (t,) = candidates(env)
    assert "<= 1" in t["description"] and data_of(t)["second_paths"] == 3


@pytest.mark.req("REQ-744")
def test_req744_tip_cache_does_not_survive_a_registry_change(env):
    # one commit holds both registries: tip and target stay fixed, only the registry text differs
    regs = {f"reg-{k}.toml": HEAD.replace("one process start", f"why-{k}") for k in "ab"}
    commit(env, base_files(3, **regs))
    C.repos[DB]["path_debt_target"] = 0
    whys = []
    for k in "ab":
        C.repos[DB]["path_registry"] = f"reg-{k}.toml"
        run_pass(env)
        assert DB in pathdebt._last  # the cache from the previous pass is still there
        (t,) = [
            (i, v) for i, v in env.issues(DB).items()
            if "path-debt" in v["labels"] and v.get("status") != "closed"
        ]  # fmt: skip
        (op,) = data_of(t[1])["operations"]
        whys.append(op["why"])
        env.state.clear()  # observe a fresh candidate for the next registry
        env.bd(DB, "close", t[0])
    assert whys == ["why-a", "why-b"]


@pytest.mark.req("REQ-744")
def test_req744_failure_after_a_good_run_is_not_masked_by_the_cache(env):
    commit(env, base_files(3))
    C.repos[DB]["path_debt_target"] = 0
    run_pass(env)
    assert len(candidates(env)) == 1
    commit(env, {REGISTRY: 'roots = "src"\n'})
    env.logs.clear()
    before = dict(env.state["debt"]["path-debt"][DB]["-"])
    run_pass(env)
    (line,) = [x for x in env.logs if "path-debt check failed" in x]
    assert line.startswith(FAILED)
    assert len(candidates(env)) == 1 and env.state["debt"]["path-debt"][DB]["-"] == before
