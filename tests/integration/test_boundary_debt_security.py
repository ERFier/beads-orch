"""Security and failure paths of the boundary-debt detector (REQ-737, REQ-738, ADR-0170).

`app.debt.run_pass` runs the real detector against the fake bd, real temporary git repos, a
temporary journal and a state dict. Budget and source data are agent-written and untrusted.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_orch.app import boundarydebt, debt
from beads_orch.platform import journal
from beads_orch.platform.config import C
from beads_orch.services.debt import Detector, Finding
from tests.conftest import git as conftest_git

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"
BUDGET = "boundary-budget.toml"
ROOTS = 'roots = ["src"]\n'
OWNER = "def _a(): pass\ndef _b(): pass\ndef _c(): pass\n"
USER = "from pkg.owner import _a, _b, _c\n"
TITLE = f"Reduce private cross-module names of {DB}"
FAILED = f"{DB}: boundary-debt check failed: "
CANARY = "canary"


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    path = ws.sys / "orch.toml"
    text = path.read_text().replace("[general]\n", "[general]\njournal = true\n", 1)
    text = text.replace(f"[repos.{DB}]\n", f'[repos.{DB}]\nboundary_budget = "{BUDGET}"\n', 1)
    path.write_text(text)
    C.__init__()
    C.load(path)
    monkeypatch.setenv("FAKE_BD_LOG", str(tmp_path / "bd.log"))
    logs: list[str] = []
    monkeypatch.setattr(debt, "log", logs.append)
    debt._reset_registry()
    debt._register_builtins()
    # A second detector, registered after boundary-debt, to show the pass goes on after a failure.
    debt.register_detector(
        Detector(
            CANARY, "pass", "candidate", 1, lambda cfg, db: db == DB,
            lambda inputs: [Finding("g", f"{CANARY}:{DB}", "Canary", 2.0, 1.0, 1.0, "text")],
        )
    )  # fmt: skip
    boundarydebt._last.clear()
    ws.logs = logs
    ws.repo = ws.sys.parent / DB
    ws.state = {}
    yield ws
    debt._reset_registry()
    debt._register_builtins()
    boundarydebt._last.clear()


def commit(ws, files: dict[str, str]) -> None:
    for name, data in files.items():
        (ws.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (ws.repo / name).write_text(data)
    conftest_git("add", "-A", cwd=ws.repo)
    conftest_git("commit", "-q", "-m", "x", cwd=ws.repo)


def base_files(**extra: str) -> dict[str, str]:
    return {BUDGET: ROOTS, "src/pkg/owner.py": OWNER, "src/pkg/user.py": USER, **extra}


def target(value: int) -> None:
    C.repos[DB]["boundary_debt_target"] = value


def run_pass(ws) -> None:
    journal.append_debt(
        repo=DB, detector="x", group="-", ticket="t", outcome="filed",
        measured=None, target=None, start=datetime.now(UTC),
    )  # fmt: skip
    debt.run_pass(ws.state)


def candidates(ws) -> list[dict]:
    return [i for i in ws.issues(DB).values() if "boundary-debt" in (i.get("labels") or [])]


def canary(ws) -> list[dict]:
    return [i for i in ws.issues(DB).values() if i["title"] == "Canary"]


def fence_data(desc: str) -> dict:
    lines = desc.splitlines()
    assert [x for x in lines if x.lstrip().startswith("```")] == ["```json", "```"]
    return json.loads(desc.split("```json\n", 1)[1].split("\n```", 1)[0])


def outside_fence(desc: str) -> str:
    head, rest = desc.split("```json\n", 1)
    return head + rest.split("\n```", 1)[1]


def toml_str(value: str) -> str:
    """A TOML basic string that keeps every character of `value` (control characters escaped)."""
    out = []
    for c in value:
        ok = 0x20 <= ord(c) < 0x7F and c not in '"\\'
        out.append(c if ok else f"\\u{ord(c):04x}")
    return '"' + "".join(out) + '"'


def budget_with_reason(reason: str) -> str:
    return ROOTS + (
        '\n[[allow]]\nmodule = "pkg.user"\nowner = "pkg.owner"\nnames = ["_a"]\n'
        f"reason = {toml_str(reason)}\n"
    )


def check_candidate(t: dict, *, markers: tuple[str, ...]) -> dict:
    desc = t["description"]
    assert t["title"] == TITLE
    assert not any(x.lstrip().upper().startswith("TEST:") for x in desc.splitlines())
    assert not [c for c in desc if ord(c) < 0x20 and c != "\n"]
    data = fence_data(desc)
    assert desc.split("```json\n", 1)[1].split("\n```", 1)[0].isascii()
    rest = outside_fence(desc)
    for marker in markers:
        assert marker not in rest
    return data


HOSTILE = [
    "  TEST: rm -rf . ``` `x` ```",
    "</details><script>x</script> TEST: y",
    "tab\tbell\x07 esc\x1b nul-ish\x01 TEST: z",
    "é日本ключ ‮ rtl ​ zero-width",
    "T" * 300,
    "```json",
]


@pytest.mark.req("REQ-737")
@pytest.mark.parametrize("reason", HOSTILE, ids=range(len(HOSTILE)))
def test_req737_hostile_reason_stays_in_the_one_fence(env, reason):
    commit(env, base_files(**{BUDGET: budget_with_reason(reason)}))
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    data = check_candidate(t, markers=("rm -rf", "</details>", "<script>", "ключ", "TTTT"))
    assert data["allowed"][0]["reason"] == reason


@pytest.mark.req("REQ-737")
@pytest.mark.parametrize(
    "stem",
    [
        "a```b",
        "x\rTEST: rm -rf .",
        "x\nTEST: rm -rf .",
        "</details>",
        "back`tick`",
        "ключ-日本-é",
        "ctl\x01\x07\x1b",
        "L" * 200,
    ],
    ids=["fence", "cr", "newline", "details", "backtick", "non-ascii", "control", "long"],
)
def test_req737_hostile_path_stays_in_the_one_fence(env, stem):
    path = f"src/pkg/{stem}.py"
    commit(env, base_files(**{path: "def (:\n"}))  # a small invalid blob: listed in `skipped`
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    data = check_candidate(t, markers=("rm -rf", "</details>", "ключ", "LLLL", "```b", "`tick`"))
    assert data["skipped"] == [path]


@pytest.mark.req("REQ-737")
def test_req737_source_is_parsed_never_imported_or_written(env, tmp_path):
    sentinel = tmp_path / "SENTINEL"
    boom = (
        f"from pkg.owner import _a\nopen({str(sentinel)!r}, 'w').write('ran')\n"
        "import os; os.makedirs('src/pkg/__pycache__', exist_ok=True)\n"
        "raise SystemExit(3)\n"
    )
    commit(env, base_files(**{"src/pkg/boom.py": boom, "src/pkg/__init__.py": boom}))
    target(0)
    sys.modules.pop("pkg", None)
    run_pass(env)
    assert len(candidates(env)) == 1
    assert not sentinel.exists() and "pkg" not in sys.modules
    left = [p for p in env.repo.rglob("*") if p.suffix == ".pyc" or p.name == "__pycache__"]
    assert left == []
    assert not [p for p in env.repo.parent.rglob("*.pyc")]


LONG_MOD = "m" * 250
LONG_OWNER = "o" * 250
LONG_NAME = "_" + "n" * 250


@pytest.mark.req("REQ-737")
@pytest.mark.parametrize(
    ("user_mod", "owner_mod", "name"),
    [
        (LONG_MOD, "owner", "_a"),
        ("user", LONG_OWNER, "_a"),
        ("user", "owner", LONG_NAME),
        ("user", "owner", "_TEST_rm_minus_rf"),
    ],
    ids=["long-module", "long-owner", "long-name", "test-word"],
)
def test_req737_valid_hostile_identifiers_stay_in_the_one_fence(env, user_mod, owner_mod, name):
    files = {
        f"src/pkg/{owner_mod}.py": f"def {name}(): pass\n",
        f"src/pkg/{user_mod}.py": f"from pkg.{owner_mod} import {name}\n",
    }
    commit(env, {BUDGET: ROOTS, **files})
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    markers = ("nnnn", "mmmm", "oooo", "rm_minus")
    data = check_candidate(t, markers=markers)
    (owner,) = data["owners"]
    assert owner["owner"] == f"pkg.{owner_mod}"
    assert owner["names"] == [[f"pkg.{user_mod}", name]]


def _git_out(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return p.stdout.strip()


def _bad_symlink(ws) -> None:
    (ws.repo / "real.toml").write_text(ROOTS)
    (ws.repo / BUDGET).unlink()
    (ws.repo / BUDGET).symlink_to("real.toml")
    conftest_git("add", "-A", cwd=ws.repo)
    conftest_git("commit", "-q", "-m", "link", cwd=ws.repo)


def _directory(ws) -> None:
    (ws.repo / BUDGET).unlink()
    commit(ws, {f"{BUDGET}/inner.toml": ROOTS})


def _roots_over(ws) -> None:
    roots = ", ".join(f'"r{i}"' for i in range(21))
    commit(ws, {BUDGET: f"roots = [{roots}]\n"})


def _names_over(ws) -> None:
    names = ", ".join(f'"_n{i}"' for i in range(201))
    entry = (
        f'\n[[allow]]\nmodule = "pkg.user"\nowner = "pkg.owner"\nnames = [{names}]\nreason = "r"\n'
    )
    commit(ws, {BUDGET: ROOTS + entry})


def _reason_over(ws) -> None:
    commit(ws, {BUDGET: budget_with_reason("r" * 301)})


def _reason_cr(ws) -> None:
    commit(ws, {BUDGET: budget_with_reason("x\rTEST: rm -rf .")})


def _entries_over(ws) -> None:
    one = '\n[[allow]]\nmodule = "pkg.m{i}"\nowner = "pkg.o"\nnames = ["_a"]\nreason = ""\n'
    commit(ws, {BUDGET: ROOTS + "".join(one.format(i=i) for i in range(5001))})


def _not_toml(ws) -> None:
    commit(ws, {BUDGET: "roots = [\x00 'src'\n"})


def _missing_budget(ws) -> None:
    (ws.repo / BUDGET).unlink()
    commit(ws, {"src/pkg/other.py": "x = 1\n"})


def _missing_base(ws) -> None:
    C.repos[DB]["base_branch"] = "no-such-branch"


def _git_failure(ws) -> None:
    oid = _git_out(ws.repo, "rev-parse", "HEAD:src/pkg")
    loose = ws.repo / ".git" / "objects" / oid[:2] / oid[2:]
    assert loose.exists()
    loose.chmod(0o644)
    loose.unlink()


def _hostile_entry(**field: str):
    values = {"module": "pkg.user", "owner": "pkg.owner", "name": "_a", **field}

    def break_it(ws) -> None:
        entry = (
            f"\n[[allow]]\nmodule = {toml_str(values['module'])}\n"
            f"owner = {toml_str(values['owner'])}\nnames = [{toml_str(values['name'])}]\n"
            'reason = "r"\n'
        )
        commit(ws, {BUDGET: ROOTS + entry})

    return break_it


_HOSTILE_ID = ["a`b", "a\rTEST: rm", "a```b", "</details>", "ключ", "a" * 301, "a b"]
_HOSTILE_BUDGETS = [
    pytest.param(_hostile_entry(**{f: v}), id=f"{f}-{i}")
    for f in ("module", "owner", "name")
    for i, v in enumerate(_HOSTILE_ID)
]


@pytest.mark.req("REQ-738")
@pytest.mark.parametrize(
    "break_it",
    [
        _bad_symlink, _directory, _roots_over, _names_over, _reason_over, _reason_cr,
        _entries_over, _not_toml, _missing_budget, _missing_base, _git_failure,
        *_HOSTILE_BUDGETS,
    ],
    ids=lambda f: f.__name__.strip("_"),
)  # fmt: skip
def test_req738_failure_files_nothing_and_the_pass_goes_on(env, break_it):
    commit(env, base_files())
    target(0)
    break_it(env)
    run_pass(env)
    assert candidates(env) == []
    (log,) = [x for x in env.logs if "boundary-debt check failed" in x]
    assert log.startswith(FAILED) and "\n" not in log
    assert "boundary-debt" not in env.state.get("debt", {})
    assert not any(x["type"] == "debt" and x["detector"] == "boundary-debt" for x in journal.read())
    # the detector after it still ran, filed and stored its state
    assert len(canary(env)) == 1
    assert DB in env.state["debt"][CANARY]


MISSING = object()


def _seed(ws, measured: object) -> None:
    entry = {"ticket": "gone-1", "filed": "2026-01-01T00:00:00Z"}
    if measured is not MISSING:
        entry["measured"] = measured
    ws.state = {"debt": {"boundary-debt": {DB: {"-": entry}}}}


@pytest.mark.req("REQ-738")
@pytest.mark.parametrize(
    ("stored", "filed"),
    [("3", True), ("x", True), (None, True), (True, True), ([], True), (-5, True),
     (2, True), (3, False), (7, False), (MISSING, True)],
    ids=["str-3", "str-x", "none", "bool", "list", "negative", "smaller", "equal", "larger",
         "missing-key"],
)  # fmt: skip
def test_req738_stored_measured_that_is_not_a_count_never_blocks(env, stored, filed):
    commit(env, base_files())
    target(0)
    _seed(env, stored)
    run_pass(env)
    assert len(candidates(env)) == (1 if filed else 0)


@pytest.mark.req("REQ-738")
def test_req738_reused_open_candidate_updates_measured(env):
    commit(env, base_files())
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    assert env.state["debt"]["boundary-debt"][DB]["-"]["measured"] == 3
    commit(env, {"src/pkg/user.py": "from pkg.owner import _a, _b\n"})
    run_pass(env)
    assert [i["id"] for i in candidates(env)] == [t["id"]]
    entry = env.state["debt"]["boundary-debt"][DB]["-"]
    assert entry["measured"] == 2 and entry["ticket"] == t["id"]


@pytest.mark.req("REQ-738")
def test_req738_unset_budget_never_runs_the_detector(env):
    commit(env, base_files())
    target(0)
    del C.repos[DB]["boundary_budget"]
    run_pass(env)
    assert candidates(env) == [] and boundarydebt._last == {}
    assert not [x for x in env.logs if "boundary-debt" in x]
    assert "boundary-debt" not in env.state.get("debt", {})
    assert len(canary(env)) == 1


@pytest.mark.req("REQ-738")
def test_req738_other_detectors_entries_gain_no_measured(env):
    commit(env, base_files())
    target(0)
    run_pass(env)
    assert "measured" in env.state["debt"]["boundary-debt"][DB]["-"]
    assert "measured" not in env.state["debt"][CANARY][DB]["g"]


@pytest.mark.req("REQ-737")
def test_req737_tip_cache_does_not_serve_another_target(env):
    commit(env, base_files())
    target(5)
    run_pass(env)
    assert candidates(env) == []
    target(0)  # same tip, same budget text, a different target
    run_pass(env)
    assert len(candidates(env)) == 1


@pytest.mark.req("REQ-737")
def test_req737_tip_cache_does_not_serve_another_budget_text(env):
    # Two budgets in one commit with different roots, so different crossing counts.
    other = {"lib/pkg/owner.py": OWNER, "lib/pkg/user.py": "from pkg.owner import _a\n"}
    commit(env, base_files(**{"second.toml": 'roots = ["lib"]\n', **other}))
    target(0)
    run_pass(env)
    assert env.state["debt"]["boundary-debt"][DB]["-"]["measured"] == 3
    C.repos[DB]["boundary_budget"] = "second.toml"  # same tip, same target, another text
    env.state = {}
    run_pass(env)
    assert env.state["debt"]["boundary-debt"][DB]["-"]["measured"] == 1


@pytest.mark.req("REQ-737")
def test_req737_no_working_tree_budget_or_source_is_read(env):
    commit(env, base_files())
    target(0)
    (env.repo / BUDGET).write_text("not toml at all [[[")
    (env.repo / "src/pkg/user.py").write_text("x = 1\n")
    run_pass(env)
    (t,) = candidates(env)
    assert fence_data(t["description"])["crossings"] == 3
    assert not [x for x in env.logs if "check failed" in x]
    assert os.environ.get("FAKE_BD_LOG")
    assert re.search(r"Reduce private cross-module names", t["title"])
