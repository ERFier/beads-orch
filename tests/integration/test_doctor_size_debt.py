"""The `size-budget` doctor check against real temporary git repos (REQ-730, ADR-0169)."""

from __future__ import annotations

import pytest

from beads_orch.app import doctor
from beads_orch.app.doctor import make_context
from beads_orch.platform.config import C
from tests.conftest import git

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"
BUDGET = "size-budget.toml"
JOURNAL_WARN = "size_budget is set but the journal is off; the size-debt check has no data"
VALID = b'slack = 10\n\n[[limit]]\ninclude = ["src/*.py"]\nlines = 300\n'


def _ctx(workspace, journal=None):
    ws = workspace()
    path = ws.sys / "orch.toml"
    text = path.read_text()
    if journal is not None:
        text = text.replace("[general]\n", f"[general]\njournal = {str(journal).lower()}\n", 1)
    text = text.replace(f"[repos.{REPO}]\n", f'[repos.{REPO}]\nsize_budget = "{BUDGET}"\n', 1)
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
    (x,) = [x for x in doctor.run(ctx, only=["size-budget"]) if x.label == f"size-budget:{REPO}"]
    return x


@pytest.mark.req("REQ-730")
def test_req730_budget_file_missing(workspace):
    _, repo, ctx = _ctx(workspace)
    x = _line(ctx)
    assert x.label == f"size-budget:{REPO}"
    assert x.status == "warn"
    assert REPO in x.message and BUDGET in x.message


def test_req730_budget_that_does_not_parse_names_the_key(workspace):
    _, repo, ctx = _ctx(workspace)
    _commit(repo, {BUDGET: b'[[limit]]\ninclude = ["src/*.py"]\nlines = "many"\n'})
    x = _line(ctx)
    assert x.status == "warn"
    assert REPO in x.message and BUDGET in x.message and "lines" in x.message


def test_req730_checkout_file_does_not_hide_missing_tip_file(workspace):
    _, repo, ctx = _ctx(workspace)
    (repo / BUDGET).write_bytes(VALID)
    x = _line(ctx)
    assert x.status == "warn"
    assert REPO in x.message and BUDGET in x.message


@pytest.mark.parametrize(
    ("journal", "status", "message"),
    [
        (True, "ok", f"size budget {BUDGET} parses at the tip of develop"),
        (False, "warn", JOURNAL_WARN),
    ],
)
def test_valid_committed_budget_warns_only_without_journal(workspace, journal, status, message):
    _, repo, ctx = _ctx(workspace, journal=journal)
    _commit(repo, {BUDGET: VALID})
    x = _line(ctx)
    assert (x.status, x.message) == (status, message)
