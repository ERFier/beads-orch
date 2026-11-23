"""The `path-debt` doctor check against real temporary git repos (REQ-742, ADR-0173)."""

from __future__ import annotations

import pytest

from beads_orch.app import doctor
from beads_orch.app.doctor import make_context
from beads_orch.platform.config import C
from tests.conftest import git

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"
REGISTRY = "path-registry.toml"
JOURNAL_WARN = (
    "path_registry is set but [general] journal = false; the path-debt check does not run"
)
VALID = b'roots = ["src"]\n'
MALFORMED = b'roots = ["src"]\nbogus = 1\n'


def _ctx(workspace, journal=None):
    ws = workspace()
    path = ws.sys / "orch.toml"
    text = path.read_text()
    if journal is not None:
        text = text.replace("[general]\n", f"[general]\njournal = {str(journal).lower()}\n", 1)
    text = text.replace(f"[repos.{REPO}]\n", f'[repos.{REPO}]\npath_registry = "{REGISTRY}"\n', 1)
    path.write_text(text)
    C.load(path)
    repo = ws.sys.parent / REPO
    return ws, repo, make_context(C)


def _commit(repo, files):
    for name, data in files.items():
        (repo / name).write_bytes(data)
    git("add", "-A", cwd=repo)
    git("commit", "-q", "-m", "registry", cwd=repo)


def _line(ctx):
    (x,) = [x for x in doctor.run(ctx, only=["path-debt"]) if x.label == f"path-debt:{REPO}"]
    return x


@pytest.mark.req("REQ-742")
def test_req742_registry_file_missing(workspace):
    _, repo, ctx = _ctx(workspace)
    x = _line(ctx)
    assert x.status == "warn"
    assert REPO in x.message and REGISTRY in x.message


def test_req742_registry_only_in_working_tree_still_warns_absent(workspace):
    _, repo, ctx = _ctx(workspace)
    (repo / REGISTRY).write_bytes(VALID)
    x = _line(ctx)
    assert x.status == "warn"
    assert REPO in x.message and REGISTRY in x.message and "absent" in x.message


def test_req742_malformed_registry_names_the_key(workspace):
    _, repo, ctx = _ctx(workspace)
    _commit(repo, {REGISTRY: MALFORMED})
    x = _line(ctx)
    assert x.status == "warn"
    assert REPO in x.message and REGISTRY in x.message and "bogus" in x.message


@pytest.mark.parametrize(
    ("journal", "status", "message"),
    [
        (True, "ok", f"path registry {REGISTRY} parses at the tip of develop"),
        (False, "warn", JOURNAL_WARN),
    ],
)
def test_req742_valid_registry_warns_only_without_journal(workspace, journal, status, message):
    _, repo, ctx = _ctx(workspace, journal=journal)
    _commit(repo, {REGISTRY: VALID})
    x = _line(ctx)
    assert (x.status, x.message) == (status, message)
