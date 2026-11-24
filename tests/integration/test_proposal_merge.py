"""REQ-156 (f): the proposal ticket merges only when it changes files below its folder."""

from __future__ import annotations

import pytest

from beads_orch.app import gitops
from tests.integration.test_req_merge_mechanics import env, g  # noqa: F401

pytestmark = [pytest.mark.req("REQ-156"), pytest.mark.component("change")]


def proposal(env, *files):  # noqa: F811
    g(env.repo, "checkout", "-q", "feature/x")
    for name in files:
        path = env.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
        g(env.repo, "add", name)
    g(env.repo, "commit", "-qm", "more")
    g(env.repo, "checkout", "-q", "docs/x")
    env.s["pipeline"] = {
        "db": {"state": "running", "proposal": {"ticket": "t-1", "folder": "ch/one"}}
    }


def test_inside_folder_merges(env):  # noqa: F811
    proposal(env, "ch/one/a.md", "ch/one/sub/b.md")
    # the fixture's own `added` file sits outside the folder, so remove it from the branch
    g(env.repo, "checkout", "-q", "feature/x")
    g(env.repo, "rm", "-q", "added")
    g(env.repo, "commit", "-qm", "drop")
    g(env.repo, "checkout", "-q", "docs/x")
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")


@pytest.mark.parametrize("approval_mode", [True, False])
def test_outside_folder_is_refused(env, monkeypatch, approval_mode):  # noqa: F811
    proposal(env, "ch/one/a.md", "src/x.py")
    monkeypatch.setattr(gitops.approval, "mode", lambda db: approval_mode)
    before = g(env.repo, "rev-parse", "develop")
    ok, why, kind = gitops.do_merge("db", "t-1", env.s)
    assert (ok, kind) == (False, "proposal")
    assert "src/x.py" in why and why.endswith("outside ch/one")
    assert g(env.repo, "rev-parse", "develop") == before
    assert env.log.closes == []
    i = {"id": "t-1"}
    assert gitops.route_merge_failure("db", i, env.s, why, kind) == "held"
    assert "needs-human" in env.log.labels_added


def test_at_most_five_paths_named(env):  # noqa: F811
    proposal(env, *[f"o/f{n}" for n in range(8)])
    _, why, _ = gitops.do_merge("db", "t-1", env.s)
    assert "o/f3" in why and "o/f4" not in why  # `added` comes first


def test_other_ticket_and_done_run_are_not_checked(env):  # noqa: F811
    proposal(env, "src/x.py")
    env.s["pipeline"]["db"]["state"] = "done"
    assert gitops.do_merge("db", "t-1", env.s)[0] is True


def test_moving_a_file_into_the_folder_is_refused(env):  # noqa: F811
    proposal(env, "ch/one/a.md")
    g(env.repo, "checkout", "-q", "feature/x")
    g(env.repo, "mv", "staged", "ch/one/stolen")
    g(env.repo, "commit", "-qm", "move")
    g(env.repo, "checkout", "-q", "docs/x")
    before = g(env.repo, "rev-parse", "develop")
    ok, why, kind = gitops.do_merge("db", "t-1", env.s)
    assert (ok, kind) == (False, "proposal")
    assert "staged" in why and g(env.repo, "rev-parse", "develop") == before
