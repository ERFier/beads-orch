"""The `follow-up` pipeline step (ADR-0062, REQ-326) on a temporary git repo and the fake bd."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import beads, gitops, hooks, pipeline
from beads_orch.app import events, reactions
from tests.conftest import install_fakes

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
    for mod in (gitops, pipeline):
        monkeypatch.setattr(mod, "C", config)
    for mod in (gitops, pipeline, beads):
        monkeypatch.setattr(mod, "repo_path", lambda db: repo)
    import beads_orch.specs as specs

    monkeypatch.setattr(specs, "repo_path", lambda db: repo)
    for mod in (gitops, pipeline, specs):
        monkeypatch.setattr(mod, "base_of", lambda db: "develop")
    monkeypatch.setattr(pipeline, "log", out.logs.append)
    monkeypatch.setattr(pipeline, "save_state", lambda s: None)
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: None)
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    hooks.step_kind("follow-up", builtin=True)(pipeline._follow_up)
    return out


def start(env, change_ticket="chg-1", **entry):
    e = {
        "v": 1,
        "seen": [],
        "run": "r1",
        "steps": ["follow-up"],
        "index": 0,
        "state": "running",
        "name": NAME,
        "change": f"openspec/changes/{NAME}",
        "commit": env.tip,
        "tag": "v1.0.0",
    }
    e.update(entry)
    s: dict = {"pipeline": {"sys": e}, "specs": {}}
    if e["change"]:
        s["specs"][e["change"]] = {"change_ticket": change_ticket}
    return s


def tick(s):
    pipeline.tick(s, NOW, **NEVER)
    return s["pipeline"]["sys"]


def tickets(env):
    db = env.repo / ".beads" / "db.json"
    if not db.exists():
        return []
    d = json.loads(db.read_text())
    return list(d["i"].values())


def shown(tid):
    return beads.issue("sys", tid)


@pytest.mark.req("REQ-326")
def test_req326_follow_up_after_release(env):
    env_chg = beads.bd_create("sys", "change", "d", [], 2, None, "epic")
    e = tick(start(env, change_ticket=env_chg))
    assert e["state"] == "done" and e["index"] == 1
    tid = e["message"].removeprefix("created ")
    i = shown(tid)
    assert "human-task" in beads.labels(i)
    assert not i.get("parent")
    assert not any(lb.startswith("change:") for lb in beads.labels(i))
    assert "> - Measure the docs gate" in i["description"]
    assert i["title"] == f"Workflow follow-up of {NAME} (v1.0.0)"
    assert any(
        d.get("id") == env_chg or d.get("depends_on_id") == env_chg
        for d in (i.get("dependencies") or [])
    ), i


@pytest.mark.req("REQ-326")
@pytest.mark.parametrize("steps", [["follow-up"], ["follow-up", "propose"]])
def test_req326_unreleased(env, steps):
    chg = beads.bd_create("sys", "change", "d", [], 2, None, "epic")
    e = tick(start(env, change_ticket=chg, tag=None, steps=steps, run=RUN))
    assert e["state"] == ("done" if len(steps) == 1 else "running") and e["index"] == 1
    [raw] = [t for t in tickets(env) if t["title"].startswith("Workflow follow-up")]
    assert e["message"] == f"created {raw['id']}"
    i = shown(raw["id"])
    assert i["title"] == f"Workflow follow-up of {NAME} (unreleased)"
    assert set(beads.labels(i)) == {"human-task"} and not i.get("parent")
    assert f"Workflow follow-up of change {NAME}, merged at {env.tip[:12]}" in i["description"]
    assert "not released yet" in i["description"]
    assert "> - Measure the docs gate" in i["description"]
    assert any(
        d.get("id") == chg or d.get("depends_on_id") == chg for d in (i.get("dependencies") or [])
    ), i
    assert e["unreleased"] == [{"ticket": i["id"], "name": NAME, "run": RUN, "commit": env.tip}]


@pytest.mark.req("REQ-356")
def test_req356_resume_files_no_second_ticket(env):
    s = start(env, tag=None, run=RUN)
    e = tick(s)
    [first] = tickets(env)
    e["state"] = "running"  # a resume after the saved `created <id>`
    e["index"] = 0
    e["unreleased"] = [{"ticket": first["id"], "name": NAME, "run": RUN}]
    e = tick(s)
    assert len(tickets(env)) == 1
    assert e["state"] == "done" and e["message"] == f"created {first['id']}"


@pytest.mark.req("REQ-326")
@pytest.mark.parametrize(
    ("entry", "message", "spec"),
    [
        ({"name": None, "change": None}, "follow-up skipped: no change in this run", "openspec"),
        ({}, "follow-up skipped: not an OpenSpec change", "speckit"),
        ({}, "follow-up: no Workflow follow-up in tasks.md", "nosection"),
        ({}, f"follow-up: no archived tasks.md of {NAME}", "noarchive"),
    ],
)
def test_req326_skips(env, entry, message, spec):
    if spec == "speckit":
        git(env.repo, "rm", "-rq", "openspec")
        env.tip = commit(env.repo, {".specify/x": "x\n"}, "speckit")
    elif spec == "nosection":
        env.tip = commit(env.repo, {f"{ARCHIVE}/tasks.md": "## 1. Work\n- [x] a\n"}, "n")
    elif spec == "noarchive":
        git(env.repo, "rm", "-rq", ARCHIVE)
        env.tip = commit(env.repo, {"other.txt": "x\n"}, "gone")
    e = tick(start(env, **entry))
    assert e["state"] == "done" and e["message"] == message
    assert f"pipeline sys: {message}" in env.logs
    assert tickets(env) == []


@pytest.mark.req("REQ-326")
def test_req326_archive_at_change_merge(env):
    commit(env.repo, {f"{ARCHIVE}/tasks.md": TASKS.replace("docs gate", "LATER EDIT")}, "later")
    e = tick(start(env))
    i = shown(e["message"].removeprefix("created "))
    assert "Measure the docs gate" in i["description"] and "LATER EDIT" not in i["description"]


@pytest.mark.req("REQ-326")
def test_req326_create_fails(env, monkeypatch):
    real = pipeline.bd_create

    def boom(*a, **kw):
        raise RuntimeError("bd down")

    monkeypatch.setattr(pipeline, "bd_create", boom)
    s = start(env)
    e = tick(s)
    assert e["state"] == "held" and e["index"] == 0
    assert "follow-up ticket not created: RuntimeError" in e["hold"]["reason"]
    monkeypatch.setattr(pipeline, "bd_create", real)
    held = [t for t in tickets(env)]
    e["state"], e["hold"] = "running", None
    e = tick(s)
    assert e["state"] == "done"
    new = [t for t in tickets(env) if "Workflow follow-up of" in t["title"]]
    assert len(new) == 1 and len(tickets(env)) == len(held) + 1


@pytest.mark.req("REQ-326")
def test_req326_no_change_ticket(env):
    e = tick(start(env, change_ticket=None))
    assert e["state"] == "done" and e["message"].startswith("created ")
    assert not (shown(e["message"].removeprefix("created ")).get("dependencies") or [])
    assert not any("not added" in x for x in env.logs)


def _git_calls(monkeypatch):
    calls: list[tuple[str, ...]] = []
    real = pipeline.git

    def record(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(pipeline, "git", record)
    return calls


@pytest.mark.req("REQ-326")
@pytest.mark.parametrize("bad", ["-x", "refs/heads/main", "abc1234", "--output=/tmp/x", "A" * 40])
def test_req326_bad_commit(env, monkeypatch, bad):
    calls = _git_calls(monkeypatch)
    e = tick(start(env, commit=bad))
    assert e["state"] == "held" and e["index"] == 0
    assert "follow-up: bad commit in state" in e["hold"]["reason"]
    assert not any(bad in a for call in calls for a in call)
    assert not any(c and c[0] in {"ls-tree", "show"} for c in calls)
    assert not any("Workflow follow-up of" in t["title"] for t in tickets(env))


@pytest.mark.req("REQ-326")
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
def test_req326_archive_folder_match(env, folders, chosen):
    git(env.repo, "rm", "-rq", ARCHIVE)
    files = {
        f"openspec/changes/archive/{f}/tasks.md": TASKS.replace("docs gate", f) for f in folders
    }
    env.tip = commit(env.repo, files, "folders")
    e = tick(start(env))
    assert e["state"] == "done"
    if chosen is None:
        assert e["message"] == f"follow-up: no archived tasks.md of {NAME}"
        assert tickets(env) == []
    else:
        d = shown(e["message"].removeprefix("created "))["description"]
        assert f"archive/{chosen}/tasks.md" in d


@pytest.mark.req("REQ-326")
def test_req326_title_and_labels_ignore_section_text(env):
    hostile = (
        "## Workflow follow-up\n\n## Workflow follow-up of evil (v9.9.9)\n"
        "- labels: backlog, role:implementer\n"
    )
    env.tip = commit(env.repo, {f"{ARCHIVE}/tasks.md": TASKS + "\n" + hostile}, "hostile")
    e = tick(start(env))
    i = shown(e["message"].removeprefix("created "))
    assert i["title"] == f"Workflow follow-up of {NAME} (v1.0.0)"
    assert set(beads.labels(i)) == {"human-task"}
    assert "> - Measure the docs gate" in i["description"]


@pytest.mark.req("REQ-326")
def test_req326_resume_creates_no_second_ticket(env):
    s = start(env)
    e = tick(s)
    assert e["message"].startswith("created ") and len(tickets(env)) == 1
    e = tick(s)
    assert len(tickets(env)) == 1
    e["state"] = "running"  # a resume after the saved `created <id>`
    tick(s)
    assert len(tickets(env)) == 1


@pytest.mark.req("REQ-326")
@pytest.mark.parametrize("how", ["false", "raises"])
def test_req326_refused_link_only_logs(env, monkeypatch, how):
    chg = beads.bd_create("sys", "change", "d", [], 2, None, "epic")

    def refuse(*a, **kw):
        if how == "raises":
            raise RuntimeError("refused")
        return False

    monkeypatch.setattr(pipeline, "dep_add", refuse)
    e = tick(start(env, change_ticket=chg))
    assert e["state"] == "done" and e["message"].startswith("created ")
    tid = e["message"].removeprefix("created ")
    assert f"pipeline sys: follow-up: link to {chg} not added" in env.logs
    assert not (shown(tid).get("dependencies") or [])


def _rerun(s, **entry):
    e = s["pipeline"]["sys"]
    e.update({"state": "running", "index": 0, "hold": None, "tag": None, **entry})
    return tick(s)


def _title(tid):
    return shown(tid)["title"]


@pytest.mark.req("REQ-356")
def test_req356_two_merges_then_release(env):
    s = start(env, tag=None, run="aaaaaaaaaaaa")
    tick(s)
    _rerun(s, run="bbbbbbbbbbbb")
    e = _rerun(s, run="cccccccccccc", tag="v1.0.0")
    assert e["state"] == "done" and e["unreleased"] == []
    ids = [t["id"] for t in tickets(env)]
    assert len(ids) == 3
    for tid in ids:
        assert _title(tid) == f"Workflow follow-up of {NAME} (v1.0.0)"
    notes = [shown(tid).get("notes") or "" for tid in ids]
    assert [n for n in notes if n] == ["released as v1.0.0 (pipeline run cccccccccccc)"] * 2
    assert e["message"] == f"created {ids[2]}"


@pytest.mark.req("REQ-356")
@pytest.mark.parametrize("case", ["closed", "nothing-released", "no-change"])
def test_req356_skips_and_keeps(env, case):
    s = start(env, tag=None, run="aaaaaaaaaaaa")
    tick(s)
    [x] = [t["id"] for t in tickets(env)]
    if case == "closed":
        beads.bd_close("sys", x, "done")
        e = _rerun(s, run="bbbbbbbbbbbb", tag="v1.0.0")
        assert _title(x) == f"Workflow follow-up of {NAME} (unreleased)"
        assert f"pipeline sys: follow-up: {x} closed before v1.0.0, not versioned" in env.logs
        assert e["unreleased"] == []
    elif case == "nothing-released":
        e = _rerun(s, run="bbbbbbbbbbbb")
        assert _title(x) == f"Workflow follow-up of {NAME} (unreleased)"
        assert [r["ticket"] for r in e["unreleased"]][0] == x and len(e["unreleased"]) == 2
    else:
        e = _rerun(s, run="bbbbbbbbbbbb", tag="v1.0.0", name=None, change=None)
        assert _title(x) == f"Workflow follow-up of {NAME} (v1.0.0)"
        assert e["state"] == "done" and e["message"] == "follow-up skipped: no change in this run"
        assert e["unreleased"] == []


@pytest.mark.req("REQ-356")
def test_req356_update_fails(env, monkeypatch):
    s = start(env, tag=None, run="aaaaaaaaaaaa")
    tick(s)
    _rerun(s, run="bbbbbbbbbbbb")
    [x, y] = [t["id"] for t in tickets(env)]
    real = pipeline.title_set

    def flaky(db, tid, title, note):
        if tid == y:
            raise RuntimeError("bd down")
        real(db, tid, title, note)

    monkeypatch.setattr(pipeline, "title_set", flaky)
    e = _rerun(s, run="cccccccccccc", tag="v1.0.0", name=None, change=None)
    assert e["state"] == "held" and e["index"] == 0
    assert f"follow-up: {y} not versioned: RuntimeError" in e["hold"]["reason"]
    assert [r["ticket"] for r in e["unreleased"]] == [y]
    monkeypatch.setattr(pipeline, "title_set", real)
    e["state"], e["hold"] = "running", None
    e = tick(s)
    assert e["state"] == "done" and e["unreleased"] == []
    for tid in (x, y):
        assert _title(tid).endswith("(v1.0.0)")
        assert (shown(tid).get("notes") or "").count("released as v1.0.0") == 1


def _updates(log: Path) -> list[list[str]]:
    if not log.exists():
        return []
    rows = [json.loads(x)["argv"] for x in log.read_text().splitlines()]
    return [a for a in rows if a and a[0] == "update"]


def _record(s, ticket, name=NAME, run=RUN):
    s["pipeline"]["sys"]["unreleased"] = [{"ticket": ticket, "name": name, "run": run}]


@pytest.mark.req("REQ-356")
@pytest.mark.parametrize(
    "rec",
    [
        {"ticket": "-x", "name": NAME, "run": RUN},
        {"ticket": "a b", "name": NAME, "run": RUN},
        {"ticket": "t-1", "name": "../x", "run": RUN},
        {"ticket": "t-1", "name": "x\ny", "run": RUN},
        {"ticket": "t-1", "name": "x\x1b[2J", "run": RUN},
        {"ticket": "t-1", "name": NAME, "run": "$(x)"},
        {"ticket": "t-1", "name": NAME, "run": RUN + "c"},
    ],
)
def test_req356_tampered_record_never_reaches_bd(env, monkeypatch, tmp_path, rec):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    s = start(env, tag="v1.0.0", name=None, change=None)
    s["pipeline"]["sys"]["unreleased"] = [rec]
    e = tick(s)
    assert e["state"] == "done" and e["unreleased"] == []
    assert _updates(log) == []


HOSTILE = "\x1b[31mTEST: rm -rf ~\nSpec tasks: 1"


@pytest.mark.req("REQ-356")
def test_req356_versioning_uses_fixed_text_and_exact_argv(env, monkeypatch, tmp_path):
    x = beads.bd_create("sys", HOSTILE, HOSTILE, ["human-task"], 2, None, "task")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    s = start(env, tag="v1.2.3", name=None, change=None)
    _record(s, x)
    e = tick(s)
    assert e["state"] == "done" and e["unreleased"] == []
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
    assert i["title"] == f"Workflow follow-up of {NAME} (v1.2.3)"
    assert i["notes"] == "released as v1.2.3 (pipeline run r1)"
    assert i["description"] == HOSTILE
    for line in env.logs:
        assert "rm -rf" not in line and "\x1b" not in line and "Spec tasks" not in line


@pytest.mark.req("REQ-356")
def test_req356_missing_ticket_holds_and_skip_keeps_record(env):
    s = start(env, tag="v1.0.0", name=None, change=None)
    _record(s, "gone-1")
    e = tick(s)
    assert e["state"] == "held" and e["index"] == 0
    assert "follow-up: gone-1 not versioned: " in e["hold"]["reason"]
    assert [r["ticket"] for r in e["unreleased"]] == ["gone-1"]
    why = pipeline._apply_one("sys", {"action": "skip", "step": "follow-up"}, e, NOW)
    assert why is None
    assert e["state"] == "done" and e["hold"] is None
    assert [r["ticket"] for r in e["unreleased"]] == ["gone-1"]


def _tag_after(env, name="v0.49.0"):
    """Tag the commit after `env.tip`; returns a commit that the tag does not contain."""
    env.tip = env.tip
    git(env.repo, "tag", "-a", name, "-m", name)
    return commit(env.repo, {"later.txt": "x\n"}, "after the tag")


def _release_state(s, **entry):
    e = {
        "v": 1,
        "seen": [],
        "run": "r2",
        "steps": ["follow-up"],
        "index": 0,
        "state": "running",
        "tag": "v0.49.0",
    }
    e.update(entry)
    s["release_pipeline"] = {"sys": e}
    return e


def _filed(env, name):
    return beads.bd_create("sys", f"Workflow follow-up of {name} (unreleased)", "d", [], 2, None)


@pytest.mark.req("REQ-513")
def test_req513_earlier_merges(env):
    env.config.releases["sys"] = {"steps": ["follow-up"]}
    git(env.repo, "tag", "-a", "v0.49.0", "-m", "v0.49.0")
    x, y = _filed(env, "x"), _filed(env, "y")
    s = {"specs": {}}
    s["pipeline"] = {
        "sys": {
            "v": 1,
            "unreleased": [
                {"ticket": x, "name": "x", "run": RUN, "commit": env.tip},
                {"ticket": y, "name": "y", "run": RUN, "commit": env.tip},
            ],
        }
    }
    _release_state(s)
    pipeline.tick(s, NOW, **NEVER)
    e = s["release_pipeline"]["sys"]
    assert e["state"] == "done" and e["message"] == "follow-up skipped: no change in this run"
    assert _title(x) == "Workflow follow-up of x (v0.49.0)"
    assert _title(y) == "Workflow follow-up of y (v0.49.0)"
    assert s["pipeline"]["sys"]["unreleased"] == []
    assert len(tickets(env)) == 2


@pytest.mark.req("REQ-513")
def test_req513_change_merged_after_the_run_started(env):
    env.config.releases["sys"] = {"steps": ["follow-up"]}
    git(env.repo, "tag", "-a", "v0.49.0", "-m", "v0.49.0")
    later = commit(env.repo, {"later.txt": "x\n"}, "after the tag")
    x, z = _filed(env, "x"), _filed(env, "z")
    rec_z = {"ticket": z, "name": "z", "run": RUN, "commit": later}
    s = {
        "specs": {},
        "pipeline": {
            "sys": {
                "v": 1,
                "unreleased": [{"ticket": x, "name": "x", "run": RUN, "commit": env.tip}, rec_z],
            }
        },
    }
    _release_state(s)
    pipeline.tick(s, NOW, **NEVER)
    assert s["release_pipeline"]["sys"]["state"] == "done"
    assert _title(x) == "Workflow follow-up of x (v0.49.0)"
    assert _title(z) == "Workflow follow-up of z (unreleased)"
    assert s["pipeline"]["sys"]["unreleased"] == [rec_z]


@pytest.mark.req("REQ-520")
def test_req520_release_ran_first(env):
    git(env.repo, "tag", "-a", "v0.49.0", "-m", "v0.49.0")
    git(env.repo, "tag", "-a", "v0.50.0", "-m", "v0.50.0")
    git(env.repo, "tag", "-a", "v1.0.0-rc1", "-m", "rc")
    e = tick(start(env, tag=None, run=RUN))
    assert e["state"] == "done"
    [raw] = tickets(env)
    assert raw["title"] == f"Workflow follow-up of {NAME} (v0.49.0)"
    assert e["message"] == f"created {raw['id']}"
    assert e["unreleased"] == []


@pytest.mark.req("REQ-520")
def test_req520_not_yet_released(env):
    git(env.repo, "tag", "-a", "v0.49.0", "-m", "v0.49.0")
    tip = commit(env.repo, {f"{ARCHIVE}/tasks.md": TASKS + "\n- Later\n"}, "later")
    env.tip = tip  # the run's commit is newer than the tag
    e = tick(start(env, tag=None, run=RUN))
    [raw] = tickets(env)
    assert raw["title"] == f"Workflow follow-up of {NAME} (unreleased)"
    assert e["unreleased"] == [{"ticket": raw["id"], "name": NAME, "run": RUN, "commit": tip}]


def _change_and_release(env, change_steps):
    for name in ("close-candidates", "propose", "plan"):

        def fn(ctx, name=name):
            env.steps.append((ctx.kind.name, name))
            return pipeline.Outcome("done", "ok")

        hooks.step_kind(name, builtin=True)(fn)
    hooks.step_kind("trigger-release", builtin=True)(pipeline._trigger_release)
    env.config.pipelines["sys"] = {"steps": change_steps}
    env.config.releases["sys"] = {"steps": ["noop"]}
    s = start(env, tag=None, run=RUN, steps=change_steps)
    s["pipeline"]["sys"]["unreleased"] = []
    return s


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
    git(env.repo, "tag", "-a", bad, "-m", "not a release tag")
    assert pipeline._lowest_containing_tag("sys", env.tip) is None
    e = tick(start(env, tag=None, run=RUN))
    [raw] = tickets(env)
    assert raw["title"] == f"Workflow follow-up of {NAME} (unreleased)"
    assert [r["ticket"] for r in e["unreleased"]] == [raw["id"]]


@pytest.mark.req("REQ-520")
def test_req520_a_lower_looking_odd_tag_does_not_beat_a_real_release_tag(env):
    for odd in ("v0.0.1-rc1", "v0.1", "v0.0.0.9"):
        git(env.repo, "tag", "-a", odd, "-m", "odd")
    git(env.repo, "tag", "-a", "v0.10.0", "-m", "real")
    git(env.repo, "tag", "-a", "v0.9.9", "-m", "real")
    assert pipeline._lowest_containing_tag("sys", env.tip) == "v0.9.9"  # numeric, not textual


@pytest.mark.req("REQ-513")
def test_followup_earlier_release_and_versioned_title_are_not_reversioned(env):
    env.config.releases["sys"] = {"steps": ["follow-up"]}
    git(env.repo, "tag", "-a", "v0.48.0", "-m", "v0.48.0")
    old = commit(env.repo, {"next.txt": "x\n"}, "after v0.48.0")
    git(env.repo, "tag", "-a", "v0.49.0", "-m", "v0.49.0")
    x = _filed(env, "x")  # contained in v0.48.0, hand-finished release never recorded it
    y = beads.bd_create("sys", "Workflow follow-up of y (v0.48.0) — completed", "d", [], 2, None)
    z = _filed(env, "z")  # contained only in v0.49.0
    s = {"specs": {}}
    s["pipeline"] = {
        "sys": {
            "v": 1,
            "unreleased": [
                {"ticket": x, "name": "x", "run": RUN, "commit": env.tip},
                {"ticket": y, "name": "y", "run": RUN, "commit": old},
                {"ticket": z, "name": "z", "run": RUN, "commit": old},
            ],
        }
    }
    _release_state(s)
    pipeline.tick(s, NOW, **NEVER)
    assert _title(x) == "Workflow follow-up of x (unreleased)"
    assert _title(y) == "Workflow follow-up of y (v0.48.0) — completed"
    assert _title(z) == "Workflow follow-up of z (v0.49.0)"
    assert s["pipeline"]["sys"]["unreleased"] == []
