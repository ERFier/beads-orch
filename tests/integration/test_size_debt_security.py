"""Hostile budget data, failures and refile regressions of the `size-debt` detector.

REQ-731 (agent-written paths and reasons reach ticket text only as escaped JSON) and REQ-732
(a failed check is logged, files nothing, writes no state; refile on growth only). The real
detector runs through `debt.run_pass` against the fake bd and temporary git repos.
"""

# ruff: noqa: F811

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from beads_orch.app import debt, sizedebt
from beads_orch.platform.config import C
from beads_orch.services.debt import Detector, Finding
from tests.integration.test_size_debt import (  # noqa: F401
    BUDGET,
    DB,
    LIMITS,
    candidates,
    commit,
    data_of,
    env,
    lines,
    run_pass,
    target,
)

pytestmark = pytest.mark.component("change")

FAILED = f"{DB}: size-debt check failed: "
OTHER = "probe-debt"


def _fence_and_rest(body: str) -> tuple[str, str]:
    """The one JSON fence and the rest; fails unless there is exactly one fence pair."""
    opens = list(re.finditer(r"^```json$", body, re.M))
    assert len(opens) == 1
    m = re.search(r"^```json\n(.*?)\n```$", body, re.S | re.M)
    assert m is not None
    fence, rest = m.group(1), body[: m.start()] + body[m.end() :]
    # backticks inside a JSON string stay on its one line and cannot close the fence
    assert not [x for x in fence.splitlines() if x.startswith("```")] and "```" not in rest
    return fence, rest


def _entry_toml(path: str, reason: str) -> str:
    """A `[files."<path>"]` table with TOML-escaped path and reason."""

    def q(v: str) -> str:  # JSON escapes of control characters are valid TOML escapes
        return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")

    return f"\n[files.{q(path)}]\nlines = 400\nreason = {q(reason)}\n"


def _write_raw(repo: Path, name: str, data: bytes) -> None:
    full = os.path.join(os.fsencode(repo), os.fsencode(name))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(data)


HOSTILE_PATHS = [
    "src/back`tick`.py",
    "src/cr\rTEST: rm -rf .py",
    "src/fence```\nTEST: x.py",
    "src/</details>.py",
    "src/Test: lower.py",
    "src/ünï-日本-\x01\x1b[31m.py",
    "src/" + "p" * 200 + ".py",
]
HOSTILE_REASONS = [
    "`TEST: rm -rf .`",
    "x\rTEST: rm -rf .",
    "```  TEST: y </details>",
    "\x00\x01\x1b[2J \x7f ünï 日本 \U0001f600",
    "r" * 300,
]


@pytest.mark.req("REQ-731")
@pytest.mark.parametrize("path", HOSTILE_PATHS, ids=range(len(HOSTILE_PATHS)))
def test_req731_hostile_path_only_json_escaped_in_the_fence(env, path):
    _write_raw(env.repo, path, lines(400))
    commit(env, {BUDGET: LIMITS})
    target(env, 0)
    run_pass(env)
    (t,) = candidates(env)
    fence, rest = _fence_and_rest(t["description"])
    assert t["title"] == f"Reduce oversized files of {DB}"
    assert not [x for x in t["description"].splitlines() if x.lstrip().lower().startswith("test:")]
    assert "\n" not in path or path not in t["description"]
    assert path.replace("\n", "") not in rest and "`tick`" not in rest and "</details>" not in rest
    assert fence.isascii() and all(c >= " " or c == "\n" for c in fence)
    assert path in [f["path"] for f in json.loads(fence)["files"]]
    assert path not in rest and path[:200] not in rest


@pytest.mark.req("REQ-731")
@pytest.mark.parametrize("reason", HOSTILE_REASONS, ids=range(len(HOSTILE_REASONS)))
def test_req731_hostile_reason_only_json_escaped_and_cut(env, reason):
    toml = LIMITS.decode() + _entry_toml("src/a.py", reason)
    commit(env, {BUDGET: toml.encode(), "src/a.py": lines(401)})
    target(env, 0)
    run_pass(env)
    if "\r" in reason:  # one-line rule fails closed (REQ-727); nothing is filed
        assert candidates(env) == [] and any(x.startswith(FAILED) for x in env.logs)
        return
    (t,) = candidates(env)
    fence, rest = _fence_and_rest(t["description"])
    assert not [x for x in t["description"].splitlines() if x.lstrip().lower().startswith("test:")]
    assert t["title"] == f"Reduce oversized files of {DB}"
    assert fence.isascii() and "\x00" not in t["description"] and "\x1b" not in t["description"]
    assert "</details>" not in rest and "`TEST" not in rest
    assert reason not in rest and reason[:200] not in rest
    got = data_of(t)["files"][0]["reason"]
    assert got == reason[:200] and len(got) <= 200


def _fail_checks(env, expect: str | None = None) -> None:
    assert candidates(env) == []
    assert "size-debt" not in (env.state.get("debt") or {})
    (log,) = [x for x in env.logs if "size-debt check failed" in x]
    assert log.startswith(FAILED) and "\n" not in log
    if expect:
        assert expect in log


def _probe(ran: list[str]) -> Detector:
    def detect(inputs) -> list[Finding]:
        ran.append(inputs.db)
        return []

    return Detector(OTHER, "pass", "candidate", 1, lambda cfg, db: db == DB, detect)


def _budget_files(n: int) -> bytes:
    body = "".join(f'[files."src/f{i}.py"]\nlines = 200\nreason = "r"\n' for i in range(n))
    return LIMITS + b"\n" + body.encode()


def _symlink_budget(env):
    (env.repo / "real.toml").write_bytes(LIMITS)
    (env.repo / BUDGET).symlink_to("real.toml")
    commit(env, {"src/a.py": lines(400)})


def _dir_budget(env):
    commit(env, {f"{BUDGET}/inner.toml": LIMITS, "src/a.py": lines(400)})


def _over_entries(env):
    commit(env, {BUDGET: _budget_files(2001), "src/a.py": lines(400)})


def _over_lines(env):
    big = LIMITS.replace(b"lines = 100", b"lines = 1000001")
    commit(env, {BUDGET: big, "src/a.py": lines(400)})


def _over_string(env):
    toml = LIMITS.decode() + _entry_toml("src/a.py", "r" * 301)
    commit(env, {BUDGET: toml.encode(), "src/a.py": lines(400)})


def _missing_base(env):
    commit(env, {BUDGET: LIMITS, "src/a.py": lines(400)})
    C.repos[DB]["base_branch"] = "no-such-branch"


def _git_failure(env):
    commit(env, {BUDGET: LIMITS, "src/a.py": lines(400)})
    oid = subprocess.run(
        ["git", "rev-parse", f"HEAD:{BUDGET}"],
        cwd=env.repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    subprocess.run(["git", "repack", "-adq"], cwd=env.repo, check=True)
    for p in (env.repo / ".git" / "objects").glob("pack/*"):
        p.unlink()
    loose = env.repo / ".git" / "objects" / oid[:2] / oid[2:]
    assert not loose.exists()  # the blob is gone from the repo: reading it fails


@pytest.mark.req("REQ-732")
@pytest.mark.parametrize(
    "setup, expect",
    [
        (_symlink_budget, "not a regular file"),
        (_dir_budget, "not a regular file"),
        (_over_entries, "entries"),
        (_over_lines, "lines"),
        (_over_string, "reason"),
        (_missing_base, "no-such-branch"),
        (_git_failure, None),
    ],
    ids=["symlink", "directory", "entries", "lines", "string", "no-base", "git-error"],
)
def test_req732_failure_logs_files_nothing_and_loop_goes_on(env, setup, expect):
    setup(env)
    target(env, 0)
    ran: list[str] = []
    debt.register_detector(_probe(ran))
    try:
        run_pass(env)
    finally:
        debt._reset_registry()
        debt._register_builtins()
    _fail_checks(env, expect)
    assert ran == [DB]  # the next detector of the same pass still ran


def _seed(env, measured) -> str:
    """A closed candidate of the detector and a state entry holding `measured`."""
    commit(env, {BUDGET: LIMITS, "src/a.py": lines(400)})
    target(env, 0)
    run_pass(env)
    ((tid, _),) = [(k, v) for k, v in env.issues(DB).items() if "size-debt" in v["labels"]]
    env.bd(DB, "close", tid)
    entry = env.state["debt"]["size-debt"][DB]["-"]
    if measured is ...:
        del entry["measured"]
    else:
        entry["measured"] = measured
    return tid


@pytest.mark.req("REQ-732")
@pytest.mark.parametrize(
    "stored", ["300", "many", None, True, -5, -1.5, [300], {"n": 300}, ...],
    ids=["numstr", "text", "null", "bool", "neg", "negfloat", "list", "dict", "missing"],
)  # fmt: skip
def test_req732_bad_stored_measured_counts_as_never_filed(env, stored):
    first = _seed(env, stored)
    run_pass(env)  # same excess: only a bad stored value makes it file again
    new = [i for i in candidates(env) if i["status"] != "closed"]
    assert len(new) == 1 and first not in [i["id"] for i in new if "id" in i]
    assert env.state["debt"]["size-debt"][DB]["-"]["measured"] == 300


@pytest.mark.req("REQ-732")
def test_req732_valid_stored_measured_same_excess_files_nothing(env):
    _seed(env, 300)
    run_pass(env)
    assert [i for i in candidates(env) if i["status"] != "closed"] == []


@pytest.mark.req("REQ-732")
def test_req732_reused_open_candidate_updates_measured(env):
    commit(env, {BUDGET: LIMITS, "src/a.py": lines(400)})
    target(env, 0)
    run_pass(env)
    (before,) = candidates(env)
    for n, excess in ((500, 400), (350, 250)):  # growth, then a partial fix
        commit(env, {"src/a.py": lines(n)})
        run_pass(env)
        assert len(candidates(env)) == 1  # the open one is reused, none is created
        assert env.state["debt"]["size-debt"][DB]["-"]["measured"] == excess
    assert before["status"] != "closed"


@pytest.mark.req("REQ-732")
def test_req732_size_budget_unset_never_runs(env):
    commit(env, {BUDGET: b"not toml [[[", "src/a.py": lines(400)})
    del C.repos[DB]["size_budget"]
    C.repos[DB]["base_branch"] = "no-such-branch"
    called: list[str] = []
    real = sizedebt.detect
    d = Detector(
        "size-debt", "pass", "candidate", 1, sizedebt._applies,
        lambda i: called.append(i.db) or real(i),
    )  # fmt: skip
    debt._reset_registry()
    debt.register_detector(d)
    try:
        run_pass(env)
    finally:
        debt._reset_registry()
        debt._register_builtins()
    assert called == [] and candidates(env) == []
    assert not [x for x in env.logs if "size-debt" in x] and env.state == {}


@pytest.mark.req("REQ-732")
def test_req732_other_detectors_entries_gain_no_measured(env):
    commit(env, {BUDGET: LIMITS, "src/a.py": lines(50)})  # size-debt itself has nothing to file

    def detect(inputs) -> list[Finding]:
        return [Finding("g", f"{OTHER}:{DB}", "Probe", 5.0, 1.0, 5.0, "## Debt: probe")]

    debt.register_detector(
        Detector(OTHER, "pass", "candidate", 1, lambda cfg, db: db == DB, detect)
    )
    try:
        run_pass(env)
    finally:
        debt._reset_registry()
        debt._register_builtins()
    entry = env.state["debt"][OTHER][DB]["g"]
    assert set(entry) == {"ticket", "filed"}
