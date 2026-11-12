"""The container engine: the only module that starts engine or compose programs (ADR-0083).

Without a `[containers]` table orch never starts an engine program. The endpoint reaches
child processes only (`--url`/`-H` for engine calls, `CONTAINER_HOST`/`DOCKER_HOST` in the
environment of compose calls); orch's own environment is never written.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..platform import hooks, secrets
from ..platform.config import C, Config
from ..platform.util import git, log, sh

ENGINE_TIMEOUT = 120
COMPOSE_TIMEOUT = 600
HOST_FILE_WORDS = ("env_file", "label_file", "build", "extends", "include", "x-podman")
COMPOSE_ENV_ALLOW = (
    "PATH",
    "HOME",
    "USER",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
)
_HOST_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])(" + "|".join(HOST_FILE_WORDS) + r")(?![A-Za-z0-9_./-])"
)
_X_PODMAN_RE = re.compile(r"(?<![A-Za-z0-9_./-])x-podman(?![A-Za-z0-9_/-])")
STDERR_LIMIT = 300
DEFAULT_COMPOSE = {"podman": ("podman-compose",), "docker": ("docker", "compose")}
SCHEMES = ("unix://", "ssh://", "tcp://")


class EngineError(Exception):
    """An engine or compose call failed, or the engine cannot be used."""


@dataclass(frozen=True)
class Settings:
    engine: str
    endpoint: str
    compose: tuple[str, ...]
    tls_dir: str | None
    allow_rootful: bool
    agent_objects: str


_cache: dict[Settings, str] = {}


def _safe(text: object) -> str:
    """One printable line of untrusted text, cut at STDERR_LIMIT characters."""
    line = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(text)).split())
    return line if len(line) <= STDERR_LIMIT else line[: STDERR_LIMIT - 3] + "..."


def settings(cfg: Config) -> Settings | None:
    """The `[containers]` settings with defaults, or None without the table."""
    table = cfg.raw.get("containers")
    if table is None:
        return None
    engine = table["engine"]
    key = ("containers", "endpoint")
    try:
        endpoint = secrets.resolve(table.get("endpoint", ""), key, cfg.keyring_service)
    except secrets.SecretError as e:
        raise EngineError(f"containers.endpoint: {_safe(e)}") from None
    compose = tuple(table.get("compose") or DEFAULT_COMPOSE[engine])
    return Settings(
        engine=engine,
        endpoint=endpoint,
        compose=compose,
        tls_dir=table.get("tls_dir"),
        allow_rootful=table.get("allow_rootful", False),
        agent_objects=table.get("agent_objects", "remove"),
    )


def workspace_id(cfg: Config) -> str:
    """First 12 hex digits of the SHA-256 of the resolved orch.toml path."""
    return hashlib.sha256(str(Path(cfg.path).resolve()).encode()).hexdigest()[:12]


def _required(cfg: Config) -> Settings:
    st = settings(cfg)
    if st is None:
        raise EngineError("no [containers] table in orch.toml")
    return st


def _cwd(cfg: Config) -> str:
    return str(cfg.tmp_root) if cfg.tmp_root is not None else tempfile.gettempdir()


def _run(
    cfg: Config,
    cmd: list[str],
    timeout: float,
    env: dict[str, str] | None,
    unset: tuple[str, ...] = (),
) -> str:
    cwd = _cwd(cfg)
    try:
        Path(cwd).mkdir(parents=True, exist_ok=True)
        result = sh(cmd, cwd=cwd, check=False, timeout=timeout, extra_env=env, unset=unset)
    except subprocess.TimeoutExpired:
        raise EngineError(f"{cmd[0]} timed out after {timeout:g} s") from None
    except OSError as e:
        raise EngineError(f"{cmd[0]} could not start: {_safe(e)}") from None
    if result.returncode != 0:
        raise EngineError(f"{cmd[0]} exited {result.returncode}: {_safe(result.stderr)}")
    return result.stdout


def _refuse_plain_tcp(st: Settings) -> None:
    if st.endpoint.startswith("tcp://") and not st.tls_dir:
        raise EngineError("containers.endpoint tcp:// needs containers.tls_dir")


def engine_call(cfg: Config, args: list[str], timeout: float = ENGINE_TIMEOUT) -> str:
    """Run the engine program with the endpoint option; return its stdout."""
    st = _required(cfg)
    _refuse_plain_tcp(st)
    cmd = [st.engine]
    if st.endpoint:
        cmd += ["--url" if st.engine == "podman" else "-H", st.endpoint]
    return _run(cfg, cmd + list(args), timeout, None)


def compose_call(cfg: Config, args: list[str], timeout: float = COMPOSE_TIMEOUT) -> str:
    """Run the compose command; the endpoint reaches it only through its environment."""
    st = _required(cfg)
    _refuse_plain_tcp(st)
    env: dict[str, str] = {}
    if st.endpoint:
        env["CONTAINER_HOST" if st.engine == "podman" else "DOCKER_HOST"] = st.endpoint
        if st.engine == "docker" and st.endpoint.startswith("tcp://") and st.tls_dir:
            env["DOCKER_CERT_PATH"] = st.tls_dir
            env["DOCKER_TLS_VERIFY"] = "1"
    drop = tuple(k for k in os.environ if k not in COMPOSE_ENV_ALLOW and k not in env)
    return _run(cfg, [*st.compose, *args], timeout, env, unset=drop)


def _rootless(engine: str, info: dict[str, Any]) -> bool:
    if engine == "podman":
        host = info.get("host")
        security = host.get("security") if isinstance(host, dict) else None
        return isinstance(security, dict) and security.get("rootless") is True
    options = info.get("SecurityOptions")
    return isinstance(options, list) and any(
        isinstance(o, str) and "name=rootless" in o for o in options
    )


def variant(cfg: Config) -> str:
    """Classify the engine: rootless-local, rootful-local or remote (ADR-0083 Decision 1)."""
    st = _required(cfg)
    if st in _cache:
        return _cache[st]
    scheme = st.endpoint.partition("://")[0] + "://" if "://" in st.endpoint else ""
    if st.endpoint and scheme not in SCHEMES:
        raise EngineError(
            f"containers.endpoint scheme {_safe(scheme or '(none)')[:16]} is not supported; "
            "use unix://, ssh:// or tcp://"
        )
    if scheme == "tcp://":
        if st.engine != "docker":
            raise EngineError("containers.endpoint tcp:// needs engine = docker; use ssh://")
        if not st.tls_dir:
            raise EngineError("containers.endpoint tcp:// needs containers.tls_dir")
    out = engine_call(cfg, ["info", "--format", "json"])
    try:
        info = json.loads(out)
    except ValueError:
        info = None
    if not isinstance(info, dict):
        raise EngineError("engine info did not return a JSON object")
    if scheme in ("ssh://", "tcp://"):
        result = "remote"
    elif _rootless(st.engine, info):
        result = "rootless-local"
    elif st.allow_rootful:
        result = "rootful-local"
    else:
        raise EngineError(
            "the engine is rootful; set containers.allow_rootful = true to accept it (ADR-0083)"
        )
    _cache.clear()  # a reload with a changed table has another key; keep one entry
    _cache[st] = result
    return result


@dataclass(frozen=True)
class Lease:
    project: str
    containers: tuple[str, ...]


COMPOSE_PROJECT_KEY = "com.docker.compose.project"
NAME_LIMIT = 63
_open: set[str] = set()
_open_lock = threading.Lock()


def project_name(cfg: Config, repo: str, name: str) -> str:
    """`orch-<workspace id>-<repo>-<name>`, lower-cased, `[a-z0-9_-]` only, cut to 63."""
    raw = f"orch-{workspace_id(cfg)}-{repo}-{name}".lower()
    return re.sub(r"[^a-z0-9_-]", "-", raw)[:NAME_LIMIT]


def _labels(row: dict[str, Any]) -> dict[str, Any]:
    labels = row.get("Labels")
    if not isinstance(labels, dict):
        config = row.get("Config")
        labels = config.get("Labels") if isinstance(config, dict) else None
    return labels if isinstance(labels, dict) else {}


def _row_name(row: dict[str, Any]) -> str:
    name = row.get("Name")
    if isinstance(name, str) and name:
        return name.lstrip("/")
    names = row.get("Names")
    if isinstance(names, list) and names and isinstance(names[0], str):
        return names[0].lstrip("/")
    if isinstance(names, str) and names:
        return names
    return str(row.get("Id") or row.get("ID") or "?")


_VOLUME_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _is_host_bind(entry: Any) -> bool:
    """A `HostConfig.Binds` entry; engines list named volumes there too (`vol:/data:rw`)."""
    if not isinstance(entry, str):
        return True
    return _VOLUME_NAME.fullmatch(entry.partition(":")[0]) is None


def _has_bind(mounts: Any, host: dict[str, Any]) -> bool:
    """A bind mount anywhere the engine may report it; unreadable values fail closed."""
    if mounts is not None:
        if not isinstance(mounts, list):
            return True
        if any(isinstance(m, dict) and m.get("Type") == "bind" for m in mounts):
            return True
    binds = host.get("Binds")
    if binds is not None and (not isinstance(binds, list) or any(_is_host_bind(b) for b in binds)):
        return True
    hmounts = host.get("Mounts")
    if hmounts is None:
        return False
    if not isinstance(hmounts, list):
        return True
    return any(isinstance(m, dict) and m.get("Type") == "bind" for m in hmounts)


SECURITY_OPT_ALLOW = frozenset(
    {"no-new-privileges", "no-new-privileges:true", "no-new-privileges=true"}
)
NAMESPACE_KEYS = ("NetworkMode", "PidMode", "IpcMode", "UTSMode", "UsernsMode", "CgroupnsMode")
NAMESPACE_ALLOW = frozenset(
    {"", "default", "private", "shareable", "none", "bridge", "slirp4netns", "pasta"}
)
USERNS_ALLOW = NAMESPACE_ALLOW | {"auto", "keep-id", "nomap"}


def _security_opt_ok(host: dict[str, Any]) -> bool:
    opts = host.get("SecurityOpt")
    if opts is None:
        return True
    return isinstance(opts, list) and all(
        isinstance(o, str) and o in SECURITY_OPT_ALLOW for o in opts
    )


def _namespace_ok(
    host: dict[str, Any],
    row: dict[str, Any],
    inspect_rows: list[dict[str, Any]],
    networks: frozenset[str],
) -> bool:
    others = {v for r in inspect_rows if r is not row for v in (r.get("Id"), _row_name(r)) if v}
    for key in NAMESPACE_KEYS:
        if key not in host:
            continue
        value = host[key]
        if not isinstance(value, str):
            return False
        allow = USERNS_ALLOW if key == "UsernsMode" else NAMESPACE_ALLOW
        if value in allow or (key == "NetworkMode" and value in networks):
            continue
        if value.startswith("container:") and value[len("container:") :] in others:
            continue
        return False
    return True


def check_containers(
    inspect_rows: list[dict[str, Any]], project: str, networks: frozenset[str] = frozenset()
) -> None:
    """Refuse a project whose container has host access (ADR-0083 Decision 6, step 4)."""
    for row in inspect_rows:
        host = row.get("HostConfig")
        host = host if isinstance(host, dict) else {}
        mounts = row.get("Mounts")
        rule = None
        if _labels(row).get(COMPOSE_PROJECT_KEY) != project:
            rule = "missing project label"
        elif _has_bind(mounts, host):
            rule = "bind mount"
        elif host.get("Privileged") is True:
            rule = "privileged"
        elif host.get("Devices"):
            rule = "devices"
        elif host.get("CapAdd"):
            rule = "cap_add"
        elif host.get("NetworkMode") == "host":
            rule = "host network"
        elif host.get("PidMode") == "host":
            rule = "host pid"
        elif host.get("IpcMode") == "host":
            rule = "host ipc"
        elif not _security_opt_ok(host):
            rule = "security options"
        elif not _namespace_ok(host, row, inspect_rows, networks):
            rule = "namespace"
        elif "Rootfs" in row and row["Rootfs"] != "":
            rule = "rootfs"
        if rule:
            raise EngineError(f"{_safe(_row_name(row))[:NAME_LIMIT]}: {rule}")


def _refuse(row: dict[str, Any], rule: str) -> EngineError:
    return EngineError(f"{_safe(_row_name(row))[:NAME_LIMIT]}: {rule}")


def _mounted_volumes(row: dict[str, Any]) -> list[str]:
    mounts = row.get("Mounts")
    names: list[str] = []
    for m in mounts if isinstance(mounts, list) else []:
        if isinstance(m, dict) and m.get("Type") == "volume":
            name = m.get("Name") if "Name" in m else m.get("Source")
            names.append(name if isinstance(name, str) else "")
    return names


def volume_names(inspect_rows: list[dict[str, Any]]) -> list[str]:
    """Named volumes the containers mount, deduplicated in order (refuses an option-like name)."""
    names: list[str] = []
    for row in inspect_rows:
        for name in _mounted_volumes(row):
            if name.startswith("-"):
                raise _refuse(row, "volume options")
            if name and name not in names:
                names.append(name)
    return names


def check_volumes(inspect_rows: list[dict[str, Any]], volume_rows: list[dict[str, Any]]) -> None:
    """Refuse a named volume that may bind a host path (REQ-423 (b); ADR-0083 step 4).

    Accepted: Driver exactly "local" and Options an empty object (null counts as empty). A
    missing row, a missing or malformed field, or any option is refused as "volume options".
    """
    known = {r.get("Name"): r for r in volume_rows if isinstance(r, dict)}
    for row in inspect_rows:
        for name in _mounted_volumes(row):
            vol = known.get(name)
            if (
                vol is None
                or vol.get("Driver") != "local"
                or "Options" not in vol
                or (vol["Options"] is not None and vol["Options"] != {})
            ):
                raise _refuse(row, "volume options")


def _volume_rows(cfg: Config, inspect_rows: list[dict[str, Any]], names: list[str]) -> list[Any]:
    """`volume inspect` rows; a failing call or output that is not a JSON array is a refusal."""
    first = next(r for r in inspect_rows if _mounted_volumes(r))
    try:
        data = json.loads(engine_call(cfg, ["volume", "inspect", *names]))
    except (EngineError, ValueError):
        raise _refuse(first, "volume options") from None
    if not isinstance(data, list):
        raise _refuse(first, "volume options")
    return data


def _rows(out: str, strict: bool = False) -> list[dict[str, Any]]:
    """Rows of a JSON listing: one array, or one object per line (Docker).

    With `strict`, a non-empty listing that holds no JSON at all raises EngineError.
    """
    text = out.strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except ValueError:
        data = []
        for line in text.splitlines():
            try:
                data.append(json.loads(line))
            except ValueError:
                continue
        if strict and not data:
            raise EngineError("listing is not JSON") from None
    if isinstance(data, dict):
        data = [data]
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _row_id(row: dict[str, Any]) -> str:
    value = next((row[k] for k in ("Id", "ID", "id", "Name", "name") if row.get(k)), "")
    # An id that starts with "-" would be read as an option by the engine.
    return value if isinstance(value, str) and not value.startswith("-") else ""


def _listing(kind: str, engine: str) -> list[str] | None:
    """Engine arguments that list objects of a kind; None when the engine has none."""
    if kind == "containers":
        return ["ps", "-a"]
    if kind == "pods":
        return ["pod", "ls"] if engine == "podman" else None
    return [kind[:-1], "ls"]


def _pod_name(project: str) -> str:
    """The pod podman-compose creates for a project; it carries no compose project label."""
    return f"pod_{project}"


def _labelled(cfg: Config, kind: str, project: str) -> list[str]:
    args = _listing(kind, _required(cfg).engine)
    if args is None:
        return []
    if kind == "pods":  # Podman pods are unlabelled: match the exact orch-owned name
        out = engine_call(cfg, [*args, "--format", "json"])
        name = _pod_name(project)
        return [
            i
            for r in _rows(out)
            if (r.get("Name") or r.get("name")) == name
            for i in [_row_id(r)]
            if i
        ]
    out = engine_call(
        cfg, [*args, "--filter", f"label={COMPOSE_PROJECT_KEY}={project}", "--format", "json"]
    )
    return [i for i in (_row_id(r) for r in _rows(out)) if i]


def _labelled_names(cfg: Config, kind: str, project: str) -> frozenset[str]:
    args = _listing(kind, _required(cfg).engine)
    if args is None:
        return frozenset()
    out = engine_call(
        cfg, [*args, "--filter", f"label={COMPOSE_PROJECT_KEY}={project}", "--format", "json"]
    )
    names = (r.get("Name", r.get("name")) for r in _rows(out))
    return frozenset(n for n in names if isinstance(n, str) and n and not n.startswith("-"))


def _remove_labelled(cfg: Config, project: str, keep_volumes: bool) -> None:
    removal = {
        "containers": ["rm", "-f"],
        "pods": ["pod", "rm", "-f"],
        "volumes": ["volume", "rm"],
        "networks": ["network", "rm"],
    }
    for kind, args in removal.items():
        if kind == "volumes" and keep_volumes:
            continue
        try:
            for ident in _labelled(cfg, kind, project):
                engine_call(cfg, [*args, ident])
        except EngineError as e:
            log(f"lease {project}: removing {kind} failed: {e}")


def _teardown(cfg: Config, project: str, file: Path, keep_volumes: bool) -> BaseException | None:
    """Logs a failing step and runs the next one; returns a KeyboardInterrupt/SystemExit seen."""
    pending: BaseException | None = None
    down = ["-p", project, "-f", str(file), "down"] + ([] if keep_volumes else ["-v"])
    for step in (
        lambda: compose_call(cfg, down),
        lambda: _remove_labelled(cfg, project, keep_volumes),
    ):
        try:
            step()
        except (KeyboardInterrupt, SystemExit) as e:
            pending = pending or e
            log(f"lease {project}: teardown interrupted: {_safe(e)}")
        except BaseException as e:  # noqa: BLE001 - logged only; the caller's exception wins
            log(f"lease {project}: teardown step failed: {_safe(e)}")
    return pending


def check_compose_text(text: str) -> None:
    """Refuse host-file references and YAML tags; the message names only the rule."""
    if "\\" in text:
        raise EngineError("lease refused: compose file contains backslash")
    if "!" in text:
        raise EngineError("lease refused: compose file contains exclamation mark")
    found = {m.group(1) for m in _HOST_FILE_RE.finditer(text)}
    if _X_PODMAN_RE.search(text):  # also the dotted key x-podman.rootfs
        found.add("x-podman")
    for word in HOST_FILE_WORDS:
        if word in found:
            raise EngineError(f"lease refused: compose file contains {word}")


def _base_file(cfg: Config, repo: str, compose_path: str, base_rev: str) -> str:
    """The compose file text at `base_rev`, a commit of the repo's base branch."""
    table = cfg.repos.get(repo)
    if table is None:
        raise EngineError(f"unknown repo {_safe(repo)[:NAME_LIMIT]}")
    checkout = str((cfg.root / table["path"]).resolve())
    base = table.get("base_branch", "main")
    if base_rev.startswith("-") or not base_rev:
        raise EngineError("base revision is not a commit of the base branch")
    rev = git(
        "rev-parse", "--verify", "--quiet", f"{base_rev}^{{commit}}", cwd=checkout, check=False
    )
    sha = rev.stdout.strip()
    if rev.returncode != 0 or not sha:
        raise EngineError("base revision is not a commit")
    anc = git("merge-base", "--is-ancestor", sha, f"refs/heads/{base}", cwd=checkout, check=False)
    if anc.returncode != 0:
        raise EngineError(f"base revision is not a commit of the base branch {base}")
    shown = git("show", f"{sha}:{compose_path}", cwd=checkout, check=False)
    if shown.returncode != 0:
        raise EngineError(f"compose file {_safe(compose_path)[:NAME_LIMIT]} not in base revision")
    return shown.stdout


@contextmanager
def lease(
    repo: str, compose_path: str, base_rev: str, name: str, keep_volumes: bool = False
) -> Iterator[Lease]:
    """A compose project built from the base revision, checked, and always torn down."""
    cfg = C
    project = project_name(cfg, repo, name)
    with _open_lock:
        if project in _open:
            raise EngineError(f"lease {project} is already open")
        _open.add(project)
    tmp: str | None = None
    file: Path | None = None
    caller: BaseException | None = None
    try:
        variant(cfg)
        text = _base_file(cfg, repo, compose_path, base_rev)
        check_compose_text(text)
        parent = Path(_cwd(cfg))
        parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.mkdtemp(prefix="lease-", dir=parent)  # mode 0700
        file = Path(tmp) / "compose.yaml"
        file.write_text(text, encoding="utf-8")
        compose_call(cfg, ["-p", project, "-f", str(file), "up", "--no-start", "--no-build"])
        ids = _labelled(cfg, "containers", project)
        rows = _rows(engine_call(cfg, ["inspect", *ids])) if ids else []
        if not ids or len(rows) != len(ids):
            raise EngineError("lease refused: created containers could not be checked")
        check_containers(rows, project, _labelled_names(cfg, "networks", project))
        names = volume_names(rows)
        if names:
            check_volumes(rows, _volume_rows(cfg, rows, names))
        compose_call(cfg, ["-p", project, "-f", str(file), "start"])
        yield Lease(project, tuple(_row_name(r) for r in rows))
    except BaseException as e:
        caller = e
        raise
    finally:
        pending: BaseException | None = None
        try:
            if file is not None:
                pending = _teardown(cfg, project, file, keep_volumes)
            if tmp is not None:
                shutil.rmtree(tmp, ignore_errors=True)
        finally:
            with _open_lock:
                _open.discard(project)
        if pending is not None and caller is None:
            raise pending


def _label_value(row: dict[str, Any], key: str) -> str:
    """The value of one label; Docker lists labels as a `k=v,k=v` string, Podman as an object."""
    labels = row.get("Labels", row.get("labels"))
    if isinstance(labels, str):
        labels = dict(p.partition("=")[::2] for p in labels.split(",") if p)
    if not isinstance(labels, dict):
        labels = _labels(row)
    value = labels.get(key)
    return value if isinstance(value, str) else ""


def _owned(row: dict[str, Any], kind: str, prefix: str) -> bool:
    if kind == "pods":  # unlabelled by podman-compose: the name pod_<project> is the marker
        name = row.get("Name") or row.get("name")
        return isinstance(name, str) and name.startswith(_pod_name(prefix))
    return _label_value(row, COMPOSE_PROJECT_KEY).startswith(prefix)


def cleanup(cfg: Config) -> int:
    """Remove every engine object of this workspace left by earlier runs (REQ-425).

    Matches the compose project label against `orch-<workspace id>-` (never a name prefix),
    with one exception: podman-compose labels no pod, so a pod is matched by the exact form
    `pod_orch-<workspace id>-...`. Removes containers, pods, volumes, then networks. A
    failing engine call is logged and ends the clean-up with 0.
    """
    prefix = f"orch-{workspace_id(cfg)}-"
    removal = {
        "containers": ["rm", "-f"],
        "pods": ["pod", "rm", "-f"],
        "volumes": ["volume", "rm"],
        "networks": ["network", "rm"],
    }
    removed = 0
    try:
        variant(cfg)  # a refused engine (rootful without allow_rootful, bad endpoint) is not driven
        engine = _required(cfg).engine
        found: dict[str, list[str]] = {}
        for kind in removal:
            args = _listing(kind, engine)
            if args is None:
                continue
            filters = [] if kind == "pods" else ["--filter", f"label={COMPOSE_PROJECT_KEY}"]
            out = engine_call(cfg, [*args, *filters, "--format", "json"])
            found[kind] = [
                i
                for r in _rows(out, strict=True)
                if _owned(r, kind, prefix)
                for i in [_row_id(r)]
                if i
            ]
        for kind, args in removal.items():
            for ident in found.get(kind, []):
                try:
                    engine_call(cfg, [*args, ident])
                    removed += 1
                except EngineError as e:
                    log(
                        f"engine clean-up at start: removing {kind[:-1]} {_safe(ident)} "
                        f"failed: {_safe(e)}"
                    )
    except EngineError as e:
        log(f"engine clean-up at start failed: {_safe(e)}")
        return 0
    if removed:
        log(f"removed {removed} leftover engine object(s) of earlier runs")
    return removed


SNAPSHOT_KINDS = (
    ("container", "containers"),
    ("pod", "pods"),
    ("volume", "volumes"),
    ("network", "networks"),
)
SWEEP_REMOVAL = {
    "container": ["rm", "-f"],
    "pod": ["pod", "rm", "-f"],
    "volume": ["volume", "rm"],
    "network": ["network", "rm"],
}


def _all_rows(cfg: Config) -> dict[str, list[dict[str, Any]]]:
    variant(cfg)  # a refused engine is not driven
    engine = _required(cfg).engine
    found: dict[str, list[dict[str, Any]]] = {}
    for kind, plural in SNAPSHOT_KINDS:
        args = _listing(plural, engine)
        if args is None:
            continue
        found[kind] = _rows(engine_call(cfg, [*args, "--format", "json"]))
    return found


def snapshot(cfg: Config) -> dict[str, set[str]] | None:
    """Ids of all engine objects per kind before an agent run; None (logged) on a failure."""
    try:
        return {k: {i for i in map(_row_id, rows) if i} for k, rows in _all_rows(cfg).items()}
    except EngineError as e:
        log(f"engine snapshot before the agent run failed: {_safe(e)}")
        return None


def _sweep_text(verb: str, found: list[tuple[str, str, str]]) -> str:
    shown = "; ".join(f"{k} {_safe(i)[:12]} {n[:80]}" for k, i, n in found[:20])
    more = f"; and {len(found) - 20} more" if len(found) > 20 else ""
    return f"{verb} {len(found)} engine object(s) the agent run left: {shown}{more}"


def sweep(cfg: Config, before: dict[str, set[str]], ticket: str) -> str | None:
    """Remove (or report) objects created since `before` outside open leases (REQ-426)."""
    try:
        st = _required(cfg)
        listed = _all_rows(cfg)
        # Read the open projects after the listing: a lease registers before it creates objects,
        # so every leased object that exists at listing time has its project in this set.
        with _open_lock:
            open_projects = set(_open)
        # Lease membership is decided engine-side by the exact label filter, as the teardown does;
        # a label string an agent forged on a Docker row is never parsed for this decision.
        leased: dict[str, set[str]] = {}
        for kind, plural in SNAPSHOT_KINDS:
            leased[kind] = {i for p in open_projects for i in _labelled(cfg, plural, p)}
        new: list[tuple[str, str, str]] = []
        for kind, rows in listed.items():
            for row in rows:
                ident = _row_id(row)
                if not ident or ident in before.get(kind, set()):
                    continue
                if ident in leased.get(kind, set()):
                    continue
                if kind == "container" and row.get("IsInfra") is True:
                    continue  # a pod's infra container goes with its pod
                name = row.get("Name") or row.get("name") or _row_name(row)
                new.append((kind, ident, _safe(name)))
        done: list[tuple[str, str, str]] = []
        for kind in SWEEP_REMOVAL:
            for item in (x for x in new if x[0] == kind):
                shown = f"{ticket}: engine object {item[0]} {_safe(item[1])[:12]} {item[2][:80]}"
                if st.agent_objects == "report":
                    log(f"{shown} left")
                    done.append(item)
                    continue
                try:
                    engine_call(cfg, [*SWEEP_REMOVAL[kind], item[1]])
                except EngineError as e:
                    log(f"{shown} left: removing failed: {_safe(e)}")
                    continue
                log(f"{shown} removed")
                done.append(item)
        if not done:
            return None
        return _sweep_text("Found" if st.agent_objects == "report" else "Removed", done)
    except EngineError as e:
        log(f"engine sweep after the agent run failed: {_safe(e)}")
        return None


def _configured(cfg: Config) -> bool:
    return hooks.has_key(cfg.raw, "containers")


hooks.register_feature(
    hooks.Feature(
        "container-engine",
        since="0.46",
        keys=("containers",),
        docs="docs/guide/how/container-engine.md, docs/extending.md",
        summary="orch drives a rootless or remote container engine",
        applies=_configured,
        configured=_configured,
    ),
    module=__name__,
)
