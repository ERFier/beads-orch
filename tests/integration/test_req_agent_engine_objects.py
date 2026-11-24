"""REQ-426: orch removes (or reports) the engine objects an agent run leaves behind."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

import pytest

from beads_orch.adapters import containers
from beads_orch.platform.config import Config
from tests.fakes.engine_bin import engine_bin
from tests.unit.test_agent_wrapper import SRC

pytestmark = pytest.mark.component("runner")


class Run:
    def __init__(self, ws, tmp_path, monkeypatch, table='[containers]\nengine = "podman"\n'):
        self.ws = ws
        self.state = tmp_path / "engine-state.json"
        self.log = tmp_path / "engine-calls.jsonl"
        path = ws.sys / "orch.toml"
        if table:
            path.write_text(table + "\n" + path.read_text("utf-8"), "utf-8")
        self.cfg = Config()
        self.cfg.load(path)
        monkeypatch.setenv("PATH", f"{engine_bin(tmp_path)}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("ORCH_FAKE_ENGINE_STATE", str(self.state))
        monkeypatch.setenv("ORCH_FAKE_ENGINE_LOG", str(self.log))
        for name in ("CONTAINER_HOST", "DOCKER_HOST", "ORCH_FAKE_ENGINE_DOWN"):
            monkeypatch.delenv(name, raising=False)

    def objects(self, kind):
        if not self.state.exists():
            return []
        return json.loads(self.state.read_text()).get(kind, [])

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def ticket(self, marker):
        return self.ws.bd(
            "csaf-toolkit",
            "create",
            "T",
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "--metadata",
            json.dumps({"test": "true"}),
            "-d",
            f"{marker}",
            "-p",
            "1",
        )["id"]

    def orch(self):
        r = subprocess.run(
            [sys.executable, "-m", "beads_orch", "run", "--once"],
            cwd=self.ws.sys,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=os.environ | {"PYTHONPATH": SRC},
        )
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout + r.stderr

    def history(self, tid):
        f = self.ws.sys / ".orchestra" / "state.json"
        st = json.loads(f.read_text())["tickets"][f"csaf-toolkit:{tid}"]
        return "\n".join(st["history"])


@pytest.fixture
def run(workspace, tmp_path, monkeypatch):
    return Run(workspace(), tmp_path, monkeypatch)


def test_req426_agent_starts_a_container(run):
    tid = run.ticket("FAKE_ENGINE_RUN")
    out = run.orch()
    assert run.objects("containers") == []
    assert f"{tid}: engine object container " in out
    assert " removed" in out
    assert out.index("engine object container") < out.index(f"{tid}: done, review")
    assert "Removed 1 engine object(s) the agent run left: container " in run.history(tid)


def test_req426_report_mode(workspace, tmp_path, monkeypatch):
    r = Run(
        workspace(),
        tmp_path,
        monkeypatch,
        '[containers]\nengine = "podman"\nagent_objects = "report"\n',
    )
    tid = r.ticket("FAKE_ENGINE_VOLUME")
    out = r.orch()
    assert {v["Name"] for v in r.objects("volumes")} == {"agentvol"}
    assert re.search(rf"{tid}: engine object volume [0-9a-f]{{12}} agentvol left", out)
    assert "Found 1 engine object(s) the agent run left: volume " in r.history(tid)


def test_req426_lease_open_during_the_run(run, capsys):
    before = containers.snapshot(run.cfg)
    assert before is not None
    project = "orch-lease-1"
    run.state.write_text(json.dumps(_lease_state(project)))
    with containers._open_lock:
        containers._open.add(project)
    try:
        assert containers.sweep(run.cfg, before, "t-1") is None
    finally:
        with containers._open_lock:
            containers._open.discard(project)
    assert len(run.objects("containers")) == 1 and len(run.objects("volumes")) == 1
    assert "engine object" not in capsys.readouterr().out


def _lease_state(project):
    labels = {containers.COMPOSE_PROJECT_KEY: project}
    return {
        "pods": [],
        "networks": [],
        "containers": [{"Id": "c" * 64, "Name": "lease_db_1", "Labels": labels}],
        "volumes": [{"Id": "lease_data", "Name": "lease_data", "Labels": labels}],
    }


def test_req426_unlabelled_pod_of_an_open_lease_is_kept(run):
    before = containers.snapshot(run.cfg)
    assert before is not None
    project = "orch-lease-3"
    state = _lease_state(project)
    state["pods"] = [{"Id": "p" * 64, "Name": f"pod_{project}", "Labels": {}}]
    run.state.write_text(json.dumps(state))
    with containers._open_lock:
        containers._open.add(project)
    try:
        assert containers.sweep(run.cfg, before, "t-1") is None
    finally:
        with containers._open_lock:
            containers._open.discard(project)
    assert [p["Name"] for p in run.objects("pods")] == [f"pod_{project}"]


def test_req426_lease_opened_while_listing(run, monkeypatch):
    before = containers.snapshot(run.cfg)
    assert before is not None
    project = "orch-lease-2"
    real = containers._all_rows

    def listing(cfg):
        # a lease registers, then creates its objects, while the sweep lists
        with containers._open_lock:
            containers._open.add(project)
        run.state.write_text(json.dumps(_lease_state(project)))
        return real(cfg)

    monkeypatch.setattr(containers, "_all_rows", listing)
    try:
        assert containers.sweep(run.cfg, before, "t-1") is None
    finally:
        with containers._open_lock:
            containers._open.discard(project)
    assert len(run.objects("containers")) == 1 and len(run.objects("volumes")) == 1


def test_req426_forged_label_string_does_not_hide_an_object(run, monkeypatch):
    before = containers.snapshot(run.cfg)
    assert before is not None
    project = "orch-lease-3"
    forged = {"x": f"a,{containers.COMPOSE_PROJECT_KEY}={project}"}
    state = _lease_state(project)
    state["containers"].append({"Id": "f" * 64, "Name": "forged", "Labels": forged})
    run.state.write_text(json.dumps(state))
    real = containers.engine_call

    def docker_format(cfg, args):
        out = real(cfg, args)
        if "--format" not in args:
            return out
        rows = json.loads(out)
        for row in rows:  # Docker lists labels as one `k=v,k=v` string
            row["Labels"] = ",".join(f"{k}={v}" for k, v in row["Labels"].items())
        return json.dumps(rows)

    monkeypatch.setattr(containers, "engine_call", docker_format)
    with containers._open_lock:
        containers._open.add(project)
    try:
        text = containers.sweep(run.cfg, before, "t-1")
    finally:
        with containers._open_lock:
            containers._open.discard(project)
    assert text is not None and text.startswith("Removed 1 engine object(s)")
    assert [c["Name"] for c in run.objects("containers")] == ["lease_db_1"]


def test_req426_no_containers_table(workspace, tmp_path, monkeypatch):
    r = Run(workspace(), tmp_path, monkeypatch, table="")
    tid = r.ticket("no engine marker")
    r.orch()
    assert r.ws.issues("csaf-toolkit")[tid]["status"] != "open"
    assert r.calls() == []


def test_req426_failing_listing_is_logged_once(run, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_DOWN", "1")
    tid = run.ticket("FAKE_ENGINE_RUN")
    out = run.orch()
    # once per agent run: no second line from the sweep, none per engine call
    runs = out.count("(csaf-toolkit): starting ")
    assert out.count("engine snapshot before the agent run failed") == runs >= 1
    assert "engine sweep" not in out
    assert run.ws.issues("csaf-toolkit")[tid]["status"] != "open"


def test_req426_sweep_after_a_timeout(run):
    path = run.ws.sys / "orch.toml"
    path.write_text(path.read_text("utf-8").replace("timeout_s = 60", "timeout_s = 2"), "utf-8")
    tid = run.ticket("FAKE_ENGINE_RUN\nFAKE_SLEEP: 30")
    out = run.orch()
    assert "timeout" in out
    assert run.objects("containers") == []
    assert f"{tid}: engine object container " in out


def test_req426_sweep_before_an_interrupt_propagates(run, monkeypatch):
    from beads_orch.app import agents

    monkeypatch.setattr("beads_orch.app.agents.C", run.cfg)
    monkeypatch.setattr("beads_orch.adapters.agents.C", run.cfg)
    swept = []
    monkeypatch.setattr(containers, "snapshot", lambda cfg: {"container": set()})
    monkeypatch.setattr(containers, "sweep", lambda cfg, before, tid: swept.append(tid))

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(agents, "sh", interrupted)
    monkeypatch.setattr(agents, "bd_env", lambda db: {})
    with pytest.raises(KeyboardInterrupt):
        agents._run_once(
            "csaf-toolkit", "t-9", "fake", run.ws.sys, ["true"], {}, None, False, "", "starting"
        )
    assert swept == ["t-9"]


def _hook_ticket(run, tmp_path, body, test="true"):
    """A ticket whose fake agent runs `body` (Python, with `subprocess` imported) first."""
    hook = tmp_path / "agent_hook.py"
    hook.write_text("import subprocess\n" + body, encoding="utf-8")
    return run.ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": test}),
        "-d",
        f"FAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]


def test_req426_container_of_a_closed_lease_project_is_removed(run, tmp_path):
    label = f"{containers.COMPOSE_PROJECT_KEY}=orch-ab12-app-x"
    tid = _hook_ticket(
        run,
        tmp_path,
        f"subprocess.run(['podman', 'run', '-d', '--label', {label!r}, 'alpine', 'sleep', '9'])\n",
    )
    out = run.orch()
    # a forged lease project label hides nothing: no lease of that project is open
    assert run.objects("containers") == []
    assert f"{tid}: engine object container " in out


def test_req426_container_of_an_open_lease_project_goes_with_the_lease_teardown(run, tmp_path):
    before = containers.snapshot(run.cfg)
    assert before is not None
    project = "orch-ab12-app-x"
    run.state.write_text(json.dumps(_lease_state(project)))  # the agent labels its container so
    compose = tmp_path / "compose.yaml"
    compose.write_text("{}", encoding="utf-8")
    with containers._open_lock:
        containers._open.add(project)
    try:
        assert containers.sweep(run.cfg, before, "t-1") is None
        assert len(run.objects("containers")) == 1  # left to the lease
        assert containers._teardown(run.cfg, project, compose, False) is None
    finally:
        with containers._open_lock:
            containers._open.discard(project)
    assert run.objects("containers") == [] and run.objects("volumes") == []


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("evil\n[orch 00:00:00] forged: more", "evil [orch 00:00:00] forged: more"),
        ("n" * 500, "n" * 80),
    ],
)
def test_req426_object_name_is_one_line_cut_to_80(run, tmp_path, name, kept):
    tid = _hook_ticket(
        run,
        tmp_path,
        f"subprocess.run(['podman', 'run', '-d', '--name', {name!r}, 'alpine', 'sleep', '9'])\n",
    )
    out = run.orch()
    lines = [x for x in out.splitlines() if f"{tid}: engine object container" in x]
    assert len(lines) == 1 and lines[0].endswith(f" {kept} removed")
    assert "n" * 81 not in out
    # the newline did not start a second, forged log line
    assert not [x for x in out.splitlines() if x.startswith(("[orch 00:00:00]", "forged"))]
    history = [h for h in run.history(tid).splitlines() if h.startswith("Removed 1 engine")]
    assert len(history) == 1 and history[0].endswith(kept) and "n" * 81 not in history[0]


def test_req426_history_line_cuts_after_twenty_objects(run):
    from beads_orch.app import agents

    before = containers.snapshot(run.cfg)
    assert before is not None
    state = {"pods": [], "networks": [], "volumes": []}
    state["containers"] = [
        {"Id": f"{i:02d}" * 32, "Name": f"obj-{i:02d}", "Labels": {}} for i in range(25)
    ]
    run.state.write_text(json.dumps(state))
    text = containers.sweep(run.cfg, before, "t-1")
    assert text is not None
    assert text.startswith("Removed 25 engine object(s) the agent run left: container ")
    assert text.endswith("; and 5 more")
    assert text.count("container ") == 20
    leftover = agents._leftover_text([(i, "cmd") for i in range(25)])
    assert leftover.endswith("; and 5 more")  # the same cut as the process leftovers
    assert run.objects("containers") == []


def test_req426_sweep_runs_before_the_gate(run, tmp_path):
    seen = tmp_path / "gate-containers.txt"
    count = f"import json;print(len(json.load(open('{run.state}'))['containers']))"
    tid = _hook_ticket(
        run,
        tmp_path,
        "subprocess.run(['podman', 'run', '-d', 'alpine', 'sleep', '9'])\n",
        test=f'python3 -c "{count}" > {seen}',
    )
    run.orch()
    assert any(c["argv"][:1] == ["run"] for c in run.calls())  # the agent did start one
    assert seen.read_text(encoding="utf-8").strip() == "0"
    assert run.ws.issues("csaf-toolkit")[tid]["status"] != "open"
