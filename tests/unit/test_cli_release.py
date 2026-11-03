"""orch release: parsing, the request writer and the refusals (ADR-0103 Decisions 6 and 8)."""

from __future__ import annotations

import pytest

from beads_orch import cli
from beads_orch.beads import RELEASE_AFTER_KEY
from beads_orch.config import C

STEPS = ["human:approve", "release"]
RUN = {"v": 1, "run": "3f2a9c0d1e4b", "steps": STEPS, "index": 0, "state": "waiting"}


@pytest.fixture
def env(monkeypatch):
    class Env:
        state: dict = {}
        saved: list[dict] = []
        sets: list[tuple] = []
        meta_support = True
        status = "open"

    e = Env()
    e.state, e.saved, e.sets = {}, [], []
    monkeypatch.setattr(C, "releases", {"app": {"steps": STEPS}}, raising=False)
    monkeypatch.setattr(cli, "all_dbs", lambda: ["app", "other"])
    monkeypatch.setattr(cli, "load_state", lambda: e.state)
    monkeypatch.setattr(cli, "save_state", lambda s: e.saved.append(dict(s)))
    monkeypatch.setattr(
        cli, "find_db", lambda tid, s=None: "app" if tid.startswith("app-") else None
    )
    monkeypatch.setattr(cli, "issue", lambda db, tid: {"id": tid, "status": e.status})
    monkeypatch.setattr(cli, "metadata_support", lambda db: e.meta_support)
    monkeypatch.setattr(cli, "set_metadata", lambda *a: e.sets.append(("set", *a)))
    monkeypatch.setattr(cli, "unset_metadata", lambda *a: e.sets.append(("unset", *a)))
    monkeypatch.setattr(
        cli, "read_back_metadata", lambda *a: bool(e.sets) and e.sets[-1][0] == "set"
    )
    return e


def parse(*argv):
    return cli.build_parser().parse_args(["release", *argv])


@pytest.mark.parametrize(
    ("argv", "action", "extra"),
    [
        ([], None, {}),
        (["--repo", "app", "--json"], None, {"repo": "app", "json": True}),
        (["start"], "start", {}),
        (["pause", "--repo", "app"], "pause", {"repo": "app"}),
        (["resume"], "resume", {}),
        (["--repo", "app", "resume"], "resume", {"repo": "app"}),
        (["skip", "human:approve"], "skip", {"step": "human:approve"}),
        (["after", "app-7"], "after", {"id": "app-7", "off": False}),
        (["after", "app-7", "--off", "--repo", "app"], "after", {"off": True, "repo": "app"}),
    ],
)
def test_release_arguments(argv, action, extra):
    a = parse(*argv)
    assert a.f is cli.cmd_release and a.action == action
    for k, v in extra.items():
        assert getattr(a, k) == v


@pytest.mark.parametrize(
    "argv",
    [
        ["start"],
        ["pause"],
        ["resume"],
        ["skip", "release"],
        ["after", "app-7"],
        ["after", "app-7", "--off"],
    ],
)
@pytest.mark.req("REQ-511")
def test_req511_refused_in_an_agent_run(env, monkeypatch, capsys, argv):
    monkeypatch.setattr(cli, "find_config", lambda _: None)
    monkeypatch.setattr(C, "load", lambda _: None)
    monkeypatch.setattr(C, "path", None, raising=False)
    monkeypatch.setattr(cli, "own_agent_workspace", lambda _: True)
    monkeypatch.setattr(cli, "load_state", lambda: pytest.fail("state read in an agent run"))
    with pytest.raises(SystemExit) as error:
        cli.main(["release", *argv])
    assert error.value.code == 2
    assert capsys.readouterr().err.strip() == (
        f"orch release {argv[0]}: dispatcher commands are not available inside an agent run"
    )
    assert env.saved == [] and env.sets == []


@pytest.mark.parametrize(
    ("argv", "request_keys"),
    [
        (["start"], {"db", "action", "at"}),
        (["pause"], {"db", "action", "at"}),
        (["skip", "human:approve"], {"db", "action", "at", "step"}),
    ],
)
@pytest.mark.req("REQ-511")
def test_release_request_shape(env, capsys, argv, request_keys):
    env.state = {"release_pipeline": {"app": RUN}}
    cli.cmd_release(parse(*argv))
    (written,) = env.saved
    ((key, req),) = written["release_requests"].items()
    assert key.startswith("app:") and req["db"] == "app" and req["action"] == argv[0]
    assert set(req) == request_keys
    assert "pipeline_requests" not in written
    assert "Requested" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("argv", "state", "message"),
    [
        (["resume"], {}, "neither paused nor held"),
        (["skip", "release"], {}, "is at no step, not release"),
        (["start", "--repo", "other"], {}, "other has no release pipeline"),
    ],
)
def test_release_request_refusals(env, capsys, argv, state, message):
    env.state = state
    with pytest.raises(SystemExit) as error:
        cli.cmd_release(parse(*argv))
    assert error.value.code == 1 and message in capsys.readouterr().err
    assert env.saved == []


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        (lambda e: setattr(e, "status", "closed"), "app-7 is closed; use orch release start"),
        (lambda e: setattr(e, "meta_support", False), "has no issue metadata"),
    ],
)
@pytest.mark.req("REQ-514")
def test_req514_after_refusals(env, capsys, setup, message):
    setup(env)
    with pytest.raises(SystemExit) as error:
        cli.cmd_release(parse("after", "app-7"))
    assert error.value.code == 1 and message in capsys.readouterr().err
    assert env.sets == []


@pytest.mark.req("REQ-514")
def test_req514_no_release_table(env, capsys):
    with pytest.raises(SystemExit) as error:
        cli.cmd_release(parse("after", "app-7", "--repo", "other"))
    assert error.value.code == 1
    assert "other has no release pipeline" in capsys.readouterr().err
    assert env.sets == []


@pytest.mark.req("REQ-514")
def test_req514_only_true_is_written(env):
    cli.cmd_release(parse("after", "app-7"))
    assert env.sets == [("set", "app", "app-7", RELEASE_AFTER_KEY, "true")]
