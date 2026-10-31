"""The container engine: the only module that starts engine or compose programs (ADR-0083).

Without a `[containers]` table orch never starts an engine program. The endpoint reaches
child processes only (`--url`/`-H` for engine calls, `CONTAINER_HOST`/`DOCKER_HOST` in the
environment of compose calls); orch's own environment is never written.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import hooks, secrets
from .config import Config
from .util import sh

ENGINE_TIMEOUT = 120
COMPOSE_TIMEOUT = 600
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


def _run(cfg: Config, cmd: list[str], timeout: float, env: dict[str, str] | None) -> str:
    cwd = _cwd(cfg)
    try:
        Path(cwd).mkdir(parents=True, exist_ok=True)
        result = sh(cmd, cwd=cwd, check=False, timeout=timeout, extra_env=env)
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
    return _run(cfg, [*st.compose, *args], timeout, env)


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


def _configured(cfg: Config) -> bool:
    return hooks.has_key(cfg.raw, "containers")


hooks.register_feature(
    hooks.Feature(
        "container-engine",
        since="0.46",
        keys=("containers",),
        docs="docs/extending.md",
        summary="orch drives a rootless or remote container engine",
        applies=_configured,
        configured=_configured,
    )
)
