"""containers.lease against the fake engine and a temporary git repo (REQ-422 to REQ-424)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters import containers
from beads_orch.platform.config import C
from tests.fakes.engine_bin import engine_bin, engine_env

pytestmark = pytest.mark.component("gate")

COMPOSE = "compose.json"
SOCK = "/run/podman/podman.sock"


def service(**extra):
    return json.dumps(
        {"services": {"db": {"image": "x", **extra}}, "volumes": {"data": {}}}, indent=1
    )


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


class Env:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.state = tmp_path / "state.json"
        self.log = tmp_path / "calls.jsonl"
        repo = tmp_path / "ws" / "sys"
        repo.mkdir(parents=True)
        self.repo = repo
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.email", "t@example.com")
        git(repo, "config", "user.name", "t")
        self.commit(service(volumes=["data:/var/lib/data"]), "base")
        self.base = git(repo, "rev-parse", "HEAD")
        git(repo, "checkout", "-q", "-b", "agent")
        self.commit(service(volumes=[f"{SOCK}:{SOCK}"]), "agent")
        self.agent = git(repo, "rev-parse", "HEAD")
        git(repo, "checkout", "-q", "main")
        self.write_config("")

    def commit(self, text, msg):
        (self.repo / COMPOSE).write_text(text)
        git(self.repo, "add", COMPOSE)
        git(self.repo, "commit", "-q", "-m", msg)

    def write_config(self, extra):
        (self.tmp / "ws" / "orch.toml").write_text(
            f'[containers]\nengine = "podman"\n{extra}\n'
            '[workspace]\nsystem_repo = "sys"\nroot = "."\n'
            '[repos.sys]\npath = "sys"\nbase_branch = "main"\n[roles]\n'
        )
        C.load(self.tmp / "ws" / "orch.toml")

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def compose(self):
        return [c for c in self.calls() if c["prog"] == "podman-compose"]

    def objects(self):
        state = json.loads(self.state.read_text()) if self.state.exists() else {}
        return {k: [o["Name"] for o in v] for k, v in state.items() if v}


@pytest.fixture
def env(tmp_path, monkeypatch):
    bindir = engine_bin(tmp_path)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    e = Env(tmp_path)
    e.bindir = bindir
    engine_env(bindir, {"ORCH_FAKE_ENGINE_STATE": str(e.state), "ORCH_FAKE_ENGINE_LOG": str(e.log)})
    monkeypatch.setenv("ORCH_FAKE_ENGINE_STATE", str(e.state))
    monkeypatch.setenv("ORCH_FAKE_ENGINE_LOG", str(e.log))
    for name in ("CONTAINER_HOST", "DOCKER_HOST", "ORCH_FAKE_ENGINE_ROOTFUL"):
        monkeypatch.delenv(name, raising=False)
    containers._cache.clear()
    containers._open.clear()
    yield e
    containers._cache.clear()
    containers._open.clear()


def test_req423_compose_file_changed_on_agent_branch(env):
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        assert len(lease.containers) == 1
        state = json.loads(env.state.read_text())
        assert [m["Type"] for m in state["containers"][0]["Mounts"]] == ["volume"]
        assert state["containers"][0]["State"] == "running"


def test_req423_bind_mount_on_base_revision(env):
    env.commit(service(volumes=[f"{SOCK}:{SOCK}"]), "bad base")
    bad = git(env.repo, "rev-parse", "HEAD")
    with pytest.raises(containers.EngineError, match=r"_db_1: bind mount"):
        with containers.lease("sys", COMPOSE, bad, "t"):
            pytest.fail("lease must be refused")
    assert not [c for c in env.compose() if "start" in c["argv"]]
    assert env.objects() == {}


def test_req423_revision_off_base_branch(env):
    with pytest.raises(containers.EngineError, match="base branch"):
        with containers.lease("sys", COMPOSE, env.agent, "t"):
            pytest.fail("lease must be refused")
    assert env.compose() == []


def test_req423_named_volume(env):
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        assert lease.project.startswith("orch-")
        assert lease.containers == (f"{lease.project}_db_1",)
        assert "volumes" in env.objects()


def test_req423_b_named_volume_with_host_path(env):
    opts = {"type": "none", "o": "bind", "device": "/run/user/1000/podman"}
    text = json.dumps(
        {
            "services": {"db": {"image": "x", "volumes": ["data:/d"]}},
            "volumes": {"data": {"driver_opts": opts}},
        }
    )
    env.commit(text, "bad volume")
    bad = git(env.repo, "rev-parse", "HEAD")
    with pytest.raises(containers.EngineError, match=r"_db_1: volume options") as e:
        with containers.lease("sys", COMPOSE, bad, "t"):
            pytest.fail("lease must be refused")
    assert "/run/user" not in str(e.value)
    assert not [c for c in env.compose() if "start" in c["argv"]]
    assert env.objects() == {}


def test_req424_caller_raises(env):
    with pytest.raises(RuntimeError):
        with containers.lease("sys", COMPOSE, env.base, "t"):
            raise RuntimeError("caller")
    assert any("down" in c["argv"] and "-v" in c["argv"] for c in env.compose())
    assert env.objects() == {}
    assert not containers._open


def test_req424_keyboard_interrupt(env):
    with pytest.raises(KeyboardInterrupt):
        with containers.lease("sys", COMPOSE, env.base, "t"):
            raise KeyboardInterrupt
    assert any("down" in c["argv"] for c in env.compose())
    assert env.objects() == {}


def test_req424_keep_volumes(env):
    with containers.lease("sys", COMPOSE, env.base, "k", keep_volumes=True):
        pass
    down = [c["argv"] for c in env.compose() if "down" in c["argv"]][-1]
    assert "-v" not in down
    assert list(env.objects()) == ["volumes"]


def test_req424_same_name_twice(env):
    with containers.lease("sys", COMPOSE, env.base, "t") as first:
        with pytest.raises(containers.EngineError, match="already open"):
            with containers.lease("sys", COMPOSE, env.base, "t"):
                pytest.fail("second lease must fail")
        assert first.containers[0] in env.objects()["containers"]
    assert env.objects() == {}


def test_req422_rootless_podman_lease_starts(env):
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        assert lease.containers


def test_req422_rootful_without_opt_in_lease_fails(env, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_ROOTFUL", "1")
    with pytest.raises(containers.EngineError, match="allow_rootful"):
        with containers.lease("sys", COMPOSE, env.base, "t"):
            pytest.fail("lease must fail")
    assert env.compose() == []


def test_req423_create_call_never_builds(env):
    with containers.lease("sys", COMPOSE, env.base, "t"):
        pass
    up = next(c["argv"] for c in env.compose() if "up" in c["argv"])
    assert "--no-build" in up and "--no-start" in up


def test_req423_unchecked_containers_are_refused(env, monkeypatch):
    monkeypatch.setattr(containers, "_rows", lambda out: [])
    with pytest.raises(containers.EngineError, match="could not be checked"):
        with containers.lease("sys", COMPOSE, env.base, "t"):
            pytest.fail("lease must be refused")
    assert not [c for c in env.compose() if "start" in c["argv"]]
    assert env.objects() == {}


def test_req424_labelled_network_removed_when_down_fails(env, monkeypatch):
    engine_env(env.bindir, {"ORCH_FAKE_ENGINE_COMPOSE_DOWN_FAILS": "1"})
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        state = json.loads(env.state.read_text())
        state["networks"].append(
            {
                "Id": "n1" * 32,
                "Name": "net",
                "Labels": {containers.COMPOSE_PROJECT_KEY: lease.project},
            }
        )
        env.state.write_text(json.dumps(state))
    assert env.objects() == {}


def test_req424_unlabelled_pod_removed_when_down_fails(env):
    engine_env(env.bindir, {"ORCH_FAKE_ENGINE_COMPOSE_DOWN_FAILS": "1"})
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        pods = json.loads(env.state.read_text())["pods"]
        assert [(p["Name"], p["Labels"]) for p in pods] == [(f"pod_{lease.project}", {})]
    assert env.objects() == {}


def test_req423_host_file_word_refused_before_compose(env):
    env.commit('{"services": {"db": {"image": "x", "env_file": "../secrets.env"}}}', "bad")
    base = git(env.repo, "rev-parse", "HEAD")
    with pytest.raises(containers.EngineError, match="env_file") as raised:
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must be refused")
    assert "secrets" not in str(raised.value)
    assert env.compose() == []
    assert not list(Path(containers._cwd(C)).glob("lease-*"))
    assert env.objects() == {}


def test_req423_compose_environment(env, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "x")
    monkeypatch.setenv("ORCH_SOME_SECRET", "y")
    monkeypatch.setenv("CONTAINER_HOST", "unix:///inherited")
    env.write_config('endpoint = "unix:///run/user/1000/podman/podman.sock"\n')
    containers._cache.clear()
    with containers.lease("sys", COMPOSE, env.base, "t"):
        pass
    sh_adds = {"PWD", "SHLVL", "_", "OLDPWD"}
    allowed = set(containers.COMPOSE_ENV_ALLOW) | {"CONTAINER_HOST"} | sh_adds
    calls = env.compose()
    assert calls
    for call in calls:
        keys = set(call["env"])
        assert "GH_TOKEN" not in keys and "ORCH_SOME_SECRET" not in keys
        assert {"PATH", "CONTAINER_HOST"} <= keys
        assert keys <= allowed
        assert call["CONTAINER_HOST"] == "unix:///run/user/1000/podman/podman.sock"


def test_req423_compose_environment_ignores_inherited_endpoint(env, monkeypatch):
    monkeypatch.setenv("CONTAINER_HOST", "unix:///inherited")
    with containers.lease("sys", COMPOSE, env.base, "t"):
        pass
    assert env.compose()
    for call in env.compose():
        assert "CONTAINER_HOST" not in call["env"]


def lease_dirs():
    return list(Path(containers._cwd(C)).glob("lease-*"))


@pytest.mark.parametrize("path", ["../outside.json", "/outside.json", "-outside.json", "./../x"])
def test_req423_hostile_compose_path_never_reads_the_filesystem(env, path):
    outside = env.repo.parent / "outside.json"
    outside.write_text(service(privileged=True))
    with pytest.raises(containers.EngineError):
        with containers.lease("sys", path, env.base, "t"):
            pytest.fail("lease must be refused")
    assert env.compose() == []
    assert env.objects() == {}


def test_req423_uncommitted_compose_file_is_not_read(env):
    (env.repo / "evil.json").write_text(service())
    with pytest.raises(containers.EngineError, match="not in base revision"):
        with containers.lease("sys", "evil.json", env.base, "t"):
            pytest.fail("lease must be refused")
    assert env.compose() == []


def test_req423_working_tree_edit_is_ignored(env):
    (env.repo / COMPOSE).write_text(service(volumes=[f"{SOCK}:{SOCK}"]))
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        assert lease.containers


def test_req423_option_like_base_rev_is_refused_without_a_compose_call(env):
    with pytest.raises(containers.EngineError):
        with containers.lease("sys", COMPOSE, "--output=x", "t"):
            pytest.fail("lease must be refused")
    assert env.compose() == []
    assert not (env.repo / "x").exists() and not (env.tmp / "x").exists()
    assert not containers._open


@pytest.mark.parametrize("kind", ["tag", "branch", "missing", "empty"])
def test_req423_unsafe_base_rev_is_refused_without_a_compose_call(env, kind):
    rev = {"tag": "agent-tag", "branch": "agent", "missing": "no-such-ref", "empty": ""}[kind]
    if kind == "tag":
        git(env.repo, "tag", rev, env.agent)
    with pytest.raises(containers.EngineError):
        with containers.lease("sys", COMPOSE, rev, "t"):
            pytest.fail("lease must be refused")
    assert env.compose() == []
    assert env.objects() == {}
    assert not containers._open


def test_req424_same_project_after_sanitising_is_refused(env):
    with containers.lease("sys", COMPOSE, env.base, "a.b") as first:
        with pytest.raises(containers.EngineError, match="already open"):
            with containers.lease("sys", COMPOSE, env.base, "a-b"):
                pytest.fail("second lease must fail")
        assert first.containers[0] in env.objects()["containers"]
    assert env.objects() == {}


def test_req424_long_name_gives_a_short_project(env):
    with containers.lease("sys", COMPOSE, env.base, "n" * 200) as lease:
        assert len(lease.project) <= 63
        assert lease.containers
    assert env.objects() == {}


def test_req423_build_service_is_refused_before_compose(env):
    env.commit(json.dumps({"services": {"db": {"build": "."}}}), "build")
    rev = git(env.repo, "rev-parse", "HEAD")
    with pytest.raises(containers.EngineError, match="contains build"):
        with containers.lease("sys", COMPOSE, rev, "t"):
            pytest.fail("lease must fail")
    assert env.compose() == []
    assert env.objects() == {}
    assert lease_dirs() == []
    assert not containers._open


def test_req424_failing_down_removes_by_label_and_keeps_the_callers_exception(env, monkeypatch):
    engine_env(env.bindir, {"ORCH_FAKE_ENGINE_COMPOSE_DOWN_FAILS": "1"})
    logged = []
    monkeypatch.setattr(containers, "log", logged.append)
    with pytest.raises(RuntimeError, match="caller"):
        with containers.lease("sys", COMPOSE, env.base, "t"):
            assert env.objects()
            raise RuntimeError("caller")
    assert env.objects() == {}
    assert any("teardown step failed" in line for line in logged)
    assert lease_dirs() == []
    assert not containers._open


def test_req424_compose_directory_is_private_and_removed(env):
    with containers.lease("sys", COMPOSE, env.base, "t"):
        dirs = lease_dirs()
        assert len(dirs) == 1
        assert dirs[0].stat().st_mode & 0o777 == 0o700
    assert lease_dirs() == []


def test_req424_compose_directory_removed_on_refusal(env):
    with pytest.raises(containers.EngineError):
        with containers.lease("sys", COMPOSE, env.agent, "t"):
            pytest.fail("lease must be refused")
    assert lease_dirs() == []


def test_req424_concurrent_same_name_exactly_one_succeeds(env):
    import threading

    entered, failed, release = threading.Event(), threading.Event(), threading.Event()
    barrier = threading.Barrier(2)
    results = []

    def run():
        barrier.wait(timeout=30)
        try:
            with containers.lease("sys", COMPOSE, env.base, "same"):
                results.append("ok")
                entered.set()
                release.wait(timeout=60)
        except containers.EngineError as e:
            results.append(f"refused: {e}")
            failed.set()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    try:
        assert failed.wait(timeout=60)
    finally:
        release.set()
        for t in threads:
            t.join(timeout=60)
    assert sorted(r.split(":")[0] for r in results) == ["ok", "refused"]
    assert "already open" in next(r for r in results if r.startswith("refused"))
    assert env.objects() == {}
    assert not containers._open


def _volume_calls(env):
    return [c for c in env.calls() if c["argv"][:2] == ["volume", "inspect"]]


def _hostile(env, spec, volumes=None):
    services = {
        "db": {"image": "x", "volumes": ["data:/d"]},
        **{n: {"image": "x", "volumes": ["data:/d"]} for n in (volumes or [])},
    }
    env.commit(json.dumps({"services": services, "volumes": {"data": spec}}), "hostile")
    return git(env.repo, "rev-parse", "HEAD")


def _refused(env, rev, caplog=None):
    with pytest.raises(containers.EngineError) as e:
        with containers.lease("sys", COMPOSE, rev, "t"):
            pytest.fail("lease must be refused")
    assert not [c for c in env.compose() if "start" in c["argv"]]
    assert env.objects() == {}
    return str(e.value)


@pytest.mark.parametrize(
    "spec",
    [
        {"driver_opts": {"type": "none", "o": "bind", "device": "/"}},
        {"driver_opts": {"type": "nfs", "o": "addr=127.0.0.1", "device": ":/export"}},
        {"driver_opts": {"type": "cifs", "device": "//host/share"}},
        {"driver": "some-plugin"},
    ],
    ids=["bind", "nfs", "cifs", "plugin"],
)
def test_req423_b_hostile_named_volume_refused(env, spec, caplog):
    msg = _refused(env, _hostile(env, spec))
    assert msg.endswith("_db_1: volume options")
    assert msg.count(":") == 1
    for leak in ("/", "export", "host", "share", "127.0.0.1", "some-plugin", "data", "bind"):
        assert leak not in msg
    assert "data" not in caplog.text and "/export" not in caplog.text


def test_req423_b_two_services_one_volume_inspect_names_first_container(env):
    msg = _refused(
        env, _hostile(env, {"driver_opts": {"o": "bind", "device": "/"}}, volumes=["web"])
    )
    calls = _volume_calls(env)
    assert len(calls) == 1
    assert len(calls[0]["argv"]) == 3  # volume inspect <one name>
    assert msg.endswith("_db_1: volume options")


def test_req423_b_no_named_volume_no_volume_inspect(env):
    env.commit(json.dumps({"services": {"db": {"image": "x"}}}), "plain")
    rev = git(env.repo, "rev-parse", "HEAD")
    with containers.lease("sys", COMPOSE, rev, "t") as lease:
        assert len(lease.containers) == 1
    assert _volume_calls(env) == []


@pytest.mark.parametrize("switch", ["fail", "garbage"])
def test_req423_b_unusable_volume_inspect_tears_down_unstarted(env, monkeypatch, switch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_VOLUME_INSPECT", switch)
    msg = _refused(env, env.base)
    assert msg.endswith("_db_1: volume options")
    # the next lease still works: the failure was an EngineError, nothing is stuck open
    monkeypatch.delenv("ORCH_FAKE_ENGINE_VOLUME_INSPECT")
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        assert len(lease.containers) == 1


def test_req423_b_plain_local_named_volume_still_starts(env):
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        assert lease.containers == (f"{lease.project}_db_1",)
        assert len(_volume_calls(env)) == 1
        assert [c for c in env.compose() if "start" in c["argv"]]


def test_req423_refusal_leaves_nothing_and_name_reusable(env, capsys):
    env.commit(json.dumps({"services": {"db": {"env_file": "/home/marker-7f3/s"}}}), "bad")
    bad = git(env.repo, "rev-parse", "HEAD")
    with pytest.raises(containers.EngineError) as raised:
        with containers.lease("sys", COMPOSE, bad, "same"):
            pytest.fail("lease must be refused")
    assert "marker-7f3" not in str(raised.value)
    seen = capsys.readouterr()
    assert "marker-7f3" not in seen.out + seen.err
    assert env.compose() == []
    assert lease_dirs() == []
    assert not containers._open
    with containers.lease("sys", COMPOSE, env.base, "same"):
        pass
    assert env.compose()


AMBIENT = ("MY_HOOK_SECRET", "ORCH_OTHER", "SSH_AUTH_SOCK", "DOCKER_CONTEXT", "CONTAINER_SSHKEY")


def test_req423_compose_environment_excludes_ambient_secrets(env, monkeypatch):
    env.write_config('[notify]\nntfy_token = { secret = "hook", env = "MY_HOOK_SECRET" }\n')
    for name in AMBIENT:
        monkeypatch.setenv(name, "v")
    containers._cache.clear()
    with containers.lease("sys", COMPOSE, env.base, "t"):
        pass
    assert env.compose()
    for call in env.compose():
        keys = set(call["env"])
        assert not keys & set(AMBIENT)
        assert not [k for k in keys if k.startswith("ORCH_")]


def test_req423_docker_tls_endpoint_reaches_compose_and_engine_keeps_fake_switches(
    env, monkeypatch, tmp_path
):
    bindir = engine_bin(tmp_path, "docker")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    engine_env(
        bindir, {"ORCH_FAKE_ENGINE_STATE": str(env.state), "ORCH_FAKE_ENGINE_LOG": str(env.log)}
    )
    monkeypatch.setenv("ORCH_FAKE_SWITCH", "1")
    path = env.tmp / "ws" / "orch.toml"
    path.write_text(
        '[containers]\nengine = "docker"\nendpoint = "tcp://h:2376"\ntls_dir = "/tls"\n'
        '[workspace]\nsystem_repo = "sys"\nroot = "."\n'
        '[repos.sys]\npath = "sys"\nbase_branch = "main"\n[roles]\n'
    )
    C.load(path)
    containers._cache.clear()
    containers.compose_call(C, ["version"])
    containers.engine_call(C, ["info"])
    calls = env.calls()
    compose = [c for c in calls if c["prog"] == "docker" and c["argv"][:1] == ["compose"]]
    assert compose
    assert {"DOCKER_HOST", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY"} <= set(compose[-1]["env"])
    assert "ORCH_FAKE_SWITCH" not in compose[-1]["env"]
    info = [c for c in calls if c["argv"][-1:] == ["info"]]
    assert info and "ORCH_FAKE_SWITCH" in info[-1]["env"]


def _bad_base(env, text):
    env.commit(text, "bad")
    return git(env.repo, "rev-parse", "HEAD")


@pytest.mark.parametrize(
    "extra,rule",
    [
        ({"pid": "container:deadbeefdeadbeef"}, "namespace"),
        ({"security_opt": ["seccomp=unconfined"]}, "security options"),
    ],
)
def test_req423_c_lease_refused_before_start(env, extra, rule):
    base = _bad_base(env, service(**extra))
    with pytest.raises(containers.EngineError, match=rf"_db_1: {rule}$"):
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must be refused")
    assert not [c for c in env.compose() if "start" in c["argv"]]
    assert env.objects() == {}


def test_req423_c_x_podman_refused_before_compose(env):
    base = _bad_base(env, '{"x-podman": {}, "services": {"db": {"image": "x"}}}')
    with pytest.raises(containers.EngineError, match="x-podman"):
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must be refused")
    assert env.compose() == []


def test_req423_c_plain_service_on_default_network_starts(env):
    with containers.lease("sys", COMPOSE, env.base, "t") as lease:
        assert len(lease.containers) == 1


@pytest.mark.parametrize(
    "text",
    [
        "services:\n  a:\n    image: x\n    x-podman:\n      rootfs: /\n",
        "services:\n  a:\n    image: x\n    x-podman.rootfs: /\n",
    ],
)
def test_req423_d_x_podman_rootfs_refused_before_any_compose_call(env, text):
    base = _bad_base(env, text)
    with pytest.raises(containers.EngineError) as raised:
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must be refused")
    assert str(raised.value) == "lease refused: compose file contains x-podman"
    assert env.compose() == []


def test_req423_d_host_rootfs_refused_before_start(env):
    base = _bad_base(env, service(**{"x-orch-fake-rootfs": "/"}))
    msg = _refused(env, base)
    assert msg.endswith("_db_1: rootfs")
    assert "/" not in msg.split(": ")[-1]
    env.commit(service(), "plain")
    rev = git(env.repo, "rev-parse", "HEAD")
    with containers.lease("sys", COMPOSE, rev, "t") as lease:
        assert len(lease.containers) == 1


def _engine(env, *args):
    return subprocess.run(
        ["podman", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _outside_container(env):
    return _engine(env, "run", "-d", "--name", "outside", "img")


def _refused_lease(env, text, rule="namespace"):
    base = _bad_base(env, text)
    with pytest.raises(containers.EngineError) as raised:
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must be refused")
    assert str(raised.value).endswith(f"_db_1: {rule}")
    assert not [c for c in env.compose() if "start" in c["argv"]]
    left = env.objects()
    assert not [n for n in left.get("containers", []) if n.startswith("orch-")]
    assert not [n for kind in left.values() for n in kind if n.startswith("orch-")]
    return str(raised.value)


def test_req423_c_lease_refuses_container_namespace_outside_the_project(env):
    outside = _outside_container(env)
    message = _refused_lease(env, service(network_mode=f"container:{outside}"))
    assert outside not in message
    assert env.objects()["containers"] == ["outside"]


@pytest.mark.parametrize(
    "extra,rule",
    [
        ({"ipc": "ns:/proc/1/ns/ipc"}, "namespace"),
        ({"userns_mode": "host"}, "namespace"),
        ({"cgroup": "host"}, "namespace"),
        ({"uts": "host"}, "namespace"),
        ({"security_opt": ["label=disable"]}, "security options"),
        ({"security_opt": ["no-new-privileges", "seccomp=unconfined"]}, "security options"),
        ({"userns_mode": "auto:size=65536"}, "namespace"),
        ({"network_mode": "container:"}, "namespace"),
    ],
)
def test_req423_c_lease_refuses_host_namespace_and_security_options(env, extra, rule):
    message = _refused_lease(env, service(**extra), rule)
    for leak in ("/proc", "label", "65536", "unconfined"):
        assert leak not in message


def test_req423_c_lease_refuses_network_of_another_project(env):
    _engine(env, "network", "create", "--label", "com.docker.compose.project=other", "other_net")
    _refused_lease(env, service(network_mode="other_net"))
    assert "other_net" in env.objects()["networks"]


@pytest.mark.parametrize(
    "text",
    [
        '{"services": {"db": {"image": "x"}}, "networks": {"x-podman": {}}}',
        '{"services": {"db": {"image": "x", "labels": {"k": "x-podman"}}}}',
        '{"services": {"db": {"image": "x", "environment": ["A=x-podman"]}}}',
    ],
)
def test_req423_c_x_podman_in_key_or_anchor_value_refused_before_compose(env, text):
    base = _bad_base(env, text)
    with pytest.raises(containers.EngineError, match="x-podman"):
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must be refused")
    assert env.compose() == []
    assert env.objects() == {}


def test_req423_c_service_network_mode_resolved_to_a_project_container_starts(env):
    text = json.dumps(
        {
            "services": {
                "db": {"image": "x"},
                "app": {"image": "x", "network_mode": "service:db"},
            }
        }
    )
    base = _bad_base(env, text)
    with containers.lease("sys", COMPOSE, base, "t") as lease:
        assert len(lease.containers) == 2
        assert [c for c in env.compose() if "start" in c["argv"]]


def test_req423_e_tag_refused_before_compose_and_name_reusable(env):
    base = _bad_base(env, "!!binary ZW52X2ZpbGU=: ../secrets.env\n")
    with pytest.raises(containers.EngineError, match="exclamation mark$") as raised:
        with containers.lease("sys", COMPOSE, base, "same"):
            pytest.fail("lease must be refused")
    assert "secrets" not in str(raised.value)
    assert env.compose() == []
    assert lease_dirs() == []
    assert env.objects() == {}
    assert not containers._open
    with containers.lease("sys", COMPOSE, env.base, "same") as lease:
        assert len(lease.containers) == 1
    assert env.compose()


def test_req423_e_agent_branch_fix_does_not_unblock_base_revision(env):
    base = _bad_base(env, "# note !\n" + service(volumes=["data:/var/lib/data"]))
    git(env.repo, "checkout", "-q", "agent")
    env.commit(service(volumes=["data:/var/lib/data"]), "agent removes the mark")
    git(env.repo, "checkout", "-q", "main")
    with pytest.raises(containers.EngineError, match="exclamation mark$"):
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must be refused")
    assert env.compose() == []
    assert lease_dirs() == []


_X_PODMAN_FORMS = [
    "services:\n  db:\n    image: x\n      # note\n    x-podman:\n        rootfs: /\n",
    "services: {db: {image: x, x-podman: {rootfs: /}}}",
    "{x-podman: {rootfs: /}}",
    'services:\n  db:\n    image: x\n    "x-podman.rootfs": "/"\n',
    '{"services": {"db": {"image": "x", "x-podman": {"rootfs": "/"}}}}',
    "x-podman:\n  rootfs: /\nservices:\n  db:\n    image: x\n",
]


@pytest.mark.parametrize("text", _X_PODMAN_FORMS)
def test_req423_d_x_podman_rootfs_forms_refused_before_any_compose_call_and_leak_nothing(env, text):
    base = _bad_base(env, text)
    with pytest.raises(containers.EngineError) as raised:
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must be refused")
    msg = str(raised.value)
    assert msg == "lease refused: compose file contains x-podman"
    assert "/" not in msg and "rootfs" not in msg
    assert env.compose() == []
    assert env.objects() == {}


@pytest.mark.parametrize("value", ["/home/user", None])
def test_req423_d_second_service_hostile_rootfs_refuses_the_lease(env, value):
    text = json.dumps(
        {
            "services": {
                "web": {"image": "x"},
                "db": {"image": "x", "x-orch-fake-rootfs": value},
            }
        }
    )
    base = _bad_base(env, text)
    msg = _refused(env, base)
    assert msg.endswith("_db_1: rootfs")
    assert "_web_1" not in msg and "home" not in msg and "/" not in msg.split(": ")[-1]
    assert "start" not in [a for c in env.compose() for a in c["argv"]]


def test_req423_d_podman_plain_service_with_empty_rootfs_starts(env):
    env.commit(service(), "plain")
    rev = git(env.repo, "rev-parse", "HEAD")
    with containers.lease("sys", COMPOSE, rev, "t") as lease:
        state = json.loads(env.state.read_text())
        assert state["containers"][0]["Rootfs"] == ""
        assert len(lease.containers) == 1


def test_req423_d_docker_compose_without_rootfs_field_starts(env, monkeypatch, tmp_path):
    bindir = engine_bin(tmp_path, "docker")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    engine_env(
        bindir, {"ORCH_FAKE_ENGINE_STATE": str(env.state), "ORCH_FAKE_ENGINE_LOG": str(env.log)}
    )
    env.write_config("")
    path = env.tmp / "ws" / "orch.toml"
    path.write_text(path.read_text().replace('engine = "podman"', 'engine = "docker"'))
    C.load(path)
    containers._cache.clear()
    env.commit(service(), "plain")
    rev = git(env.repo, "rev-parse", "HEAD")
    with containers.lease("sys", COMPOSE, rev, "t") as lease:
        state = json.loads(env.state.read_text())
        assert "Rootfs" not in state["containers"][0]
        assert len(lease.containers) == 1


def test_req423_compose_calls_use_only_the_lease_file(env):
    with containers.lease("sys", COMPOSE, env.base, "t"):
        dirs = lease_dirs()
        assert len(dirs) == 1
        assert sorted(p.name for p in dirs[0].iterdir()) == ["compose.yaml"]
    calls = env.compose()
    assert calls
    for call in calls:
        argv = call["argv"]
        for arg in argv:
            assert not arg.startswith(("--env-file", "--project-directory"))
        assert argv.count("-f") == 1
        file = Path(argv[argv.index("-f") + 1])
        assert file.name == "compose.yaml"
        assert file.parent.name.startswith("lease-")


def test_req423_unpullable_image_tears_down_unstarted(env):
    env.commit(json.dumps({"services": {"db": {"image": "orch-fake/unpullable"}}}), "unpullable")
    base = git(env.repo, "rev-parse", "HEAD")
    with pytest.raises(containers.EngineError):
        with containers.lease("sys", COMPOSE, base, "t"):
            pytest.fail("lease must fail")
    calls = env.compose()
    up = next(c["argv"] for c in calls if "up" in c["argv"])
    assert "--no-build" in up
    assert not [c for c in calls if "start" in c["argv"]]
    assert [c for c in calls if "down" in c["argv"]]
    assert env.objects() == {}
    assert lease_dirs() == []
    with containers.lease("sys", COMPOSE, env.base, "t"):
        pass
