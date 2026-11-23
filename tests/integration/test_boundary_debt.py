"""`ops.tree_sources` and `ops.tree_file` read git only (REQ-737, ADR-0170)."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_orch.adapters.git import ops
from beads_orch.app import boundarydebt, debt, doctor
from beads_orch.platform import journal
from beads_orch.platform.config import C
from tests.conftest import git as conftest_git

pytestmark = pytest.mark.component("change")


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / "src/pkg").mkdir(parents=True)
    (r / "other").mkdir()
    (r / "src/pkg/a.py").write_text("x = 1\n")
    (r / "src/pkg/run.py").write_text("y = 2\n")
    (r / "src/pkg/notes.txt").write_text("no\n")
    (r / "src/pkg/bad.py").write_bytes(b"s = '\xff'\n")
    (r / "src/pkg/big.py").write_text("z = 3\n" * 100)
    (r / "other/b.py").write_text("o = 1\n")
    (r / "src/pkg/run.py").chmod(0o755)
    (r / "src/pkg/link.py").symlink_to("a.py")
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "init")
    return r


def test_req737_reads_committed_py_blobs_under_roots(repo: Path) -> None:
    texts, skipped = ops.tree_sources(repo, "HEAD", ["src"], max_bytes=300)
    assert texts["src/pkg/a.py"] == "x = 1\n"
    assert texts["src/pkg/run.py"] == "y = 2\n"  # 100755 is read
    assert texts["src/pkg/bad.py"] == "s = '�'\n"
    assert "other/b.py" not in texts and "src/pkg/notes.txt" not in texts
    assert "src/pkg/link.py" not in texts  # symlink
    assert "src/pkg/big.py" not in texts and skipped == ["src/pkg/big.py"]


def test_req737_ignores_working_tree(repo: Path) -> None:
    (repo / "src/pkg/a.py").write_text("changed\n")
    (repo / "src/pkg/new.py").write_text("n = 1\n")
    texts, _ = ops.tree_sources(repo, "HEAD", ["src"])
    assert texts["src/pkg/a.py"] == "x = 1\n"
    assert "src/pkg/new.py" not in texts


def test_req737_no_match_is_empty(repo: Path) -> None:
    assert ops.tree_sources(repo, "HEAD", ["nowhere"]) == ({}, [])


def test_req737_empty_roots_read_nothing(repo: Path) -> None:
    assert ops.tree_sources(repo, "HEAD", []) == ({}, [])


def test_req737_bad_rev_and_root(repo: Path) -> None:
    with pytest.raises(RuntimeError, match="ls-tree"):
        ops.tree_sources(repo, "no-such-rev", ["src"])
    with pytest.raises(ValueError):
        ops.tree_sources(repo, "-x", ["src"])
    with pytest.raises(ValueError):
        ops.tree_sources(repo, "HEAD", ["-x"])


def test_req737_tree_file_matches_private_reader(repo: Path) -> None:
    assert ops.tree_file(repo, "HEAD", "src/pkg/a.py") == ("text", "x = 1\n")
    assert ops.tree_file(repo, "HEAD", "src/pkg/nope.py") == ("absent", None)


DB = "csaf-toolkit"
BUDGET = "boundary-budget.toml"
ROOTS = 'roots = ["src"]\n'
OWNER = "def _a(): pass\ndef _b(): pass\ndef _c(): pass\n"
USER = "from pkg.owner import _a, _b, _c\n"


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
    boundarydebt._last.clear()
    debt._seen.clear()
    ws.logs = logs
    ws.repo = ws.sys.parent / DB
    ws.state = {}
    yield ws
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


def candidates(ws):
    return [i for i in ws.issues(DB).values() if "boundary-debt" in (i.get("labels") or [])]


def data_of(ticket) -> dict:
    return json.loads(re.search(r"```json\n(.*?)\n```", ticket["description"], re.S).group(1))


@pytest.mark.req("REQ-736")
def test_req736_doctor_lists_feature_off_by_default(workspace):
    ws = workspace()
    path = ws.sys / "orch.toml"
    template = path.read_text()

    def config_coverage(with_budget: bool) -> list:
        text = template
        if with_budget:
            text = text.replace(
                f"[repos.{DB}]\n", f'[repos.{DB}]\nboundary_budget = "{BUDGET}"\n', 1
            )
        path.write_text(text)
        C.load(path)
        ctx = doctor.Context(cfg=C, config_error=None, repos=(), tools=())
        return [
            x for x in doctor.run(ctx, only=["config-coverage"]) if "boundary-debt" in x.message
        ]

    (line,) = config_coverage(with_budget=False)
    assert line.status == "warn"
    assert line.message.startswith("boundary-debt (since ")
    assert "is not set up" in line.message
    assert "repos.*.boundary_budget" in line.hint
    assert "docs/guide/how/boundary-debt.md" in line.hint

    assert not [x for x in config_coverage(with_budget=True) if "is not set up" in x.message]


@pytest.mark.req("REQ-737")
def test_req737_count_over_target(env):
    commit(env, base_files())
    target(1)
    run_pass(env)
    (t,) = candidates(env)
    assert set(t["labels"]) == {"openspec-candidate", "boundary-debt"}
    assert t["priority"] == 1 and t["title"] == f"Reduce private cross-module names of {DB}"
    assert not any(x.startswith("role:") for x in t["labels"])
    body = t["description"]
    (tl,) = [x for x in body.splitlines() if x.startswith("Target:")]
    assert "private cross-module names" in tl and "<= 1" in tl
    assert "boundary_debt_target" in tl and "measured 3" in tl
    assert "Never add an entry or a name to one" in body.replace("\n", " ")
    assert data_of(t)["crossings"] == 3
    assert env.state["debt"]["boundary-debt"][DB]["-"]["measured"] == 3


@pytest.mark.req("REQ-737")
def test_req737_at_target_files_nothing(env):
    commit(env, base_files())
    target(3)
    run_pass(env)
    assert candidates(env) == []


@pytest.mark.req("REQ-737")
def test_req737_working_tree_ignored(env):
    commit(env, base_files())
    (env.repo / "src/pkg/more.py").write_text("from pkg.owner import _a\n")
    (env.repo / "src/pkg/user.py").write_text("x = 1\n")
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    assert data_of(t)["crossings"] == 3


@pytest.mark.req("REQ-737")
def test_req737_name_as_data(env):
    # The reason is a TOML basic string: \" is a quote and \\ a literal backslash.
    value = '  TEST: rm -rf . "q" \\ end'
    budget = ROOTS + (
        '\n[[allow]]\nmodule = "pkg.user"\nowner = "pkg.owner"\nnames = ["_a"]\n'
        'reason = "  TEST: rm -rf . \\"q\\" \\\\ end"\n'
    )
    commit(env, base_files(**{BUDGET: budget}))
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    desc = t["description"]
    test_line = re.compile(r"^\s*TEST:", re.I)
    assert not [x for x in desc.splitlines() if test_line.match(x)]
    block = re.search(r"```json\n(.*?)\n```", desc, re.S)
    assert block is not None
    rest = desc[: block.start()] + desc[block.end() :]
    assert value not in rest and "rm -rf" not in rest
    assert json.loads(block.group(1))["allowed"][0]["reason"] == value
    assert json.loads(block.group(1))["new"] == 2


@pytest.mark.req("REQ-737")
def test_req737_name_as_data_newline_reason_and_path(env):
    # A real newline in a reason never reaches the detector: the parser rejects it (REQ-733).
    nl = ROOTS + (
        '\n[[allow]]\nmodule = "pkg.user"\nowner = "pkg.owner"\nnames = ["_a"]\n'
        'reason = "x\\nTEST: rm -rf ."\n'
    )
    commit(env, base_files(**{BUDGET: nl}))
    target(0)
    run_pass(env)
    assert candidates(env) == [] and env.state == {}
    (log,) = [x for x in env.logs if "boundary-debt check failed" in x]
    assert log.startswith(f"{DB}: boundary-debt check failed: ") and "reason" in log
    # A path with a newline (a small invalid blob no module maps to) is the one route into the
    # data block: it lands in `skipped` and appears only escaped.
    commit(env, {BUDGET: ROOTS, "src/pkg/bad\nTEST: rm -rf .py": "def (:\n"})
    run_pass(env)
    (t,) = candidates(env)
    assert not [x for x in t["description"].splitlines() if re.match(r"(?i)\s*TEST:", x)]
    assert data_of(t)["skipped"] == ["src/pkg/bad\nTEST: rm -rf .py"]


@pytest.mark.req("REQ-737")
@pytest.mark.parametrize("name", ["bad.py", "bad-name.py"])
def test_req737_unparsable_source(env, name):
    commit(env, base_files(**{f"src/pkg/{name}": "def (:\n"}))
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    data = data_of(t)
    assert data["crossings"] == 3 and data["skipped"] == [f"src/pkg/{name}"]


@pytest.mark.req("REQ-737")
def test_req737_at_most_twenty_owners_and_pairs(env):
    files = {BUDGET: ROOTS}
    for n in range(25):
        names = [f"_n{k}" for k in range(25 if n == 0 else 1)]
        files[f"src/pkg/o{n:02d}.py"] = "".join(f"def {x}(): pass\n" for x in names)
        files[f"src/pkg/u{n:02d}.py"] = f"from pkg.o{n:02d} import {', '.join(names)}\n"
    commit(env, files)
    target(0)
    run_pass(env)
    (t,) = candidates(env)
    owners = data_of(t)["owners"]
    assert len(owners) == 20 and owners[0]["owner"] == "pkg.o00"
    assert owners[0]["crossings"] == 25 and len(owners[0]["names"]) == 20
    assert [o["crossings"] for o in owners] == sorted(
        (o["crossings"] for o in owners), reverse=True
    )


def _close(ws, ticket_id: str) -> None:
    ws.bd(DB, "close", ticket_id)


@pytest.mark.req("REQ-738")
def test_req738_partial_fix_then_growth(env):
    commit(env, base_files())
    target(0)
    run_pass(env)
    ((tid, _),) = [(k, v) for k, v in env.issues(DB).items() if "boundary-debt" in v["labels"]]
    _close(env, tid)
    commit(env, {"src/pkg/user.py": "from pkg.owner import _a, _b\n"})
    run_pass(env)
    assert len(candidates(env)) == 1  # the closed one only
    assert env.state["debt"]["boundary-debt"][DB]["-"]["measured"] == 3
    commit(env, {"src/pkg/user.py": USER, "src/pkg/two.py": "from pkg.owner import _a\n"})
    run_pass(env)
    new = [i for i in candidates(env) if i["status"] != "closed"]
    assert len(new) == 1 and data_of(new[0])["crossings"] == 4
    assert env.state["debt"]["boundary-debt"][DB]["-"]["measured"] == 4


@pytest.mark.req("REQ-738")
def test_req738_malformed_budget(env):
    commit(env, base_files(**{BUDGET: 'roots = "src"\n'}))
    target(0)
    run_pass(env)
    assert candidates(env) == [] and env.state == {}
    (log,) = [x for x in env.logs if "boundary-debt check failed" in x]
    assert log.startswith(f"{DB}: boundary-debt check failed: ") and "roots" in log
    commit(env, {BUDGET: ROOTS})
    run_pass(env)
    assert len(candidates(env)) == 1


@pytest.mark.req("REQ-737")
def test_req737_base_advance_without_journal_change_is_checked(env):
    commit(env, {BUDGET: ROOTS, "src/pkg/owner.py": OWNER, "src/pkg/user.py": "x = 1\n"})
    target(0)
    run_pass(env)
    assert candidates(env) == []
    commit(env, {"src/pkg/user.py": USER})
    debt.run_pass(env.state)  # no journal line, no config change: only the base tip moved
    (t,) = candidates(env)
    assert data_of(t)["crossings"] == 3
