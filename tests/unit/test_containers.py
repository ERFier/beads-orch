"""Engine classification and the container-engine feature (REQ-421, REQ-422)."""

from __future__ import annotations

import json

import pytest

from beads_orch.adapters import containers
from beads_orch.platform import hooks
from beads_orch.platform.config import Config
from tests.unit.test_config import write

PODMAN_ROOTLESS = {"host": {"security": {"rootless": True}}}
PODMAN_ROOTFUL = {"host": {"security": {"rootless": False}}}
DOCKER_ROOTLESS = {"SecurityOptions": ["name=seccomp,profile=default", "name=rootless"]}
DOCKER_ROOTFUL = {"SecurityOptions": ["name=seccomp,profile=default"]}


@pytest.fixture(autouse=True)
def fresh_cache():
    containers._cache.clear()
    yield
    containers._cache.clear()


def classify(tmp_path, monkeypatch, table, info):
    cfg = Config().load(write(tmp_path, general=f"[containers]\n{table}"))
    calls = []

    def fake_call(cfg_, args, timeout=120):
        calls.append(args)
        return json.dumps(info)

    monkeypatch.setattr(containers, "engine_call", fake_call)
    try:
        return containers.variant(cfg), calls
    finally:
        pass


@pytest.mark.parametrize(
    ("table", "info", "expected"),
    [
        ('engine = "podman"', PODMAN_ROOTLESS, "rootless-local"),
        ('engine = "docker"', DOCKER_ROOTLESS, "rootless-local"),
        ('engine = "docker"\nallow_rootful = true', DOCKER_ROOTFUL, "rootful-local"),
        ('engine = "podman"\nendpoint = "ssh://u@h"', PODMAN_ROOTFUL, "remote"),
        (
            'engine = "docker"\nendpoint = "tcp://h:2376"\ntls_dir = "/certs"',
            DOCKER_ROOTFUL,
            "remote",
        ),
    ],
)
def test_req422_supported_variants(tmp_path, monkeypatch, table, info, expected):
    result, calls = classify(tmp_path, monkeypatch, table, info)
    assert result == expected
    assert calls == [["info", "--format", "json"]]


@pytest.mark.parametrize(
    ("table", "info", "named"),
    [
        ('engine = "docker"', DOCKER_ROOTFUL, "allow_rootful"),
        ('engine = "podman"', PODMAN_ROOTFUL, "allow_rootful"),
        ('engine = "docker"\nendpoint = "tcp://h:2375"', DOCKER_ROOTLESS, "tls_dir"),
        ('engine = "podman"\nendpoint = "tcp://h:2375"', PODMAN_ROOTLESS, "tcp://"),
        ('engine = "docker"\nendpoint = "ftp://h"', DOCKER_ROOTLESS, "ftp://"),
    ],
)
def test_req422_refused_variants(tmp_path, monkeypatch, table, info, named):
    with pytest.raises(containers.EngineError, match=named):
        classify(tmp_path, monkeypatch, table, info)


def test_req422_refusal_by_scheme_runs_no_engine_program(tmp_path, monkeypatch):
    cfg = Config().load(
        write(tmp_path, general='[containers]\nengine = "podman"\nendpoint = "ftp://h"')
    )

    def boom(*a, **k):
        raise AssertionError("engine started")

    monkeypatch.setattr(containers, "sh", boom)
    with pytest.raises(containers.EngineError):
        containers.variant(cfg)


def test_req421_container_engine_feature_registered(tmp_path):
    feature = next(f for f in hooks.features() if f.name == "container-engine")
    assert feature.since == "0.46"
    assert feature.keys == ("containers",)
    without = Config().load(write(tmp_path))
    assert feature.applies is not None and feature.configured is not None
    assert not feature.applies(without)
    assert not feature.configured(without)
    with_table = Config().load(write(tmp_path, general='[containers]\nengine = "podman"'))
    assert feature.applies(with_table) and feature.configured(with_table)


def test_req422_unsupported_scheme_text_hides_the_endpoint(tmp_path, monkeypatch):
    with pytest.raises(containers.EngineError) as e:
        classify(tmp_path, monkeypatch, 'engine = "podman"\nendpoint = "ftp://u:pw@h"', {})
    assert "pw" not in str(e.value)
    assert "ftp://" in str(e.value)


def test_req422_compose_call_refuses_plain_tcp(tmp_path):
    cfg = Config().load(
        write(tmp_path, general='[containers]\nengine = "docker"\nendpoint = "tcp://h:2375"')
    )
    with pytest.raises(containers.EngineError, match="tls_dir"):
        containers.compose_call(cfg, ["ps"])


def _row(project="p", **host):
    base = {"Privileged": False, "Devices": [], "CapAdd": [], "NetworkMode": ""}
    return {
        "Name": "c1",
        "Labels": {containers.COMPOSE_PROJECT_KEY: project},
        "Mounts": [],
        "HostConfig": {**base, **host},
    }


def test_req424_project_name_rules(tmp_path):
    cfg = Config().load(write(tmp_path))
    name = containers.project_name(cfg, "Repo.X", "Ünit/Test")
    assert name == f"orch-{containers.workspace_id(cfg)}-repo-x--nit-test"
    long = containers.project_name(cfg, "r", "a" * 100)
    assert len(long) == 63 and long.startswith("orch-")
    assert set(long) <= set("abcdefghijklmnopqrstuvwxyz0123456789_-")


def test_req424_two_workspaces_differ(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = Config().load(write(tmp_path / "a"))
    second = Config().load(write(tmp_path / "b"))
    assert containers.project_name(first, "r", "n") != containers.project_name(second, "r", "n")


@pytest.mark.parametrize(
    ("row", "rule"),
    [
        ({"Mounts": [{"Type": "bind"}]}, "bind mount"),
        ({"HostConfig": {"Privileged": True}}, "privileged"),
        ({"HostConfig": {"Devices": ["/dev/x"]}}, "devices"),
        ({"HostConfig": {"CapAdd": ["NET_ADMIN"]}}, "cap_add"),
        ({"HostConfig": {"NetworkMode": "host"}}, "host network"),
        ({"HostConfig": {"PidMode": "host"}}, "host pid"),
        ({"HostConfig": {"IpcMode": "host"}}, "host ipc"),
        ({"Labels": {}}, "missing project label"),
    ],
)
def test_req423_check_containers_rules(row, rule):
    with pytest.raises(containers.EngineError) as e:
        containers.check_containers([{**_row(), **row}], "p")
    assert str(e.value) == f"c1: {rule}"


def test_req423_hostconfig_binds_refused():
    for binds in (["/h:/c"], "x"):
        with pytest.raises(containers.EngineError, match="c1: bind mount"):
            containers.check_containers(
                [{**_row(), "Mounts": None, "HostConfig": {"Binds": binds}}], "p"
            )


def test_req423_hostconfig_binds_named_volume_passes_paths_refused():
    podman = {
        "Mounts": [{"Type": "volume"}],
        "HostConfig": {"Binds": ["p_data:/data:rw,rprivate,nosuid,nodev,rbind"], "Mounts": None},
    }
    containers.check_containers([{**_row(), **podman}], "p")
    for binds in (["/h:/c"], ["./d:/c"], [1]):
        with pytest.raises(containers.EngineError, match="c1: bind mount"):
            containers.check_containers([{**_row(), "HostConfig": {"Binds": binds}}], "p")


def test_req423_hostconfig_mounts_bind_refused():
    for hm in ([{"Type": "bind"}], {"Type": "bind"}):
        with pytest.raises(containers.EngineError, match="c1: bind mount"):
            containers.check_containers([{**_row(), "HostConfig": {"Mounts": hm}}], "p")


def test_req423_mounts_not_a_list_refused():
    with pytest.raises(containers.EngineError, match="c1: bind mount"):
        containers.check_containers([{**_row(), "Mounts": {"Type": "volume"}}], "p")


def test_req423_hostconfig_null_and_empty_pass():
    containers.check_containers(
        [{**_row(), "HostConfig": {"Binds": None, "Mounts": []}}, {**_row(), "Mounts": None}], "p"
    )


def test_req423_check_containers_clean():
    containers.check_containers([_row(), {**_row(), "Mounts": [{"Type": "volume"}]}], "p")


@pytest.mark.parametrize("endpoint", ["TCP://h:2376", "Tcp://h:2376", " tcp://h:2376", "tcp ://h"])
def test_req422_tcp_spelling_variants_never_pass(tmp_path, monkeypatch, endpoint):
    table = f'engine = "docker"\nendpoint = "{endpoint}"'
    with pytest.raises(containers.EngineError):
        classify(tmp_path, monkeypatch, table, DOCKER_ROOTLESS)
    cfg = Config().load(write(tmp_path, general=f"[containers]\n{table}"))
    monkeypatch.setattr(containers, "sh", lambda *a, **k: pytest.fail("engine started"))
    with pytest.raises(containers.EngineError):
        containers.variant(cfg)


def test_req422_unix_endpoint_rootful_needs_opt_in(tmp_path, monkeypatch):
    table = 'engine = "docker"\nendpoint = "unix:///var/run/docker.sock"'
    with pytest.raises(containers.EngineError, match="allow_rootful"):
        classify(tmp_path, monkeypatch, table, DOCKER_ROOTFUL)
    result, _ = classify(tmp_path, monkeypatch, table + "\nallow_rootful = true", DOCKER_ROOTFUL)
    assert result == "rootful-local"


@pytest.mark.parametrize("out", ["not json", "[]", '["a"]', "null", "3", ""])
def test_req422_info_that_is_not_an_object_is_an_engine_error(tmp_path, monkeypatch, out):
    cfg = Config().load(write(tmp_path, general='[containers]\nengine = "podman"'))
    monkeypatch.setattr(containers, "engine_call", lambda *a, **k: out)
    with pytest.raises(containers.EngineError, match="JSON object"):
        containers.variant(cfg)
    assert not containers._cache


def test_req422_info_that_is_malformed_is_not_cached(tmp_path, monkeypatch):
    cfg = Config().load(write(tmp_path, general='[containers]\nengine = "podman"'))
    monkeypatch.setattr(containers, "engine_call", lambda *a, **k: "[1]")
    with pytest.raises(containers.EngineError):
        containers.variant(cfg)
    monkeypatch.setattr(containers, "engine_call", lambda *a, **k: json.dumps(PODMAN_ROOTLESS))
    assert containers.variant(cfg) == "rootless-local"


def test_req421_engine_error_text_is_one_cut_line(tmp_path, monkeypatch):
    import subprocess

    cfg = Config().load(write(tmp_path, general='[containers]\nengine = "podman"'))
    hostile = "boom\n\x1b[31m" + "x" * 1000 + "\nsecond line"
    monkeypatch.setattr(
        containers,
        "sh",
        lambda *a, **k: subprocess.CompletedProcess(a[0], 125, "", hostile),
    )
    with pytest.raises(containers.EngineError) as e:
        containers.engine_call(cfg, ["info"])
    text = str(e.value)
    assert "\n" not in text and "\x1b" not in text
    assert text.endswith("...")
    assert len(text) < 400


def test_req422_variant_cache_is_cleared_by_a_changed_table(tmp_path, monkeypatch):
    first = Config().load(write(tmp_path, general='[containers]\nengine = "podman"'))
    calls = []

    def fake_call(cfg_, args, timeout=120):
        calls.append(args)
        return json.dumps(PODMAN_ROOTLESS)

    monkeypatch.setattr(containers, "engine_call", fake_call)
    assert containers.variant(first) == "rootless-local"
    assert containers.variant(first) == "rootless-local"
    assert len(calls) == 1
    other = tmp_path / "other"
    other.mkdir()
    second = Config().load(
        write(other, general='[containers]\nengine = "podman"\nendpoint = "ssh://u@h"')
    )
    assert containers.variant(second) == "remote"
    assert len(calls) == 2
    assert len(containers._cache) == 1
    # the first table was dropped: classifying it again asks the engine again
    assert containers.variant(first) == "rootless-local"
    assert len(calls) == 3


def _vol_row(name="v1"):
    return {**_row(), "Mounts": [{"Type": "volume", "Name": name}]}


@pytest.mark.parametrize(
    "volume",
    [
        {"Name": "v1", "Driver": "local", "Options": {"device": "/run/user/1000/podman"}},
        {"Name": "v1", "Driver": "local", "Options": "x"},
        {"Name": "v1", "Driver": "nfs", "Options": {}},
        {"Name": "other", "Driver": "local", "Options": {}},
    ],
    ids=["driver_opts", "bad_options", "foreign_driver", "missing_row"],
)
def test_req423_volume_refused(volume):
    with pytest.raises(containers.EngineError) as e:
        containers.check_volumes([_vol_row()], [volume])
    assert str(e.value) == "c1: volume options"


@pytest.mark.parametrize("options", [{}, None])
def test_req423_volume_plain_local_passes(options):
    containers.check_volumes([_vol_row()], [{"Name": "v1", "Driver": "local", "Options": options}])


def test_req423_volume_names_dedup_and_option_like():
    rows = [_vol_row("a"), _vol_row("a"), {**_row(), "Mounts": [{"Type": "bind"}]}]
    assert containers.volume_names(rows) == ["a"]
    with pytest.raises(containers.EngineError, match="c1: volume options"):
        containers.volume_names([_vol_row("--x")])


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("env_file: ../s.env", "env_file"),
        ("label_file: /etc/x", "label_file"),
        ("build: /home/u", "build"),
        ("extends: {file: ../c.yml}", "extends"),
        ("include: [../c.yml]", "include"),
        ('"env_file": x', "env_file"),
        ("&k env_file", "env_file"),
        ('{"build": "."}', "build"),
        ('"env\\x5ffile": x', "backslash"),
    ],
)
def test_req423_host_file_words(text, rule):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == f"lease refused: compose file contains {rule}"


@pytest.mark.parametrize(
    "text",
    [
        "image: org/build:1",
        "image: build-tools",
        "image: x/include.d",
        "command: rebuild",
        "prebuild_x: 1",
    ],
)
def test_req423_word_inside_image_name(text):
    containers.check_compose_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "!!binary ZW52X2ZpbGU=: /home/marker-7f3/.config/gh/hosts.yml",
        "? !!binary YnVpbGQ=\n: /home/u",
        "!<tag:yaml.org,2002:binary> ZW52X2ZpbGU=: x",
        "!!%62inary ZW52X2ZpbGU=: x",
        "%TAG ! tag:yaml.org,2002:\n---\n!binary ZW52X2ZpbGU=: x",
        'test: ["CMD-SHELL", "[ ! -f x ]"]',
        "# hello!",
    ],
)
def test_req423_e_exclamation_mark_refuses_yaml_tags_and_any_bang(text):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == "lease refused: compose file contains exclamation mark"
    assert "marker-7f3" not in str(raised.value)


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("\\ ! build", "backslash"),
        ("! build", "exclamation mark"),
    ],
)
def test_req423_e_refusal_order(text, rule):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == f"lease refused: compose file contains {rule}"


@pytest.mark.parametrize(
    "volume",
    [
        {"Name": "v1", "Driver": "nfs-plugin", "Options": {}},
        {"Name": "v1", "Options": {}},
        {"Name": "v1", "Driver": 1, "Options": {}},
        {"Name": "v1", "Driver": "local", "Options": {"o": "bind", "device": "/"}},
        {"Name": "v1", "Driver": "local", "Options": {"type": "nfs", "o": "addr=1.2.3.4"}},
        {"Name": "v1", "Driver": "local", "Options": ["x"]},
        {"Name": "v1", "Driver": "local", "Options": "x"},
        {"Name": "v1", "Driver": "local"},
    ],
    ids=["plugin", "no_driver", "int_driver", "bind", "nfs", "list", "str", "no_options"],
)
def test_req423_b_volume_options_refused(volume):
    with pytest.raises(containers.EngineError) as e:
        containers.check_volumes([_vol_row()], [volume])
    msg = str(e.value)
    assert msg == "c1: volume options"
    assert not any(x in msg for x in ("/", "bind", "v1", "nfs"))


@pytest.mark.parametrize("options", [{}, None])
def test_req423_b_volume_empty_options_pass(options):
    containers.check_volumes([_vol_row()], [{"Name": "v1", "Driver": "local", "Options": options}])


@pytest.mark.parametrize("out", ["not json", '{"Name": "v1"}', "[]x"])
def test_req423_b_volume_inspect_unusable_refused(monkeypatch, out):
    monkeypatch.setattr(containers, "engine_call", lambda cfg, args: out)
    with pytest.raises(containers.EngineError) as e:
        containers._volume_rows(None, [_vol_row()], ["v1"])
    assert str(e.value) == "c1: volume options"


def test_req423_b_volume_inspect_failure_refused(monkeypatch):
    def fail(cfg, args):
        raise containers.EngineError("no such volume secret-name")

    monkeypatch.setattr(containers, "engine_call", fail)
    with pytest.raises(containers.EngineError) as e:
        containers._volume_rows(None, [_vol_row()], ["secret-name"])
    assert str(e.value) == "c1: volume options"


def test_req424_sanitised_names_map_to_the_same_project(tmp_path):
    cfg = Config().load(write(tmp_path))
    assert containers.project_name(cfg, "r", "a.b") == containers.project_name(cfg, "r", "a-b")
    assert containers.project_name(cfg, "r", "A B") == containers.project_name(cfg, "r", "a/b")


def test_req424_long_names_stay_within_the_project_limit(tmp_path):
    cfg = Config().load(write(tmp_path))
    for repo, name in (("r", "n" * 200), ("R" * 200, "n"), ("r", "Ü" * 200)):
        project = containers.project_name(cfg, repo, name)
        assert len(project) <= 63 and project.startswith("orch-")
        assert not project.startswith("-")


def test_req423_several_violations_name_the_first_container_and_one_rule():
    hostpath = "/home/private/place"
    bad = {
        "Mounts": [{"Type": "bind", "Source": hostpath}],
        "HostConfig": {
            "Privileged": True,
            "Devices": ["/dev/x"],
            "CapAdd": ["SYS_ADMIN"],
            "NetworkMode": "host",
            "PidMode": "host",
            "IpcMode": "host",
            "Binds": [f"{hostpath}:/c"],
        },
    }
    rows = [{**_row(), **bad, "Name": "first"}, {**_row(), **bad, "Name": "second"}]
    with pytest.raises(containers.EngineError) as e:
        containers.check_containers(rows, "p")
    assert str(e.value) == "first: bind mount"
    assert hostpath not in str(e.value)


def test_req423_container_network_mode_is_not_host():
    other = {**_row(), "Name": "other"}
    containers.check_containers([_row(NetworkMode="container:other"), other], "p")
    containers.check_containers([_row(NetworkMode="bridge", PidMode="container:other"), other], "p")
    with pytest.raises(containers.EngineError, match="c1: host network"):
        containers.check_containers([_row(NetworkMode="host")], "p")


def test_req423_b_option_like_volume_name_refused_before_any_engine_call(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("engine call")

    monkeypatch.setattr(containers, "engine_call", boom)
    with pytest.raises(containers.EngineError) as e:
        containers.volume_names([_vol_row("-v")])
    assert str(e.value) == "c1: volume options"


def test_req423_b_missing_name_uses_source():
    row = {**_row(), "Mounts": [{"Type": "volume", "Source": "s1"}]}
    assert containers.volume_names([row]) == ["s1"]
    containers.check_volumes([row], [{"Name": "s1", "Driver": "local", "Options": {}}])
    with pytest.raises(containers.EngineError, match="c1: volume options"):
        containers.check_volumes([row], [{"Name": "s1", "Driver": "nfs", "Options": {}}])


@pytest.mark.parametrize("driver", ["Local", "local ", " local", "LOCAL", ""])
def test_req423_b_driver_must_be_exactly_local(driver):
    with pytest.raises(containers.EngineError) as e:
        containers.check_volumes([_vol_row()], [{"Name": "v1", "Driver": driver, "Options": {}}])
    assert str(e.value) == "c1: volume options"


def test_req423_b_empty_key_option_refused():
    with pytest.raises(containers.EngineError) as e:
        containers.check_volumes(
            [_vol_row()], [{"Name": "v1", "Driver": "local", "Options": {"": ""}}]
        )
    assert str(e.value) == "c1: volume options"


def test_req423_b_unknown_row_fields_ignored():
    vol = {"Name": "v1", "Driver": "local", "Options": {}, "Scope": "x", "Labels": {"a": "b"}}
    containers.check_volumes([_vol_row()], [vol])


def test_req423_b_options_null_counts_as_empty_but_other_non_objects_refused():
    base = {"Name": "v1", "Driver": "local"}
    containers.check_volumes([_vol_row()], [{**base, "Options": None}])
    for bad in (0, False, "", [], "{}"):
        with pytest.raises(containers.EngineError, match="c1: volume options"):
            containers.check_volumes([_vol_row()], [{**base, "Options": bad}])


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("build", "build"),
        ("x\nincludes: y\ninclude", "include"),
        ("a:\n\tbuild: x", "build"),
        ("{env_file: x}", "env_file"),
        ("[extends]", "extends"),
        ("a,build", "build"),
        ("a:build", "build"),
        ("build:", "build"),
        ('build"', "build"),
        ("build'", "build"),
        ("build x", "build"),
        ("build\tx", "build"),
        ("x: &k {build: x}\ny:\n  <<: *k", "build"),
        ("a: |\n  include:\n  more", "include"),
        ("# build here\nimage: x", "build"),
    ],
)
def test_req423_word_boundaries_and_yaml_forms(text, rule):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == f"lease refused: compose file contains {rule}"


@pytest.mark.parametrize(
    "text",
    [
        "image: build-tools",
        "image: org/build:1",
        "command: ./build",
        "command: build.sh",
        "my_build: 1",
        "volumes: [include.d/]",
        "extends2: 1",
        "rebuilding: 1",
    ],
)
def test_req423_word_characters_keep_neighbours_clean(text):
    containers.check_compose_text(text)


@pytest.mark.parametrize("text", ["ébuild: x", "buildé: x", "xéinclude: y"])
def test_req423_non_ascii_neighbour_fails_closed(text):
    with pytest.raises(containers.EngineError, match="contains (build|include)"):
        containers.check_compose_text(text)


@pytest.mark.parametrize(
    "text",
    ["# only in a comment \\ x\nimage: y", "image: C:\\x", "build: x\n\\"],
)
def test_req423_backslash_anywhere_is_named_before_words(text):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == "lease refused: compose file contains backslash"


@pytest.mark.parametrize(
    "text",
    [
        "env_file: /home/marker-7f3/s.env",
        "image: /home/marker-7f3\\x",
        "extends:\n  file: /home/marker-7f3/c.yml",
    ],
)
def test_req423_refusal_message_holds_only_the_rule(text, capsys):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert "marker-7f3" not in str(raised.value) and "/home" not in str(raised.value)
    out = capsys.readouterr()
    assert "marker-7f3" not in out.out + out.err


def _crow(name="p_a_1", cid="id-a", **host):
    return {
        "Id": cid,
        "Name": name,
        "Labels": {containers.COMPOSE_PROJECT_KEY: "p"},
        "HostConfig": host,
    }


def _refused(rows, networks=frozenset()):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_containers(rows, "p", networks)
    return str(raised.value)


@pytest.mark.parametrize(
    "opts",
    [
        ["seccomp=unconfined"],
        ["apparmor=unconfined"],
        ["label=disable"],
        ["systempaths=unconfined"],
        ["unmask=ALL"],
        "seccomp=unconfined",
        [1],
    ],
)
def test_req423_c_security_options_refused(opts):
    message = _refused([_crow(SecurityOpt=opts)])
    assert message == "p_a_1: security options"
    assert "unconfined" not in message


@pytest.mark.parametrize(
    "opts",
    [
        ["no-new-privileges"],
        ["no-new-privileges:true"],
        ["no-new-privileges=true"],
        [],
        None,
    ],
)
def test_req423_c_security_options_pass(opts):
    containers.check_containers([_crow(SecurityOpt=opts)], "p")


@pytest.mark.parametrize(
    "key,value",
    [
        ("UsernsMode", "host"),
        ("UTSMode", "host"),
        ("CgroupnsMode", "host"),
        ("NetworkMode", "container:foreign-id"),
        ("NetworkMode", "ns:/proc/1/ns/net"),
        ("NetworkMode", "slirp4netns:allow_host_loopback=true"),
        ("NetworkMode", ["bridge"]),
        ("PidMode", None),
        ("PidMode", "keep-id"),
        ("PidMode", "container:id-a"),
        ("NetworkMode", "mynet"),
    ],
)
def test_req423_c_namespace_refused(key, value):
    message = _refused([_crow(**{key: value}), _crow("p_b_1", "id-b")])
    assert message == "p_a_1: namespace"
    for leak in ("/proc", "host_loopback", "foreign-id"):
        assert leak not in message


@pytest.mark.parametrize("ref", ["id-b", "p_b_1"])
def test_req423_c_namespace_container_of_the_set_passes(ref):
    rows = [_crow(PidMode=f"container:{ref}"), _crow("p_b_1", "id-b")]
    containers.check_containers(rows, "p")


def test_req423_c_namespace_network_name_and_plain_values_pass():
    containers.check_containers([_crow(NetworkMode="p_default")], "p", frozenset({"p_default"}))
    containers.check_containers([_crow(UsernsMode="keep-id")], "p")
    for value in containers.NAMESPACE_ALLOW:
        host = {k: value for k in containers.NAMESPACE_KEYS}
        containers.check_containers([_crow(**host)], "p")


def test_req423_c_existing_rule_texts_unchanged():
    assert _refused([_crow(NetworkMode="host")]) == "p_a_1: host network"


@pytest.mark.parametrize("text", ["x-podman:\n  in_pod: false", '"x-podman": {}'])
def test_req423_c_x_podman_refused(text):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == "lease refused: compose file contains x-podman"


def test_req423_c_x_podman_prefix_word_not_refused():
    containers.check_compose_text("x-podman-foo: 1")


@pytest.mark.parametrize("value", ["/", "/home/user", " ", 1, None, [], {}, True])
def test_req423_d_rootfs_refused(value):
    row = {**_row(), "Rootfs": value}
    with pytest.raises(containers.EngineError) as raised:
        containers.check_containers([row], "p")
    assert str(raised.value) == "c1: rootfs"


@pytest.mark.parametrize("extra", [{}, {"Rootfs": ""}])
def test_req423_d_rootfs_missing_or_empty_passes(extra):
    containers.check_containers([{**_row(), **extra}], "p")


def test_req423_d_rootfs_is_the_last_rule():
    row = {**_row(CapAdd=["SYS_ADMIN"]), "Rootfs": "/"}
    with pytest.raises(containers.EngineError, match="c1: cap_add$"):
        containers.check_containers([row], "p")


@pytest.mark.parametrize(
    "text",
    [
        "services:\n  a:\n    image: x\n    x-podman:\n      rootfs: /\n",
        "services:\n  a:\n    image: x\n    x-podman.rootfs: /\n",
    ],
)
def test_req423_d_x_podman_word_rule_covers_rootfs(text):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == "lease refused: compose file contains x-podman"


@pytest.mark.parametrize("value", ["/:O", "relative/dir", "\n", True, False, 0])
def test_req423_d_rootfs_hostile_values_refuse_the_sibling_not_the_first_row(value):
    first = {**_row(), "Name": "ok1", "Rootfs": ""}
    second = {**_row(), "Name": "c2", "Rootfs": value}
    assert _refused([first, second]) == "c2: rootfs"


@pytest.mark.parametrize("where", ["HostConfig", "Config"])
def test_req423_d_rootfs_at_the_wrong_level_passes(where):
    """Only the top-level inspect field Rootfs counts (REQ-423 (d)); a Rootfs key nested in
    HostConfig or Config is not what the engine reports for a host root filesystem, so this
    rule neither reads nor refuses it (other rules own those objects)."""
    row = _row()
    if where == "HostConfig":
        row["HostConfig"]["Rootfs"] = "/"
    else:
        row["Config"] = {"Rootfs": "/"}
    containers.check_containers([row], "p")


def test_req423_d_rootfs_refusal_cuts_a_long_name_to_the_limit():
    row = {**_row(), "Name": "n" * 200, "Rootfs": "/"}
    msg = _refused([row])
    assert msg == f"{'n' * 63}: rootfs"
    assert containers.NAME_LIMIT == 63


@pytest.mark.parametrize("path", ["/home/user/.ssh", "/run/user/1000", "/" + "d" * 299])
def test_req423_d_rootfs_refusal_never_leaks_the_path(path):
    msg = _refused([{**_row(), "Rootfs": path}])
    assert msg == "c1: rootfs"
    assert path not in msg and "/" not in msg


def test_req423_d_bind_mount_rule_comes_before_rootfs():
    row = {**_row(), "Rootfs": "/", "Mounts": [{"Type": "bind"}]}
    assert _refused([row]) == "c1: bind mount"


def test_req423_d_namespace_rule_comes_before_rootfs():
    row = {**_row(NetworkMode="ns:/proc/1/ns/net"), "Rootfs": "/"}
    assert _refused([row]) == "c1: namespace"


@pytest.mark.parametrize(
    "text",
    [
        "services:\n  a:\n    image: x\n      # note\n    x-podman:\n        rootfs: /\n",
        "services:\n  a:\n    image: x\n    x-podman:\n      # why\n\n      rootfs: /\n",
        "services: {a: {image: x, x-podman: {rootfs: /}}}",
        "{x-podman: {rootfs: /}}",
        'services:\n  a:\n    "x-podman.rootfs": "/"\n',
        '{"services": {"a": {"image": "x", "x-podman": {"rootfs": "/"}}}}',
        "x-podman:\n  rootfs: /\nservices:\n  a:\n    image: x\n",
    ],
)
def test_req423_d_x_podman_rootfs_forms_refused_without_leaking(text):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    msg = str(raised.value)
    assert msg == "lease refused: compose file contains x-podman"
    assert "/" not in msg and "rootfs" not in msg


@pytest.mark.parametrize(
    "opts",
    [
        ["no-new-privileges", "seccomp=unconfined"],
        ["seccomp=unconfined", "no-new-privileges"],
        ["no-new-privileges:false"],
        ["no-new-privileges=false"],
        ["NO-NEW-PRIVILEGES"],
        ["no-new-privileges "],
        {"no-new-privileges": True},
        {"seccomp": "unconfined"},
        0,
        True,
    ],
)
def test_req423_c_security_options_mixed_case_and_shape_refused(opts):
    assert _refused([_crow(SecurityOpt=opts)]) == "p_a_1: security options"


@pytest.mark.parametrize(
    "value",
    [
        "container:",
        "container:id-b:x",
        "container:-x",
        " host",
        "Host",
        "bridge ",
        "container: id-b",
    ],
)
def test_req423_c_namespace_malformed_value_refused(value):
    rows = [_crow(NetworkMode=value), _crow("p_b_1", "id-b")]
    assert _refused(rows) == "p_a_1: namespace"


def test_req423_c_namespace_project_network_only_when_listed():
    row = _crow(NetworkMode="p_default")
    assert _refused([row]) == "p_a_1: namespace"
    assert _refused([row], frozenset({"other_default"})) == "p_a_1: namespace"
    containers.check_containers([row], "p", frozenset({"p_default"}))


def test_req423_c_namespace_network_name_is_only_for_network_mode():
    row = _crow(PidMode="p_default")
    assert _refused([row], frozenset({"p_default"})) == "p_a_1: namespace"


def test_req423_c_namespace_container_ref_must_match_an_id_or_name_exactly():
    long_id = "abcdef0123456789"
    rows = [_crow(NetworkMode=f"container:{long_id[:12]}"), _crow("p_b_1", long_id)]
    assert _refused(rows) == "p_a_1: namespace"
    rows = [_crow(NetworkMode="container:p_b"), _crow("p_b_1", long_id)]
    assert _refused(rows) == "p_a_1: namespace"
    rows = [_crow(NetworkMode=f"container:{long_id}"), _crow("p_b_1", long_id)]
    containers.check_containers(rows, "p")


def test_req423_c_namespace_containers_may_reference_each_other():
    rows = [
        _crow("p_a_1", "id-a", NetworkMode="container:id-b"),
        _crow("p_b_1", "id-b", NetworkMode="container:p_a_1"),
    ]
    containers.check_containers(rows, "p")


def test_req423_c_namespace_row_of_another_project_is_not_in_the_set():
    # The inspect set holds only this project's rows; the foreign container is absent from it.
    rows = [_crow(IpcMode="container:foreign-id")]
    assert _refused(rows) == "p_a_1: namespace"


@pytest.mark.parametrize("key", containers.NAMESPACE_KEYS)
@pytest.mark.parametrize("value", [None, 0, True, {}, ["private"]])
def test_req423_c_namespace_non_string_value_refused_for_every_key(key, value):
    assert _refused([_crow(**{key: value})]) == "p_a_1: namespace"


@pytest.mark.parametrize("value", ["auto:size=65536", "keep-id:uid=0", "nomap:x", "Auto"])
def test_req423_c_userns_option_suffix_refused(value):
    assert _refused([_crow(UsernsMode=value)]) == "p_a_1: namespace"


@pytest.mark.parametrize("value", ["auto", "keep-id", "nomap"])
def test_req423_c_userns_words_only_for_userns(value):
    containers.check_containers([_crow(UsernsMode=value)], "p")
    for key in ("NetworkMode", "PidMode", "IpcMode", "UTSMode", "CgroupnsMode"):
        assert _refused([_crow(**{key: value})]) == "p_a_1: namespace"


def test_req423_c_refusal_name_is_cut_to_63_characters():
    name = "n" * 200
    for host in ({"SecurityOpt": ["seccomp=unconfined"]}, {"PidMode": "keep-id"}):
        message = _refused([_crow(name=name, **host)])
        assert message.startswith("n" * 63 + ": ")
        assert not message.startswith("n" * 64)


def test_req423_c_refusal_messages_hold_only_name_and_rule():
    marker = "MARKERVALUE"
    cases = [
        ({"NetworkMode": f"container:{marker}"}, "namespace"),
        ({"UsernsMode": f"auto:size={marker}"}, "namespace"),
        ({"IpcMode": f"ns:/{marker}"}, "namespace"),
        ({"SecurityOpt": [f"seccomp={marker}"]}, "security options"),
        ({"SecurityOpt": {marker: 1}}, "security options"),
    ]
    for host, rule in cases:
        assert _refused([_crow(**host)]) == f"p_a_1: {rule}"


def test_req423_c_earlier_rules_win_over_security_options_and_namespace():
    both = {"CapAdd": ["NET_ADMIN"], "SecurityOpt": ["seccomp=unconfined"]}
    assert _refused([_crow(**both)]) == "p_a_1: cap_add"
    host = {"NetworkMode": "host", "SecurityOpt": ["seccomp=unconfined"], "UTSMode": "host"}
    assert _refused([_crow(**host)]) == "p_a_1: host network"
    host = {"SecurityOpt": ["seccomp=unconfined"], "UTSMode": "host"}
    assert _refused([_crow(**host)]) == "p_a_1: security options"


EXCL = "lease refused: compose file contains exclamation mark"


@pytest.mark.parametrize(
    "text",
    [
        "!",
        "image: x\n!",
        "!image: x",
        "image: x\n!\nname: y",
        "image: 'a!b'",
        'image: "a!b"',
        "command: |\n  echo hi!\nimage: x",
        "# only in a comment !\nimage: x",
        "!!binary ZW52X2ZpbGU=: ../secrets.env",
        "env_file: !!binary Li4vc2VjcmV0cy5lbnY=",
        "!!str env_file: x",
        "image: !foo x",
        "image: !<tag:yaml.org,2002:binary> eA==",
        "image: !!%62inary eA==",
        "%TAG !e! tag:yaml.org,2002:\n---\nimage: !e!binary eA==",
        "%TAG ! tag:yaml.org,2002:\n---\nimage: !binary eA==",
    ],
    ids=[
        "alone",
        "at_end",
        "at_start",
        "alone_on_line",
        "single_quoted",
        "double_quoted",
        "block_scalar",
        "comment",
        "binary_key",
        "binary_value",
        "str_env_file",
        "local_tag",
        "verbatim_tag",
        "uri_escape_tag",
        "tag_directive_named_handle",
        "tag_directive_primary_handle",
    ],
)
def test_req423_e_exclamation_mark_refused(text):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == EXCL


def test_req423_e_message_holds_only_the_rule(capsys):
    text = "!!binary /home/marker-9e1: x"
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == EXCL
    assert "marker-9e1" not in str(raised.value)
    out = capsys.readouterr()
    assert "marker-9e1" not in out.out + out.err


@pytest.mark.parametrize(
    "text,message",
    [
        ("\\ !", "lease refused: compose file contains backslash"),
        ("! include: x", EXCL),
        ("include: x !", EXCL),
    ],
)
def test_req423_e_rule_order(text, message):
    with pytest.raises(containers.EngineError) as raised:
        containers.check_compose_text(text)
    assert str(raised.value) == message


def test_req423_e_fullwidth_exclamation_is_not_an_ascii_mark():
    # Current outcome: U+FF01 is not '!' so the rule does not fire and the text passes.
    # YAML does not treat it as a tag indicator either.
    containers.check_compose_text("image: ！binary x")
