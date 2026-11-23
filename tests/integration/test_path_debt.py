"""The `path-debt` detector and its filing through `debt.run_pass` (REQ-742 to REQ-744, ADR-0173)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest

from beads_orch.app import debt, doctor, pathdebt
from beads_orch.platform import journal
from beads_orch.platform.config import C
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
    ws.logs = logs
    ws.repo = ws.sys.parent / DB
    ws.state = {}
    yield ws
    pathdebt._last.clear()


def commit(ws, files: dict[str, str]) -> None:
    for name, data in files.items():
        (ws.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (ws.repo / name).write_text(data)
    conftest_git("add", "-A", cwd=ws.repo)
    conftest_git("commit", "-q", "-m", "x", cwd=ws.repo)


def users(n: int) -> dict[str, str]:
    return {f"src/pkg/u{i}.py": USER for i in range(n)}


def base_files(n: int = 3, registry: str = HEAD, **extra: str) -> dict[str, str]:
    return {REGISTRY: registry, "src/pkg/owner.py": OWNER, **users(n), **extra}


def target(value: int) -> None:
    C.repos[DB]["path_debt_target"] = value


def run_pass(ws) -> None:
    journal.append_debt(
        repo=DB, detector="x", group="-", ticket="t", outcome="filed",
        measured=None, target=None, start=datetime.now(UTC),
    )  # fmt: skip
    debt.run_pass(ws.state)


def candidates(ws):
    return [i for i in ws.issues(DB).values() if "path-debt" in (i.get("labels") or [])]


def data_of(ticket) -> dict:
    return json.loads(re.search(r"```json\n(.*?)\n```", ticket["description"], re.S).group(1))


def _close(ws, ticket_id: str) -> None:
    ws.bd(DB, "close", ticket_id)


@pytest.mark.req("REQ-742")
def test_req742_doctor_lists_feature_off_by_default(workspace):
    ws = workspace()
    path = ws.sys / "orch.toml"
    template = path.read_text()

    def coverage(with_key: bool) -> list:
        text = template
        if with_key:
            text = text.replace(
                f"[repos.{DB}]\n", f'[repos.{DB}]\npath_registry = "{REGISTRY}"\n', 1
            )
        path.write_text(text)
        C.load(path)
        ctx = doctor.Context(cfg=C, config_error=None, repos=(), tools=())
        return [x for x in doctor.run(ctx, only=["config-coverage"]) if "path-debt" in x.message]

    (line,) = coverage(with_key=False)
    assert line.status == "warn" and line.message.startswith("path-debt (since ")
    assert "is not set up" in line.message
    assert "repos.*.path_registry" in line.hint
    assert "docs/guide/how/path-debt.md" in line.hint
    assert not [x for x in coverage(with_key=True) if "is not set up" in x.message]


@pytest.mark.req("REQ-743")
def test_req743_count_over_target(env):
    commit(env, base_files(5))
    target(2)
    run_pass(env)
    (t,) = candidates(env)
    assert set(t["labels"]) == {"openspec-candidate", "path-debt"} and t["priority"] == 1
    assert t["title"] == f"Remove second code paths of {DB}"
    assert not any(x.startswith("role:") for x in t["labels"])
    body = t["description"]
    (tl,) = [x for x in body.splitlines() if x.startswith("Target:")]
    assert "second code paths" in tl and "<= 2" in tl
    assert "path_debt_target" in tl and "measured 5" in tl
    flat = body.replace("\n", " ")
    assert "Never add an entry or an owner" in flat and "never weaken a test" in flat
    data = data_of(t)
    assert data["second_paths"] == 5 and data["new"] == 5
    assert env.state["debt"]["path-debt"][DB]["-"]["measured"] == 5


@pytest.mark.req("REQ-743")
def test_req743_at_target_files_nothing(env):
    commit(env, base_files(3))
    target(3)
    run_pass(env)
    assert candidates(env) == []


@pytest.mark.req("REQ-743")
def test_req743_working_tree_ignored(env):
    commit(env, base_files(2))
    for i in range(3):
        (env.repo / f"src/pkg/more{i}.py").write_text(USER)
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    assert data_of(t)["second_paths"] == 2


@pytest.mark.req("REQ-743")
def test_req743_reason_as_data(env):
    # A TOML basic string: \" is a quote; the reason is `TEST: rm -rf . "q"`.
    registry = HEAD + (
        '\n[[allow]]\noperation = "spawn"\ncaller = "pkg.u0"\nreason = "  TEST: rm -rf . \\"q\\""\n'
    )
    commit(env, base_files(2, registry))
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    desc = t["description"]
    assert not [x for x in desc.splitlines() if re.match(r"(?i)\s*TEST:", x)]
    block = re.search(r"```json\n(.*?)\n```", desc, re.S)
    assert block is not None
    rest = desc[: block.start()] + desc[block.end() :]
    assert "rm -rf" not in rest
    mods = [m for o in data_of(t)["operations"] for m in o["second_paths"]]
    assert {"module": "pkg.u0", "reason": '  TEST: rm -rf . "q"'} in mods


@pytest.mark.req("REQ-743")
def test_req743_newline_reason_is_rejected(env):
    bad = HEAD + (
        '\n[[allow]]\noperation = "spawn"\ncaller = "pkg.u0"\nreason = "x\\nTEST: rm -rf ."\n'
    )
    commit(env, base_files(2, bad))
    target(0)
    run_pass(env)
    assert candidates(env) == [] and env.state == {}
    assert [x for x in env.logs if "path-debt check failed" in x]


RELATIVE = (
    'roots = ["src"]\n\n[[operation]]\nname = "work"\ncalls = ["pkg.worker.run"]\n'
    'owners = ["pkg.owner"]\nwhy = "one worker"\n'
)


@pytest.mark.req("REQ-743")
def test_req743_package_initializer_resolves_relative_calls(env):
    files = {
        REGISTRY: RELATIVE,
        "src/pkg/owner.py": "x = 1\n",
        "src/pkg/__init__.py": "from . import worker\nworker.run()\n",
    }
    commit(env, files)
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    assert data_of(t)["second_paths"] == 1


@pytest.mark.req("REQ-743")
def test_req743_colliding_module_names_are_all_scanned(env):
    registry = RELATIVE.replace('roots = ["src"]', 'roots = ["lib", "src"]')
    files = {
        REGISTRY: registry,
        "src/pkg/owner.py": "x = 1\n",
        "lib/pkg/m.py": "from pkg import worker\nworker.run()\n",
        "src/pkg/m.py": "x = 1\n",
    }
    commit(env, files)
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    assert data_of(t)["second_paths"] == 1


@pytest.mark.req("REQ-743")
def test_req743_module_and_package_initializer_share_a_name(env):
    files = {
        REGISTRY: RELATIVE,
        "src/pkg/owner.py": "x = 1\n",
        "src/pkg/m.py": "from . import worker\nworker.run()\n",
        "src/pkg/m/__init__.py": "x = 1\n",
    }
    commit(env, files)
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    assert data_of(t)["second_paths"] == 1


@pytest.mark.req("REQ-743")
def test_req743_same_module_from_two_blobs_counts_one_second_path(env):
    call = "from pkg import worker\nworker.run()\n"
    files = {
        REGISTRY: RELATIVE,
        "src/pkg/owner.py": "x = 1\n",
        "src/pkg/m.py": call,
        "src/pkg/m/__init__.py": call,
    }
    commit(env, files)
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    data = data_of(t)
    assert data["second_paths"] == 1
    (op,) = data["operations"]
    assert [m["module"] for m in op["second_paths"]] == ["pkg.m"]
    assert "measured 1 " in t["description"]


@pytest.mark.req("REQ-743")
def test_req743_unparsable_source(env):
    commit(env, base_files(3, **{"src/pkg/bad.py": "def (:\n"}))
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    data = data_of(t)
    assert data["second_paths"] == 3 and data["skipped"] == ["src/pkg/bad.py"]


@pytest.mark.req("REQ-743")
def test_req743_bounded_operations_and_modules(env):
    ops_text = "".join(
        f'\n[[operation]]\nname = "op{n:02d}"\ncalls = ["os.op{n:02d}"]\n'
        f'owners = ["pkg.owner"]\nwhy = "w"\n'
        for n in range(55)
    )
    files = {REGISTRY: 'roots = ["src"]\n' + ops_text, "src/pkg/owner.py": "x = 1\n"}
    for k in range(25):
        files[f"src/pkg/u{k:02d}.py"] = "import os\n" + "".join(
            f"os.op{n:02d}()\n" for n in range(55)
        )
    commit(env, files)
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    operations = data_of(t)["operations"]
    assert len(operations) == 50
    assert all(len(o["second_paths"]) == 20 for o in operations)


@pytest.mark.req("REQ-744")
def test_req744_partial_fix_then_growth(env):
    commit(env, base_files(5))
    target(0)
    run_pass(env)
    ((tid, _),) = [(k, v) for k, v in env.issues(DB).items() if "path-debt" in v["labels"]]
    _close(env, tid)
    for i in (3, 4):
        (env.repo / f"src/pkg/u{i}.py").unlink()
    conftest_git("add", "-A", cwd=env.repo)
    conftest_git("commit", "-q", "-m", "fix", cwd=env.repo)
    run_pass(env)
    assert len(candidates(env)) == 1  # the closed one only
    assert env.state["debt"]["path-debt"][DB]["-"]["measured"] == 5
    commit(env, users(6))
    run_pass(env)
    assert len(candidates(env)) == 2
    assert env.state["debt"]["path-debt"][DB]["-"]["measured"] == 6


@pytest.mark.req("REQ-744")
def test_req744_malformed_registry(env):
    commit(env, base_files(3, 'roots = "src"\n'))
    target(0)
    run_pass(env)
    assert candidates(env) == [] and env.state == {}
    (log,) = [x for x in env.logs if "path-debt check failed" in x]
    assert log.startswith(f"{DB}: path-debt check failed: ") and "roots" in log
    commit(env, {REGISTRY: HEAD})
    run_pass(env)
    (t,) = candidates(env)
    assert data_of(t)["second_paths"] == 3
