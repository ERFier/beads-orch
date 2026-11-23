"""orch pipeline: the table, --json and the requests it writes (ADR-0026 Decision 9, REQ-159)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

pytestmark = [pytest.mark.req("REQ-159"), pytest.mark.component("change")]

REPO = "csaf-toolkit"
STEPS = ["close-candidates", "release", "propose", "approve-proposal", "plan"]
ROLES = """
[roles.propose]
level = "repo"
kind = "work"
tool = "fake"
prompt = "proposer.md"
review_role = "review"

[roles.rank]
level = "system"
kind = "rank"
tool = "fake"
prompt = "ranker.md"
"""
AGENT = "ORCH_AGENT_CONFIG"
WRITING = (["start", "role-routing"], ["pause"], ["resume"], ["skip", "plan"])


def _git(ws, *args):
    subprocess.run(["git", *args], cwd=ws.root / REPO, check=True, capture_output=True)


def _setup(workspace, steps=STEPS, autonomy=0, extra=""):
    ws = workspace(extra_roles=ROLES)
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f"\n[candidates]\nautonomy = {autonomy}\n"
        + f"\n[repos.{REPO}.pipeline]\nsteps = {json.dumps(steps)}\n"
        + 'validate_command = "true {change}"\n'
        + extra,
        encoding="utf-8",
    )
    (ws.root / REPO / "openspec").mkdir()
    (ws.root / REPO / "openspec" / "README.md").write_text("specs\n", encoding="utf-8")
    _git(ws, "add", ".")
    _git(ws, "commit", "-qm", "Add openspec")
    return ws


def _file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _state(ws):
    return json.loads(_file(ws).read_text(encoding="utf-8"))


def _put(ws, **sections):
    s = _state(ws) if _file(ws).exists() else {}
    s.update(sections)
    _file(ws).parent.mkdir(parents=True, exist_ok=True)
    _file(ws).write_text(json.dumps(s), encoding="utf-8")


def _entry(**kw):
    e = {
        "v": 1,
        "run": "3f2a9c0d1e4b",
        "change": "change-pipeline",
        "name": "change-pipeline",
        "started": "2026-10-19T10:00:00+00:00",
        "steps": STEPS,
        "index": 3,
        "state": "waiting",
        "ticket": "p",
        "message": "waiting for orch approve p",
        "batch": "role-routing",
        "proposal": {"ticket": "p", "change": "role-routing", "folder": "x", "candidates": []},
    }
    return {REPO: e | kw}


RANKING = {
    "v": 1,
    "ticket": "rank-1",
    "batches": [{"name": "role-routing", "candidates": ["c1"], "size": "M", "blocked_by": []}],
    "where": {"c1": REPO},
}


def _run(ws, *args, env=None):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=None if env is None else os.environ | env,
    )
    # The shared STEPS fixture deliberately uses the deprecated in-pipeline `release`
    # (ADR-0103 Decision 7); drop the one-line deprecation notice from stderr.
    err = "".join(
        line
        for line in r.stderr.splitlines(keepends=True)
        if "release steps in the change pipeline are deprecated" not in line
    )
    return r.returncode, r.stdout, err


def _requests(ws):
    return _state(ws).get("pipeline_requests", {})


def test_status_shows_repo_change_step_and_ticket(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(), candidates=RANKING)
    code, out, _ = _run(ws, "pipeline")
    assert code == 0
    assert f"Pipeline of {REPO}: run 3f2a9c0d1e4b for change change-pipeline" in out
    assert "started 2026-10-19 10:00 UTC" in out
    assert "  3  propose" in out and "p (batch role-routing)" in out
    assert "  4  approve-proposal waiting" not in out  # name column is padded
    assert "approve-proposal   waiting   p: waiting for orch approve p" in out
    assert "  1  close-candidates   done" in out and "  5  plan\n" in out
    assert "Next batch: role-routing (chosen with orch pipeline start)" in out


@pytest.mark.parametrize(
    ("ticked", "line", "last_tick"),
    [
        (None, "Last tick: never", None),
        (
            "2026-10-19T10:07:00+00:00",
            "Last tick: 2026-10-19 10:07 UTC",
            "2026-10-19T10:07:00+00:00",
        ),
    ],
)
def test_last_tick_is_shown(workspace, ticked, line, last_tick):
    """beads-orch-r32a: operators see when the loop last ticked the pipeline (never or a time)."""
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(ticked=ticked), candidates=RANKING)
    assert line in _run(ws, "pipeline")[1].splitlines()
    (repo,) = json.loads(_run(ws, "pipeline", "--json")[1])["repos"]
    assert repo["last_tick"] == last_tick


def test_json_has_the_documented_keys(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(), candidates=RANKING, pipeline_requests=_pause_request())
    code, out, _ = _run(ws, "pipeline", "--json")
    assert code == 0
    doc = json.loads(out)
    assert doc["v"] == 1 and doc["autonomy"] == 0
    (repo,) = doc["repos"]
    assert set(repo) == {
        "db", "configured", "run", "change", "name", "started", "state", "paused", "index",
        "steps", "ticket", "hold", "batch", "proposal", "plan", "version", "tag",
        "next_batch", "last_tick", "queue", "requests",
        "early", "max_changes", "in_flight", "parked", "slot_waiting",
    }  # fmt: skip
    assert repo["db"] == REPO and repo["configured"] is True and repo["ticket"] == "p"
    assert [x["status"] for x in repo["steps"]] == ["done", "done", "done", "waiting", None]
    assert repo["requests"] == [
        {"action": "pause", "batch": None, "step": None, "at": "2026-10-19T10:05:00Z"}
    ]


def _pause_request():
    key = f"{REPO}:20261019T100500000000Z:abcdef01"
    return {key: {"db": REPO, "action": "pause", "at": "2026-10-19T10:05:00Z"}}


def test_idle_held_paused_and_unconfigured_rows(workspace):
    ws = _setup(workspace)
    code, out, _ = _run(ws, "pipeline")
    assert code == 0
    assert f"Pipeline of {REPO}: no run yet" in out
    assert "Next batch: chosen with orch pipeline start <batch> (autonomy 0)" in out
    hold = {
        "ticket": "h-1",
        "step": "plan",
        "index": 4,
        "since": "2026-10-19T10:00:00+00:00",
        "reason": "boom\x1b[31m‮",
    }
    pipe = _entry(index=4, state="held", hold=hold, paused=True, queue=["a-change"])
    pipe["old-repo"] = {"v": 1}
    _put(ws, pipeline=pipe)
    code, out, _ = _run(ws, "pipeline")
    assert "(paused)" in out
    assert "held      boom" in out and "→ ticket h-1" in out
    assert f"  Retry: close h-1 or orch pipeline resume --repo {REPO}; continue: " in out
    assert f"orch pipeline skip plan --repo {REPO}" in out
    assert "Queued changes: a-change" in out
    assert "Pipeline of old-repo: not configured" in out
    assert "\x1b" not in out and "‮" not in out
    _put(ws, pipeline=_entry(state="done", index=5))
    assert "last run 3f2a9c0d1e4b finished" in _run(ws, "pipeline")[1]


def test_state_text_is_masked_and_json_parses(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(message="bad\x1b[2J‮text", change="c\x1b[1m"))
    code, out, _ = _run(ws, "pipeline")
    assert code == 0 and "\x1b" not in out and "‮" not in out and "bad" in out
    code, out, _ = _run(ws, "pipeline", "--json")
    assert code == 0 and json.loads(out)["repos"][0]["db"] == REPO


def test_req519_cli_warns_once_on_stderr(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(), candidates=RANKING)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "pipeline", "--json"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 0
    assert r.stderr.count("release steps in the change pipeline are deprecated") == 1
    assert json.loads(r.stdout)["repos"][0]["db"] == REPO


def test_display_writes_nothing(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(), candidates=RANKING)
    before = _file(ws).read_bytes()
    _run(ws, "pipeline")
    _run(ws, "pipeline", "--json")
    assert _file(ws).read_bytes() == before


@pytest.mark.req("REQ-159")
def test_req159_early_run_and_in_flight(workspace, monkeypatch, tmp_path):
    ws = _setup(workspace, extra="max_changes = 1\n")
    item = {
        "name": "x",
        "key": f"{REPO}:openspec/changes/x",
        "change_ticket": "c",
        "plan": "p",
        "run": "123456789abc",
    }
    _put(
        ws,
        pipeline=_entry(
            early=True,
            change=None,
            name=None,
            index=4,
            ticket=None,
            proposal=None,
            message="waiting for a change slot",
            in_flight=[item, item | {"name": "\x1b[2J../x"}],
        ),
    )
    before = _file(ws).read_bytes()
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    code, out, _ = _run(ws, "pipeline")
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == (
        f"Pipeline of {REPO}: run 3f2a9c0d1e4b for a free slot, started 2026-10-19 10:00 UTC"
    )
    assert "plan               waiting   waiting for a change slot" in out
    flight_line = "In flight (1 of 1): x (plan p)"
    assert lines.index(flight_line) == 1 + len(STEPS)
    assert lines[lines.index(flight_line) + 1].startswith("Next batch:")
    assert "\x1b" not in out and "../x" not in out
    code, out, _ = _run(ws, "pipeline", "--json")
    assert code == 0
    (repo,) = json.loads(out)["repos"]
    assert repo["early"] is True
    assert repo["max_changes"] == 1
    assert repo["in_flight"] == [item | {"kind": "change"}]
    assert _file(ws).read_bytes() == before
    calls = [json.loads(x)["argv"] for x in log.read_text().splitlines()] if log.exists() else []
    assert calls == []


def test_no_pipeline_in_workspace(workspace):
    ws = workspace()
    assert "No repo has a pipeline" in _run(ws, "pipeline")[1]
    assert json.loads(_run(ws, "pipeline", "--json")[1])["repos"] == []
    code, _, err = _run(ws, "pipeline", "pause")
    assert code == 1 and err.strip() == "orch pipeline pause: no repo has a pipeline"


def test_pause_writes_exactly_one_request_and_no_pipeline_entry(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry())
    before = _state(ws)["pipeline"]
    code, out, _ = _run(ws, "pipeline", "pause")
    assert code == 0
    assert out.strip() == (
        f"Requested pause for the pipeline of {REPO}; orch run applies it at its next pass."
    )
    assert _state(ws)["pipeline"] == before
    ((key, req),) = _requests(ws).items()
    assert key.startswith(f"{REPO}:") and len(key.split(":")[-1]) == 8
    assert req["db"] == REPO and req["action"] == "pause" and req["at"].endswith("Z")
    _run(ws, "pipeline", "pause")
    assert len(_requests(ws)) == 2
    _, out, _ = _run(ws, "pipeline")
    assert "Requests: pause (" in out and ", pause (" in out


def test_resume_and_skip_requests(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(paused=True))
    assert _run(ws, "pipeline", "resume", "--repo", REPO)[0] == 0
    assert _run(ws, "pipeline", "skip", "approve-proposal")[0] == 1  # open proposal
    _put(ws, pipeline=_entry(proposal=None))
    assert _run(ws, "pipeline", "skip", "approve-proposal")[0] == 0
    reqs = sorted(_requests(ws).values(), key=lambda r: r["action"])
    assert [r["action"] for r in reqs] == ["resume", "skip"]
    assert reqs[1]["step"] == "approve-proposal"
    _, out, _ = _run(ws, "pipeline")
    assert "Requests: " in out and "skip approve-proposal" in out


def test_refusals_exit_1_with_messages(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(index=4, proposal=None), candidates=RANKING)
    before = _file(ws).read_bytes()
    for args, msg in (
        (["start", "../x"], "orch pipeline start: no batch ../x in the current ranking"),
        (["start", "unknown"], "orch pipeline start: no batch unknown in the current ranking"),
        (
            ["skip", "release"],
            f"orch pipeline skip: the pipeline of {REPO} is at plan, not release",
        ),
        (["resume"], f"orch pipeline resume: the pipeline of {REPO} is neither paused nor held"),
        (["pause", "--repo", "sys"], "orch pipeline: sys has no pipeline ([repos.sys.pipeline])"),
    ):
        code, _, err = _run(ws, "pipeline", *args)
        assert (code, err.strip()) == (1, msg)
    assert _file(ws).read_bytes() == before
    _put(
        ws,
        pipeline=_entry(proposal={"ticket": "p", "change": "c", "folder": "f", "candidates": []}),
    )
    code, _, err = _run(ws, "pipeline", "skip", "approve-proposal")
    assert code == 1 and err.strip() == "orch pipeline skip: close proposal p first"


def test_skip_without_a_run_names_no_step(workspace):
    ws = _setup(workspace)
    code, _, err = _run(ws, "pipeline", "skip", "plan")
    assert code == 1 and "is at no step, not plan" in err


def test_start_needs_a_propose_step(workspace):
    ws = _setup(workspace, steps=["close-candidates"])
    _put(ws, candidates=RANKING)
    code, _, err = _run(ws, "pipeline", "start", "role-routing")
    assert code == 1
    assert "has candidates in several repos or in none with a pipeline; pass --repo" in err
    code, _, err = _run(ws, "pipeline", "start", "role-routing", "--repo", REPO)
    assert code == 1 and err.strip() == (
        f"orch pipeline start: the pipeline of {REPO} has no propose step"
    )


def test_start_batch_in_several_repos_needs_repo(workspace):
    ws = _setup(workspace)
    ranking = RANKING | {"where": {"c1": "csaf-pipeline"}}
    _put(ws, candidates=ranking)
    code, _, err = _run(ws, "pipeline", "start", "role-routing")
    assert code == 1 and "pass --repo" in err
    assert _run(ws, "pipeline", "start", "role-routing", "--repo", REPO)[0] == 0


def test_several_repos_with_a_pipeline_need_repo(workspace):
    ws = _setup(
        workspace,
        extra='\n[repos.csaf-pipeline.pipeline]\nsteps = ["close-candidates"]\n',
    )
    code, _, err = _run(ws, "pipeline", "pause")
    assert code == 2
    assert err.strip() == "orch pipeline pause: several repos have a pipeline; pass --repo"
    assert _run(ws, "pipeline", "pause", "--repo", "csaf-pipeline")[0] == 0


def test_start_then_one_tick_starts_a_run_at_propose(workspace):
    ws = _setup(workspace)
    ws.orch("run", "--once")  # first sight: the pipeline primes its state
    cand = ws.bd(REPO, "create", "A candidate", "-t", "task", "-d", "d", "-l", "openspec-candidate")
    ranking = RANKING | {
        "batches": [{**RANKING["batches"][0], "candidates": [cand["id"]]}],
        "where": {cand["id"]: REPO},
    }
    _put(ws, candidates=ranking)
    code, out, _ = _run(ws, "pipeline", "start", "role-routing")
    assert code == 0 and len(_requests(ws)) == 1
    assert _requests(ws).popitem()[1]["batch"] == "role-routing"
    ws.orch("run", "--once")
    s = _state(ws)
    e = s["pipeline"][REPO]
    assert e["run"] and e["change"] is None and e["batch"] == "role-routing"
    assert e["steps"] == STEPS and e["index"] >= STEPS.index("propose")
    assert s.get("pipeline_requests", {}) == {}


@pytest.mark.parametrize("args", WRITING)
def test_writing_actions_are_refused_in_an_agent_run(workspace, args):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(), candidates=RANKING)
    before = _file(ws).read_bytes()
    code, _, err = _run(ws, "pipeline", *args, env={AGENT: str(ws.sys / "orch.toml")})
    assert code == 2
    assert err.strip() == (
        f"orch pipeline {args[0]}: dispatcher commands are not available inside an agent run"
    )
    assert _file(ws).read_bytes() == before


def test_display_is_allowed_in_an_agent_run(workspace):
    ws = _setup(workspace)
    env = {AGENT: str(ws.sys / "orch.toml")}
    assert _run(ws, "pipeline", env=env)[0] == 0
    assert _run(ws, "pipeline", "--json", env=env)[0] == 0


@pytest.mark.req("REQ-278")
def test_req278_confirmation_from_an_agent_run_is_refused(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(close_check={"ticket": "p", "state": "unconfirmed"}))
    before = _file(ws).read_bytes()
    code, _, _ = _run(ws, "pipeline", "resume", env={AGENT: str(ws.sys / "orch.toml")})
    assert code == 2
    assert _file(ws).read_bytes() == before


@pytest.mark.req("REQ-278")
def test_req278_resume_accepted_for_an_unconfirmed_close(workspace):
    ws = _setup(workspace)
    _put(ws, pipeline=_entry(close_check={"ticket": "p", "state": "unconfirmed"}))
    assert _run(ws, "pipeline", "resume")[0] == 0
    assert [r["action"] for r in _requests(ws).values()] == ["resume"]
    _put(ws, pipeline=_entry(), pipeline_requests={})
    code, _, err = _run(ws, "pipeline", "resume")
    assert code == 1 and "neither paused nor held" in err
    assert _requests(ws) == {}


@pytest.mark.req("REQ-555")
def test_req555_orch_pipeline_shows_parked_proposals(workspace):
    ws = _setup(workspace)
    parked = {
        "run": "123456789abc",
        "batch": "p",
        "proposal": {"ticket": "t-7", "change": "p", "folder": "x", "candidates": ["c1"]},
        "change_ticket": "c-2",
        "at": "2026-11-04T10:00:00Z",
    }
    _put(ws, pipeline=_entry(state="done", parked=[parked]))
    before = _file(ws).read_bytes()
    code, out, _ = _run(ws, "pipeline")
    assert code == 0
    assert "parked: p (t-7)" in out.splitlines()
    code, out, _ = _run(ws, "pipeline", "--json")
    assert code == 0
    (repo,) = json.loads(out)["repos"]
    assert repo["parked"] == [
        {
            "batch": "p",
            "proposal": "t-7",
            "change_ticket": "c-2",
            "run": "123456789abc",
            "at": "2026-11-04T10:00:00Z",
        }
    ]
    assert _file(ws).read_bytes() == before


AFTER_STEPS = ["close-candidates", "propose", "approve-proposal", "plan", "release"]
PW = f"orch.toml: [repos.{REPO}.pipeline]"
EARLY_ERROR = f"{PW} propose_early was removed in 0.53.0; delete it (ADR-0118)"
AFTER_ERROR = (
    f"{PW} steps: release after propose is not allowed; "
    f"move it before propose or to [repos.{REPO}.release] (ADR-0118)"
)


@pytest.mark.parametrize(
    ("steps", "extra", "error"),
    [
        (STEPS, "propose_early = true\n", EARLY_ERROR),
        (AFTER_STEPS, "", AFTER_ERROR),
        (STEPS, "", None),
    ],
    ids=["propose-early", "release-after-propose", "valid"],
)
def test_req578_req579_refused_at_start(workspace, steps, extra, error):
    ws = _setup(workspace, steps=steps, extra=extra)
    d_code, d_out, d_err = _run(ws, "doctor")
    code, out, err = _run(ws, "pipeline")
    if error is None:
        assert code == 0
        for text in (d_out, d_err, out, err):
            assert "propose_early" not in text and "release after propose" not in text
        return
    assert d_code == 1 and f"fail config  {error}" in d_out
    assert code == 2 and error in err
