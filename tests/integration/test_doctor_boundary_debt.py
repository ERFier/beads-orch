"""The `boundary-budget` doctor check against real temporary git repos (REQ-736, ADR-0170)."""

from __future__ import annotations

import pytest

from beads_orch.app import doctor
from beads_orch.app.doctor import make_context
from beads_orch.platform.config import C
from tests.conftest import git

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"
BUDGET = "boundary-budget.toml"
JOURNAL_WARN = "boundary_budget is set but the journal is off; the boundary-debt check has no data"
VALID = b'roots = ["src"]\n'


def _ctx(workspace, journal=None):
    ws = workspace()
    path = ws.sys / "orch.toml"
    text = path.read_text()
    if journal is not None:
        text = text.replace("[general]\n", f"[general]\njournal = {str(journal).lower()}\n", 1)
    text = text.replace(f"[repos.{REPO}]\n", f'[repos.{REPO}]\nboundary_budget = "{BUDGET}"\n', 1)
    path.write_text(text)
    C.load(path)
    repo = ws.sys.parent / REPO
    return ws, repo, make_context(C)


def _commit(repo, files):
    for name, data in files.items():
        (repo / name).write_bytes(data)
    git("add", "-A", cwd=repo)
    git("commit", "-q", "-m", "budget", cwd=repo)


def _line(ctx):
    label = f"boundary-budget:{REPO}"
    (x,) = [x for x in doctor.run(ctx, only=["boundary-budget"]) if x.label == label]
    return x


@pytest.mark.req("REQ-736")
def test_req736_budget_file_missing(workspace):
    _, repo, ctx = _ctx(workspace)
    x = _line(ctx)
    assert x.label == f"boundary-budget:{REPO}"
    assert x.status == "warn"
    assert REPO in x.message and BUDGET in x.message


def test_req736_budget_that_does_not_parse_names_the_key(workspace):
    _, repo, ctx = _ctx(workspace)
    _commit(repo, {BUDGET: b'roots = "src"\n'})
    x = _line(ctx)
    assert x.status == "warn"
    assert REPO in x.message and BUDGET in x.message and "roots" in x.message


def test_req736_checkout_file_does_not_hide_missing_tip_file(workspace):
    _, repo, ctx = _ctx(workspace)
    (repo / BUDGET).write_bytes(VALID)
    x = _line(ctx)
    assert x.status == "warn"
    assert REPO in x.message and BUDGET in x.message


@pytest.mark.parametrize(
    ("journal", "status", "message"),
    [
        (True, "ok", f"boundary budget {BUDGET} parses at the tip of develop"),
        (False, "warn", JOURNAL_WARN),
    ],
)
def test_valid_committed_budget_warns_only_without_journal(workspace, journal, status, message):
    _, repo, ctx = _ctx(workspace, journal=journal)
    _commit(repo, {BUDGET: VALID})
    x = _line(ctx)
    assert (x.status, x.message) == (status, message)
