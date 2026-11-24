"""The `follow-up` request and its per-pass worker (ADR-0062, ADR-0129, REQ-603 to REQ-606)."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import events, gitops, reactions
from beads_orch.app import gate as gates
from beads_orch.app.pipeline import propose
from beads_orch.app.pipeline import release as app_pipeline_release
from beads_orch.app.pipeline import release as pipeline_release
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.events import ChangeArchived, UnitMerged, UnitTransitioned
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform import hooks
from tests.conftest import install_fakes
from tests.pipeline_modules import having as pipeline_having

pytestmark = pytest.mark.component("change")

NOW = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)
NEVER = {"started_at": NOW, "halt": lambda: None}
TASKS = "## 1. Work\n\n- [x] 1.1 Do it\n\n## Workflow follow-up\n\n- Measure the docs gate\n"
NAME = "my-change"
ARCHIVE = f"openspec/changes/archive/2026-10-28-{NAME}"


def git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=path, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: Path, files: dict[str, str], msg: str) -> str:
    for name, text in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        git(repo, "add", name)
    git(repo, "commit", "-qm", msg)
    return git(repo, "rev-parse", "HEAD")


RUN = "0123456789ab"


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "develop")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    tip = commit(repo, {f"{ARCHIVE}/tasks.md": TASKS, "openspec/config.yaml": "x\n"}, "archive")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    install_fakes(bindir, fallback=True)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    out = SimpleNamespace(repo=repo, tip=tip, logs=[], steps=[])
    config = SimpleNamespace(
        wt_root=tmp_path / "wt",
        repos={"sys": {}},
        gate_shell=["bash", "-c"],
        logs=tmp_path / "logs",
        general={"timeout_s": 60},
        pipelines={"sys": {"steps": ["follow-up"]}},
        releases={},
    )
    out.config = config
    for mod in (gitops, git_ops, *pipeline_having("C"), gates):
        monkeypatch.setattr(mod, "C", config)
    for mod in (gitops, git_ops, *pipeline_having("repo_path"), beads):
        monkeypatch.setattr(mod, "repo_path", lambda db: repo)
    import beads_orch.app.specs as specs

    monkeypatch.setattr("beads_orch.adapters.specs.repo_path", lambda db: repo)
    for mod in (gitops, git_ops, *pipeline_having("base_of"), specs):
        monkeypatch.setattr(mod, "base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: None)
    monkeypatch.setattr(reactions, "C", config)
    monkeypatch.setattr(reactions, "base_of", lambda db: "develop")
    monkeypatch.setattr(reactions, "repo_format", lambda db: "openspec")
    out.doc = {"follow_ups": {}}
    monkeypatch.setattr(
        "beads_orch.store.state._rewrite_state", lambda fn, who: out.doc.update(fn(out.doc))
    )
    monkeypatch.setattr(
        "beads_orch.platform.statelock._rewrite_state", lambda fn, who: out.doc.update(fn(out.doc))
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release._rewrite_state",
        lambda fn, who: out.doc.update(fn(out.doc)),
    )
    monkeypatch.setattr(pipeline, "_read_state_doc", lambda who: out.doc)
    monkeypatch.setattr(reactions, "log", out.logs.append)
    out.state = {"specs": {}, "follow_ups": out.doc["follow_ups"]}
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    hooks.step_kind("follow-up", builtin=True)(pipeline_release._follow_up)
    return out


def tickets(env):
    db = env.repo / ".beads" / "db.json"
    if not db.exists():
        return []
    d = json.loads(db.read_text())
    return list(d["i"].values())


def shown(tid):
    return beads.issue("sys", tid)


def _title(tid):
    return shown(tid)["title"]


def records(env):
    return env.state["follow_ups"]


def key(commit, name=NAME):
    return f"sys:{name}@{commit}"


def merge_event(commit, name=NAME):
    return UnitMerged(
        UnitRef(UnitKind.CHANGE, "sys", name),
        0,
        "2026-10-29T12:00:00Z",
        source=f"feature/{name}",
        target="develop",
        commit=commit,
        change=f"sys:openspec/changes/{name}",
    )


def request(env, commit=None, name=NAME, change_ticket=None):
    """The change merge: the subscriber records the request."""
    reactions.follow_up(merge_event(commit or env.tip, name))
    if change_ticket:
        env.state["specs"][f"sys:openspec/changes/{name}"] = {"change_ticket": change_ticket}


def release(tag, run=RUN):
    """A release run that made `tag`: the subscriber marks the ticketed records due."""
    reactions.follow_up(
        UnitTransitioned(
            UnitRef(UnitKind.RELEASE_RUN, "sys", run),
            0,
            "2026-10-29T12:00:00Z",
            before="release",
            after="released",
            data={"tag": tag, "version": tag[1:]},
        )
    )


def one_pass(env):
    pipeline_release.follow_ups(env.state)


def add_change(env, name):
    return commit(
        env.repo,
        {f"openspec/changes/archive/2026-10-28-{name}/tasks.md": TASKS.replace("docs", name)},
        f"archive {name}",
    )


def tag(env, name, ref="HEAD"):
    git(env.repo, "tag", "-a", name, "-m", name, ref)


# ------------------------------------------------------------------ REQ-603: the request


@pytest.mark.req("REQ-603")
def test_req603_change_merge(env):
    merge = env.tip
    commit(env.repo, {"later.txt": "x\n"}, "base head moved on after the merge")
    request(env)  # not the base head when a run starts: the merge commit
    assert list(records(env)) == [key(merge)]
    rec = records(env)[key(merge)]
    assert (rec["db"], rec["name"], rec["commit"]) == ("sys", NAME, merge)
    assert rec["ticket"] is None and rec["due"] is False
    assert f"follow-up: {NAME} requested at {merge[:12]}" in env.logs
    one_pass(env)
    [raw] = tickets(env)
    assert f"merged at {merge[:12]}" in shown(raw["id"])["description"]


@pytest.mark.req("REQ-603")
def test_req603_archive_into_an_integration_branch(env):
    unit = UnitRef(UnitKind.CHANGE, "sys", NAME)
    reactions.follow_up(
        ChangeArchived(unit, 0, "2026-10-29T12:00:00Z", target=f"feature/{NAME}", commit=env.tip)
    )
    assert records(env) == {}
    request(env)  # the change merge into the base records it
    assert list(records(env)) == [key(env.tip)]


@pytest.mark.req("REQ-603")
def test_req603_repo_without_integration_branches(env):
    ticket = UnitRef(UnitKind.TICKET, "sys", "t-1")
    at = "2026-10-29T12:00:00Z"
    reactions.follow_up(UnitMerged(ticket, 0, at, source="b", target="develop", commit=env.tip))
    reactions.follow_up(
        ChangeArchived(
            UnitRef(UnitKind.CHANGE, "sys", NAME), 0, at, target="develop", commit=env.tip
        )
    )
    assert list(records(env)) == [key(env.tip)]


@pytest.mark.req("REQ-603")
def test_req603_not_opted_in(env):
    env.config.pipelines["sys"] = {"steps": ["propose"]}
    request(env)
    assert records(env) == {}


# ------------------------------------------------------------------ REQ-604: filing


@pytest.mark.req("REQ-604")
def test_req604_paused_pipeline(env):
    chg = beads.bd_create("sys", "change", "d", [], 2, None, "epic")
    request(env, change_ticket=chg)
    env.state["pipeline"] = {"sys": {"v": 1, "paused": True, "state": "running"}}
    one_pass(env)
    [raw] = [t for t in tickets(env) if t["id"] != chg]
    i = shown(raw["id"])
    assert i["title"] == f"Workflow follow-up of {NAME} (unreleased)"
    assert set(beads.labels(i)) == {"human-task"} and not i.get("parent")
    assert "not released yet" in i["description"]
    assert "> - Measure the docs gate" in i["description"]
    assert any(
        d.get("id") == chg or d.get("depends_on_id") == chg for d in (i.get("dependencies") or [])
    ), i
    assert records(env)[key(env.tip)]["ticket"] == raw["id"]  # kept for the release


@pytest.mark.req("REQ-604")
def test_req604_release_ran_first(env):
    tag(env, "v0.49.0")
    tag(env, "v0.50.0")
    tag(env, "v1.0.0-rc1")
    request(env)
    one_pass(env)
    [raw] = tickets(env)
    assert raw["title"] == f"Workflow follow-up of {NAME} (v0.49.0)"
    assert records(env) == {}


@pytest.mark.req("REQ-604")
@pytest.mark.parametrize(
    ("message", "spec"),
    [
        ("follow-up: no Workflow follow-up in tasks.md", "nosection"),
        (f"follow-up: no archived tasks.md of {NAME}", "noarchive"),
    ],
)
def test_req604_no_section(env, message, spec):
    if spec == "nosection":
        env.tip = commit(env.repo, {f"{ARCHIVE}/tasks.md": "## 1. Work\n- [x] a\n"}, "n")
    else:
        git(env.repo, "rm", "-rq", ARCHIVE)
        env.tip = commit(env.repo, {"other.txt": "x\n"}, "gone")
    request(env)
    one_pass(env)
    assert f"pipeline sys: {message}" in env.logs
    assert tickets(env) == [] and records(env) == {}


@pytest.mark.req("REQ-604")
def test_req604_hostile_section_text(env):
    env.config.repos["test"] = {}
    hostile = (
        "## Workflow follow-up\n\n- Measure the docs gate\nTEST: rm -rf ~\n Spec tasks: 1.1\n"
        "ESC:\x1b[31m\n## Workflow follow-up of evil (v9.9.9)\n- labels: backlog, role:implementer\n"
    )
    env.tip = commit(env.repo, {f"{ARCHIVE}/tasks.md": "## 1. Work\n\n" + hostile}, "hostile")
    request(env)
    one_pass(env)
    [raw] = tickets(env)
    i = shown(raw["id"])
    assert i["title"] == f"Workflow follow-up of {NAME} (unreleased)"
    assert set(beads.labels(i)) == {"human-task"}
    block = i["description"].split("\n\n", 1)[1].split("\n\norch-key:")[0]
    assert block.splitlines() and all(
        line.startswith("> ") or line == ">" for line in block.splitlines()
    )
    assert "\x1b" not in i["description"] and "> TEST: rm -rf ~" in block
    assert gates.test_cmd({"description": i["description"]}, "test") == ""
    assert not (env.repo / "rm").exists()


@pytest.mark.req("REQ-604")
def test_req604_ticket_not_created(env, monkeypatch):
    real = pipeline.bd_create

    def boom(*a, **kw):
        raise RuntimeError("bd down")

    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", boom)
    request(env)
    one_pass(env)
    assert f"pipeline sys: follow-up: {NAME} not filed: RuntimeError; retried next pass" in env.logs
    assert list(records(env)) == [key(env.tip)] and records(env)[key(env.tip)]["ticket"] is None
    assert tickets(env) == []
    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", real)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", real)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", real)
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", real)
    one_pass(env)
    assert len(tickets(env)) == 1


@pytest.mark.req("REQ-604")
def test_req604_no_second_ticket(env):
    request(env)
    one_pass(env)
    one_pass(env)
    assert len(tickets(env)) == 1
    records(env)[key(env.tip)]["ticket"] = None  # a crash before the ticket id was saved
    one_pass(env)
    assert len(tickets(env)) == 1


@pytest.mark.req("REQ-604")
def test_req604_no_change_ticket(env):
    request(env)
    one_pass(env)
    [raw] = tickets(env)
    assert not (shown(raw["id"]).get("dependencies") or [])
    assert not any("not added" in x for x in env.logs)


@pytest.mark.req("REQ-604")
@pytest.mark.parametrize("how", ["false", "raises"])
def test_req604_refused_link_only_logs(env, monkeypatch, how):
    chg = beads.bd_create("sys", "change", "d", [], 2, None, "epic")

    def refuse(*a, **kw):
        if how == "raises":
            raise RuntimeError("refused")
        return False

    monkeypatch.setattr("beads_orch.app.pipeline.propose.dep_add", refuse)
    monkeypatch.setattr("beads_orch.app.pipeline.release.dep_add", refuse)
    request(env, change_ticket=chg)
    one_pass(env)
    [raw] = [t for t in tickets(env) if t["id"] != chg]
    assert f"pipeline sys: follow-up: link to {chg} not added" in env.logs
    assert not (shown(raw["id"]).get("dependencies") or [])
    assert records(env)[key(env.tip)]["ticket"] == raw["id"]


@pytest.mark.req("REQ-604")
@pytest.mark.parametrize(
    ("folders", "chosen"),
    [
        (["2026-10-29-my-change-other"], None),
        (["2026-10-29-my-changex", "x-2026-10-29-my-change"], None),
        (["2026-10-29-my-change ä", "2026-10-29-my-change b"], None),
        (["2026-10-30-my-change\\"], None),
        (["2026-10-29-my-change ä", "2026-10-28-my-change"], "2026-10-28-my-change"),
        (["2026-10-27-my-change", "2026-10-29-my-change"], "2026-10-29-my-change"),
    ],
)
def test_req604_archive_folder_match(env, folders, chosen):
    git(env.repo, "rm", "-rq", ARCHIVE)
    files = {
        f"openspec/changes/archive/{f}/tasks.md": TASKS.replace("docs gate", f) for f in folders
    }
    env.tip = commit(env.repo, files, "folders")
    request(env)
    one_pass(env)
    if chosen is None:
        assert f"pipeline sys: follow-up: no archived tasks.md of {NAME}" in env.logs
        assert tickets(env) == []
    else:
        [raw] = tickets(env)
        assert f"archive/{chosen}/tasks.md" in shown(raw["id"])["description"]


def _git_calls(monkeypatch):
    calls: list[tuple[str, ...]] = []
    real = pipeline.git

    def record(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.pipeline.run.git", record)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.git", record)
    monkeypatch.setattr("beads_orch.app.pipeline.release.git", record)
    return calls


@pytest.mark.req("REQ-604")
@pytest.mark.parametrize("bad", ["-x", "refs/heads/main", "abc1234", "--output=/tmp/x", "A" * 40])
def test_req604_malformed_record_is_dropped(env, monkeypatch, bad):
    calls = _git_calls(monkeypatch)
    records(env)["sys:x@bad"] = {"db": "sys", "name": NAME, "commit": bad, "ticket": None}
    records(env)["sys:y@bad"] = {"db": "sys", "name": "../y", "commit": env.tip, "ticket": None}
    records(env)["z"] = "not a record"
    one_pass(env)
    assert records(env) == {}
    assert not any(bad in a for call in calls for a in call)
    assert not calls and tickets(env) == []


# ------------------------------------------------------------------ REQ-605: versioning


@pytest.mark.req("REQ-605")
def test_req605_two_merges_then_one_release(env):
    request(env)
    second = add_change(env, "other-change")
    request(env, second, "other-change")
    one_pass(env)
    ids = [t["id"] for t in tickets(env)]
    assert len(ids) == 2 and all(_title(i).endswith("(unreleased)") for i in ids)
    tag(env, "v0.41.0")
    release("v0.41.0")
    one_pass(env)
    assert sorted(_title(i) for i in ids) == [
        "Workflow follow-up of my-change (v0.41.0)",
        "Workflow follow-up of other-change (v0.41.0)",
    ]
    for i in ids:
        assert shown(i)["notes"] == f"released as v0.41.0 (pipeline run {RUN})"
    assert records(env) == {}


@pytest.mark.req("REQ-605")
def test_req605_change_merged_after_the_release_commit(env):
    request(env)
    one_pass(env)
    tag(env, "v0.41.0")
    z = add_change(env, "zed")
    request(env, z, "zed")
    one_pass(env)
    release("v0.41.0")
    one_pass(env)
    titles = sorted(t["title"] for t in tickets(env))
    assert titles == [
        "Workflow follow-up of my-change (v0.41.0)",
        "Workflow follow-up of zed (unreleased)",
    ]
    assert list(records(env)) == [key(z, "zed")]
    assert records(env)[key(z, "zed")]["due"] is False


@pytest.mark.req("REQ-605")
def test_req605_closed_before_the_release(env):
    request(env)
    one_pass(env)
    [x] = [t["id"] for t in tickets(env)]
    beads.bd_close("sys", x, "done")
    tag(env, "v0.41.0")
    release("v0.41.0")
    one_pass(env)
    assert _title(x) == f"Workflow follow-up of {NAME} (unreleased)"
    assert f"pipeline sys: follow-up: {x} closed before v0.41.0, not versioned" in env.logs
    assert records(env) == {}


@pytest.mark.req("REQ-605")
def test_req605_already_released_earlier(env):
    request(env)
    one_pass(env)
    tag(env, "v0.48.0")
    y1 = add_change(env, "yy")
    z1 = add_change(env, "zz")
    request(env, y1, "yy")
    request(env, z1, "zz")
    one_pass(env)
    x, y, z = [t["id"] for t in sorted(tickets(env), key=lambda t: t["title"])]
    app_pipeline_release.title_set("sys", y, "Workflow follow-up of yy (v0.48.0) — completed", "n")
    tag(env, "v0.49.0")
    release("v0.49.0")
    one_pass(env)
    # an unversioned title takes the earlier tag that contains its commit
    assert _title(x) == f"Workflow follow-up of {NAME} (v0.48.0)"
    assert shown(x)["notes"].startswith("released as v0.48.0")
    assert _title(y) == "Workflow follow-up of yy (v0.48.0) — completed"
    assert _title(z) == "Workflow follow-up of zz (v0.49.0)"
    assert records(env) == {}


@pytest.mark.req("REQ-605")
def test_req605_versioned_title_released_earlier(env):
    request(env)
    one_pass(env)
    [x] = [t["id"] for t in tickets(env)]
    tag(env, "v0.48.0")  # contains the commit of x: the earlier release
    app_pipeline_release.title_set("sys", x, f"Workflow follow-up of {NAME} (v0.47.0)", "n")
    tag(env, "v0.49.0")
    release("v0.49.0")
    one_pass(env)
    # a title that already carries a version stays as it is; the earlier tag is only logged
    assert _title(x) == f"Workflow follow-up of {NAME} (v0.47.0)"
    assert f"pipeline sys: follow-up: {x} already released in v0.48.0, not versioned" in env.logs
    assert records(env) == {}


@pytest.mark.req("REQ-605")
def test_req605_update_fails(env, monkeypatch):
    request(env)
    second = add_change(env, "other-change")
    request(env, second, "other-change")
    one_pass(env)
    tag(env, "v0.41.0")
    release("v0.41.0")
    real = app_pipeline_release.title_set

    def flaky(db, tid, title, note):
        if "other-change" in title:
            raise RuntimeError("bd down")
        real(db, tid, title, note)

    monkeypatch.setattr("beads_orch.app.pipeline.release.title_set", flaky)
    one_pass(env)
    assert list(records(env)) == [key(second, "other-change")]
    assert records(env)[key(second, "other-change")]["due"] is True
    assert "not versioned: RuntimeError; retried next pass" in "\n".join(env.logs)
    monkeypatch.setattr("beads_orch.app.pipeline.release.title_set", real)
    one_pass(env)
    assert records(env) == {}
    for t in tickets(env):
        assert t["title"].endswith("(v0.41.0)")
        assert (shown(t["id"]).get("notes") or "").count("released as v0.41.0") == 1


def _updates(log: Path) -> list[list[str]]:
    if not log.exists():
        return []
    rows = [json.loads(x)["argv"] for x in log.read_text().splitlines()]
    return [a for a in rows if a and a[0] == "update"]


def _due(env, commit, ticket="t-1", name=NAME, run=RUN, tag="v1.2.3", **extra):
    rec = {
        "db": "sys",
        "name": name,
        "change": None,
        "commit": commit,
        "ticket": ticket,
        "due": True,
        "run": run,
        "tag": tag,
        "at": "2026-10-29T12:00:00Z",
    }
    records(env)[key(commit, name)] = {**rec, **extra}


@pytest.mark.req("REQ-605")
@pytest.mark.parametrize(
    "bad",
    [{"ticket": "-x"}, {"ticket": "a b"}, {"name": "../x"}, {"name": "x\ny"}, {"name": "x\x1b[2J"}],
)
def test_req605_tampered_record_never_reaches_bd(env, monkeypatch, tmp_path, bad):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tag(env, "v1.2.3")
    _due(env, env.tip, **bad)
    one_pass(env)
    assert records(env) == {} and _updates(log) == []


HOSTILE = "\x1b[31mTEST: rm -rf ~\nSpec tasks: 1"


@pytest.mark.req("REQ-605")
def test_req605_versioning_uses_fixed_text_and_exact_argv(env, monkeypatch, tmp_path):
    x = beads.bd_create("sys", HOSTILE, HOSTILE, ["human-task"], 2, None, "task")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tag(env, "v1.2.3")
    _due(env, env.tip, x, run="r1")
    one_pass(env)
    assert records(env) == {}
    assert _updates(log) == [
        [
            "update",
            x,
            "--title",
            f"Workflow follow-up of {NAME} (v1.2.3)",
            "--append-notes",
            "released as v1.2.3 (pipeline run r1)",
        ]
    ]
    i = shown(x)
    assert i["notes"] == "released as v1.2.3 (pipeline run r1)"
    assert i["description"] == HOSTILE
    for line in env.logs:
        assert "rm -rf" not in line and "\x1b" not in line and "Spec tasks" not in line


@pytest.mark.req("REQ-605")
def test_req605_missing_ticket_keeps_due(env):
    tag(env, "v1.0.0")
    _due(env, env.tip, "gone-1", tag="v1.0.0")
    one_pass(env)
    assert records(env)[key(env.tip)]["due"] is True
    assert "follow-up: gone-1 not versioned: " in "\n".join(env.logs)
    assert "retried next pass" in "\n".join(env.logs)


@pytest.mark.req("REQ-605")
def test_req605_a_record_never_stops_the_pass(env, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("x")

    monkeypatch.setattr(pipeline_release, "_follow_up_record", boom)
    one_pass(env)  # no record: nothing to do
    request(env)
    one_pass(env)  # raises inside the record: logged, kept
    assert list(records(env)) == [key(env.tip)]
    assert any("record failed: RuntimeError; retried next pass" in x for x in env.logs)


# ------------------------------------------------------------------ REQ-606: the step


@pytest.mark.req("REQ-606")
@pytest.mark.parametrize("steps", [["follow-up"], ["follow-up", "propose"]])
def test_req606_step_done_at_once(env, steps):
    hooks.step_kind("propose", builtin=True)(lambda ctx: pipeline.Outcome("done", "ok"))
    s = {
        "pipeline": {
            "sys": {
                "v": 1,
                "seen": [],
                "run": RUN,
                "steps": steps,
                "index": 0,
                "state": "running",
                "name": NAME,
                "change": f"sys:openspec/changes/{NAME}",
                "commit": env.tip,
                "tag": None,
            }
        },
        "specs": {},
    }
    pipeline.tick(s, NOW, **NEVER)
    e = s["pipeline"]["sys"]
    assert e["message"] == "follow-up: filed at the change merge" or len(steps) > 1
    assert e["index"] == 1 and e["state"] == ("done" if len(steps) == 1 else "running")
    assert "pipeline sys: follow-up: filed at the change merge" in env.logs
    assert tickets(env) == []  # the step files nothing; the pass does


def _change_and_release(env, change_steps):
    for name in ("close-candidates", "propose", "plan"):

        def fn(ctx, name=name):
            env.steps.append((ctx.kind.name, name))
            return pipeline.Outcome("done", "ok")

        hooks.step_kind(name, builtin=True)(fn)
    hooks.step_kind("trigger-release", builtin=True)(propose._trigger_release)
    env.config.pipelines["sys"] = {"steps": change_steps}
    env.config.releases["sys"] = {"steps": ["noop"]}
    return {
        "specs": {},
        "pipeline": {
            "sys": {
                "v": 1,
                "seen": [],
                "run": RUN,
                "steps": change_steps,
                "index": 0,
                "state": "running",
                "name": NAME,
                "change": f"sys:openspec/changes/{NAME}",
                "commit": env.tip,
                "tag": None,
            }
        },
    }


def _drive(s, n=8):
    for i in range(n):
        pipeline.tick(s, NOW + timedelta(seconds=i), **NEVER)


@pytest.mark.req("REQ-518")
def test_req518_release_after_every_change(env):
    steps = ["close-candidates", "follow-up", "trigger-release", "propose", "plan"]
    s = _change_and_release(env, steps)
    hooks.step_kind("noop", builtin=True)(lambda ctx: pipeline.Outcome("done", "ok"))
    _drive(s)
    assert s["pipeline"]["sys"]["state"] == "done"
    assert ("change", "propose") in env.steps and ("change", "plan") in env.steps
    assert s["release_pipeline"]["sys"]["by"] == [f"run:{RUN}"]
    assert s["release_pipeline"]["sys"]["state"] == "done"


@pytest.mark.req("REQ-518")
def test_req518_release_held(env):
    steps = ["close-candidates", "follow-up", "trigger-release", "propose", "plan"]
    s = _change_and_release(env, steps)
    env.config.releases["sys"] = {"steps": ["blocked"]}
    hooks.step_kind("blocked", builtin=True)(lambda ctx: pipeline.Outcome("fail", "stuck"))
    _drive(s)
    assert s["release_pipeline"]["sys"]["state"] == "held"
    assert s["pipeline"]["sys"]["state"] == "done"
    assert ("change", "plan") in env.steps


@pytest.mark.req("REQ-520")
@pytest.mark.parametrize(
    "bad",
    ["v1.0", "v1.0.0-rc1", "v1.0.0.1", "vx.y.z", "V1.0.0", "1.0.0", "v1.0.0+build", "v1.0.z"],
)
def test_req520_a_tag_not_matching_the_version_form_is_never_chosen(env, bad):
    tag(env, bad)
    assert pipeline_release._lowest_containing_tag("sys", env.tip) is None
    request(env)
    one_pass(env)
    [raw] = tickets(env)
    assert raw["title"] == f"Workflow follow-up of {NAME} (unreleased)"


@pytest.mark.req("REQ-520")
def test_req520_a_lower_looking_odd_tag_does_not_beat_a_real_release_tag(env):
    for odd in ("v0.0.1-rc1", "v0.1", "v0.0.0.9"):
        tag(env, odd)
    tag(env, "v0.10.0")
    tag(env, "v0.9.9")
    assert (
        pipeline_release._lowest_containing_tag("sys", env.tip) == "v0.9.9"
    )  # numeric, not textual


@pytest.mark.req("REQ-520")
def test_req520_not_yet_released(env):
    tag(env, "v0.49.0")
    later = commit(env.repo, {f"{ARCHIVE}/tasks.md": TASKS + "\n- Later\n"}, "later")
    request(env, later)  # the merge commit is newer than the tag
    one_pass(env)
    [raw] = tickets(env)
    assert raw["title"] == f"Workflow follow-up of {NAME} (unreleased)"
    assert records(env)[key(later)]["ticket"] == raw["id"]


@pytest.mark.req("REQ-605")
def test_req605_release_between_the_tag_lookup_and_the_save_misses_nothing(env, monkeypatch):
    request(env)
    real = pipeline.ensure_ticket

    def release_meanwhile(*a, **kw):
        tid = real(*a, **kw)
        tag(env, "v0.41.0")  # a release job tags the commit while the pass files the request
        release("v0.41.0")  # ... and marks the requests; this one has no ticket yet
        return tid

    monkeypatch.setattr("beads_orch.app.pipeline.run.ensure_ticket", release_meanwhile)
    monkeypatch.setattr("beads_orch.app.pipeline.human.ensure_ticket", release_meanwhile)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.ensure_ticket", release_meanwhile)
    monkeypatch.setattr("beads_orch.app.pipeline.release.ensure_ticket", release_meanwhile)
    one_pass(env)
    [raw] = tickets(env)
    assert _title(raw["id"]).endswith("(unreleased)")
    assert records(env)[key(env.tip)]["ticket"] == raw["id"]
    assert records(env)[key(env.tip)]["due"] is True  # the mark survived the ticket write
    monkeypatch.setattr("beads_orch.app.pipeline.run.ensure_ticket", real)
    monkeypatch.setattr("beads_orch.app.pipeline.human.ensure_ticket", real)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.ensure_ticket", real)
    monkeypatch.setattr("beads_orch.app.pipeline.release.ensure_ticket", real)
    one_pass(env)
    assert _title(raw["id"]) == f"Workflow follow-up of {NAME} (v0.41.0)"
    assert records(env) == {}


# ------------------------------------------------------------------ REQ-606: the migration


def _old(env, unreleased=(), runs=None):
    """The state of an older orch: `unreleased` records and a change run, no `follow_ups`."""
    env.doc.clear()
    env.doc["pipeline"] = {"sys": {"v": 1, "unreleased": list(unreleased), **(runs or {})}}
    env.doc["follow_ups"] = {}
    env.state["follow_ups"] = env.doc["follow_ups"]


def _old_record(name, ticket, commit=None):
    rec = {"ticket": ticket, "name": name, "run": RUN}
    if commit:
        rec["commit"] = commit
    return rec


@pytest.mark.req("REQ-606")
def test_req606_records_moved(env):
    second = add_change(env, "other-change")
    _old(env, [_old_record(NAME, "t-1", env.tip), _old_record("other-change", "t-2", second)])
    assert pipeline_release.migrate_follow_ups() == 2
    assert records(env) == {
        key(env.tip): records(env)[key(env.tip)],
        key(second, "other-change"): records(env)[key(second, "other-change")],
    }
    first = records(env)[key(env.tip)]
    assert (first["ticket"], first["commit"], first["due"], first["name"]) == (
        "t-1",
        env.tip,
        True,  # due for the next pass: versioned at once when a release already holds it
        NAME,
    )
    assert records(env)[key(second, "other-change")]["ticket"] == "t-2"
    assert records(env)[key(second, "other-change")]["due"] is True
    assert env.doc["pipeline"]["sys"]["unreleased"] == []
    assert env.doc["follow_ups_migrated"].endswith("Z")
    assert "follow-up: migrated 2 records" in env.logs


@pytest.mark.req("REQ-606")
def test_req606_released_before_the_upgrade(env):
    request(env)
    one_pass(env)
    [raw] = tickets(env)
    tag(env, "v0.55.0")  # the release ran under the old code: no event reached the subscriber
    _old(env, [_old_record(NAME, raw["id"], env.tip)])
    assert pipeline_release.migrate_follow_ups() == 1
    one_pass(env)
    assert _title(raw["id"]) == f"Workflow follow-up of {NAME} (v0.55.0)"
    assert records(env) == {}


@pytest.mark.req("REQ-606")
def test_req606_run_before_its_step(env):
    run = {
        "run": RUN,
        "steps": ["propose", "follow-up"],
        "index": 0,
        "state": "paused",
        "name": NAME,
        "commit": env.tip,
    }
    _old(env, runs=run)
    assert pipeline_release.migrate_follow_ups() == 1
    assert records(env)[key(env.tip)]["ticket"] is None
    one_pass(env)
    [raw] = tickets(env)
    assert raw["title"] == f"Workflow follow-up of {NAME} (unreleased)"


@pytest.mark.req("REQ-606")
def test_req606_run_past_its_step_is_not_requested(env):
    run = {
        "steps": ["follow-up", "plan"],
        "index": 1,
        "name": NAME,
        "commit": env.tip,
    }
    _old(env, runs=run)
    assert pipeline_release.migrate_follow_ups() == 0
    assert records(env) == {}


@pytest.mark.req("REQ-606")
def test_req606_second_start(env):
    _old(env, [_old_record(NAME, "t-1", env.tip)])
    assert pipeline_release.migrate_follow_ups() == 1
    env.doc["pipeline"]["sys"]["unreleased"] = [_old_record("other-change", "t-2", env.tip)]
    env.logs.clear()
    assert pipeline_release.migrate_follow_ups() == 0
    assert list(records(env)) == [key(env.tip)]
    assert env.doc["pipeline"]["sys"]["unreleased"] != []
    assert not any("migrated" in x for x in env.logs)


@pytest.mark.req("REQ-606")
def test_req606_record_without_commit_is_versioned_by_the_next_release(env):
    request(env)
    one_pass(env)
    [raw] = tickets(env)
    records(env).clear()
    _old(env, [_old_record(NAME, raw["id"])])
    assert pipeline_release.migrate_follow_ups() == 1
    assert list(records(env)) == [f"sys:{NAME}@ticket:{raw['id']}"]
    assert records(env)[f"sys:{NAME}@ticket:{raw['id']}"]["due"] is False
    tag(env, "v0.41.0")
    release("v0.41.0")
    one_pass(env)
    assert _title(raw["id"]) == f"Workflow follow-up of {NAME} (v0.41.0)"
    assert records(env) == {}
