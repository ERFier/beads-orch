"""`orch prompts show --ticket` shows the prompt a run sends (REQ-332).

Split from test_prompt_show_cli.py: the run side is `kinds.work`, a module of `dispatch`; the
workspace fixtures and helpers are the ones of that module.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch.adapters.beads.bd import issue
from beads_orch.app.kinds import work
from beads_orch.store.state import load_state
from tests.integration.test_prompt_show_cli import (  # noqa: F401  (ws, inproc are fixtures)
    REPO,
    _answer,
    _show,
    _ticket,
    inproc,
    ws,
)

pytestmark = pytest.mark.component("dispatch")


class _Stop(Exception):
    pass


def test_req332_same_as_run(
    ws,  # noqa: F811
    inproc,  # noqa: F811
    monkeypatch,
):
    tid = _ticket(ws, "noter", desc="Do it\n\nwith care")
    ws.bd(REPO, "update", tid, "--append-notes", "a note")
    _answer(ws, tid)
    rc, out, _ = _show(ws, "--ticket", tid, "--json")
    assert rc == 0
    shown = "".join(p["text"] for p in json.loads(out)["parts"])
    sent = {}

    def run_agent(db, tool, prompt, path, ticket, *args, **kw):
        sent.update(prompt=prompt, path=path)
        raise _Stop

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", run_agent)
    with pytest.raises(_Stop):
        work.process_work(REPO, issue(REPO, tid), "noter", inproc.roles["noter"], load_state())
    from beads_orch.app.agents import result_path

    branch = subprocess.run(
        ["git", "-C", sent["path"], "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    run_text = (
        sent["prompt"]
        .replace(branch, "$BRANCH")
        .replace(str(result_path(sent["path"])), "$RESULT_PATH")
        .replace(f"- `{inproc.snap}/{inproc.system}`", "$REFERENCE")
        .replace(str(inproc.snap), "$SNAPSHOT")
    )
    assert run_text == shown
