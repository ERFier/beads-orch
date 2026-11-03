"""Validate and resolve secret references without retaining secret values."""

from __future__ import annotations

import os
import re
import types
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .feature_registry import Feature, register_feature

Key = tuple[str, str]
SECRET_KEYS: tuple[Key, ...] = (
    ("notify", "ntfy_url"),
    ("notify", "ntfy_token"),
    ("containers", "endpoint"),
)
URL_KEY: Key = ("notify", "ntfy_url")
TOKEN_KEY: Key = ("notify", "ntfy_token")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
ENV_RE = re.compile(r"[A-Z_][A-Z0-9_]{0,127}")
ENV_PREFIX = "ORCH_SECRET_"
RESERVED_ENV: frozenset[str] = frozenset(
    {
        "PATH",
        "PATHEXT",
        "HOME",
        "USERPROFILE",
        "SYSTEMROOT",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "SHELL",
        "USER",
        "USERNAME",
        "LOGNAME",
        "LANG",
        "TERM",
        "VIRTUAL_ENV",
    }
)
RESERVED_ENV_PREFIXES = ("ORCH_", "BEADS_", "PYTHON", "GIT_", "LC_")
DEFAULT_SERVICE = "beads-orch"
EXTRA_HINT = 'keyring support not installed: pip install "beads-orch[keyring]"'
_provider: Callable[[], Mapping[str, object]] = lambda: {}


class SecretError(Exception):
    def __init__(self, text: str, name: str | None = None, places: str | None = None) -> None:
        super().__init__(text)
        self.name = name
        self.places = places


@dataclass(frozen=True)
class Ref:
    name: str
    env: str | None = None


def key_text(key: Key) -> str:
    return f"[{key[0]}] {key[1]}"


def env_name(name: str) -> str:
    return ENV_PREFIX + name.upper().replace("-", "_")


def parse_ref(value: object, key: Key | None) -> Ref | None:
    if value is None or isinstance(value, str):
        return None
    prefix = f"{key_text(key)}: " if key is not None else ""
    if not isinstance(value, dict):
        label = f"{key_text(key)} " if key is not None else ""
        raise SecretError(
            label + 'must be a string or { secret = "<name>" }, got ' + type(value).__name__
        )
    extra = sorted(value.keys() - {"secret", "env"})
    if extra:
        names = "', '".join(extra)[:100]
        raise SecretError(
            prefix + "a secret reference takes only 'secret' and 'env', got '" + names + "'"
        )
    name = value.get("secret")
    if not isinstance(name, str):
        raise SecretError(prefix + 'a secret reference needs secret = "<name>"')
    if not NAME_RE.fullmatch(name):
        raise SecretError(prefix + "secret name must match [a-z0-9][a-z0-9-]{0,62}")
    env = value.get("env")
    if "env" in value and (
        not isinstance(env, str)
        or not ENV_RE.fullmatch(env)
        or env in RESERVED_ENV
        or (env.startswith(RESERVED_ENV_PREFIXES) and not env.startswith(ENV_PREFIX))
    ):
        raise SecretError(
            prefix + "env must match [A-Z_][A-Z0-9_]{0,127} and must not name a variable "
            "orch or its child processes use"
        )
    return Ref(name, env)


def _table(data: Mapping[str, object], section: str) -> Mapping[str, object]:
    table = data.get(section, {})
    return table if isinstance(table, dict) else {}


def _repo_tokens(data: Mapping[str, object]) -> list[tuple[Key, object]]:
    """Each `[repos.<db>.review_requests] token` value, with its key."""
    out: list[tuple[Key, object]] = []
    for db, repo in _table(data, "repos").items():
        table = repo.get("review_requests") if isinstance(repo, dict) else None
        if isinstance(table, dict) and "token" in table:
            out.append(((f"repos.{db}.review_requests", "token"), table["token"]))
    return out


def check_tables(data: Mapping[str, object]) -> None:
    for section in ("notify", "secrets"):
        if section in data and not isinstance(data[section], dict):
            raise SecretError(f"[{section}] must be a table")
    for key in SECRET_KEYS:
        parse_ref(_table(data, key[0]).get(key[1]), key)
    for key, value in _repo_tokens(data):
        if isinstance(value, str):
            raise SecretError(
                f"{key_text(key)} must be a secret reference "
                '{ secret = "<name>" }, not a literal string'
            )
        parse_ref(value, key)
    for section in dict.fromkeys(k[0] for k in SECRET_KEYS):
        allowed = [k[1] for k in SECRET_KEYS if k[0] == section]
        for name, value in _table(data, section).items():
            if section == "notify" and name == "events":
                continue
            if name not in allowed and isinstance(value, dict):
                raise SecretError(
                    f"[{section}] {name[:64]}: only {', '.join(allowed)} accept a secret reference"
                )
    table = _table(data, "secrets")
    for name in table:
        if name != "keyring_service":
            raise SecretError(f"[secrets] {name[:64]}: unknown key (only keyring_service)")
    service = table.get("keyring_service", DEFAULT_SERVICE)
    if not isinstance(service, str) or not NAME_RE.fullmatch(service):
        raise SecretError("[secrets] keyring_service must match [a-z0-9][a-z0-9-]{0,62}")


def keyring_service(data: Mapping[str, object]) -> str:
    service = _table(data, "secrets").get("keyring_service", DEFAULT_SERVICE)
    return service if isinstance(service, str) else DEFAULT_SERVICE


def references(data: Mapping[str, object]) -> list[tuple[Key, Ref]]:
    result = []
    for key in SECRET_KEYS:
        ref = parse_ref(_table(data, key[0]).get(key[1]), key)
        if ref is not None:
            result.append((key, ref))
    for key, value in _repo_tokens(data):
        ref = parse_ref(value, key)
        if ref is not None:
            result.append((key, ref))
    return result


def resolve(value: object, key: Key | None, service: str = DEFAULT_SERVICE) -> str:
    ref = parse_ref(value, key)
    return _lookup(ref, key, service)[0] if ref is not None else str(value or "")


def source(value: object, key: Key | None, service: str = DEFAULT_SERVICE) -> str:
    ref = parse_ref(value, key)
    if ref is None:
        return "not set" if value is None else "literal"
    return _lookup(ref, key, service)[1]


def unresolved(data: Mapping[str, object], service: str) -> list[str]:
    lines = []
    pairs = [(key, _table(data, key[0]).get(key[1])) for key in SECRET_KEYS]
    pairs += _repo_tokens(data)
    for key, value in pairs:
        ref = parse_ref(value, key)
        if ref is None:
            continue
        try:
            source(value, key, service)
        except SecretError as e:
            lines.append(f"secret '{ref.name}' for {key_text(key)} does not resolve: {e.places}")
    return lines


def has_keyring() -> bool:
    return _keyring() is not None


def store(name: str, value: str, service: str) -> None:
    try:
        module = _keyring()
        if module is not None:
            module.set_password(service, name, value)
    except Exception as e:  # noqa: BLE001 -- backend messages may contain secret values
        raise SecretError(f"keyring {service}/{name} failed: {type(e).__name__}") from None
    if module is None:
        raise SecretError(EXTRA_HINT) from None


def remove(name: str, service: str) -> bool:
    try:
        module = _keyring()
        if module is not None:
            if not module.get_password(service, name):
                return False
            module.delete_password(service, name)
    except Exception as e:  # noqa: BLE001 -- backend messages may contain secret values
        raise SecretError(f"keyring {service}/{name} failed: {type(e).__name__}") from None
    if module is None:
        raise SecretError(EXTRA_HINT) from None
    return True


def child_env_drop(env: Mapping[str, str]) -> set[str]:
    names = set()
    try:
        data = _provider()
        check_tables(data)
        names = {ref.env.upper() for _, ref in references(data) if ref.env is not None}
    except Exception:  # noqa: BLE001 -- a broken provider must never prevent a child starting
        names = set()
    return {name for name in env if name.upper().startswith(ENV_PREFIX) or name.upper() in names}


def bind(provider: Callable[[], Mapping[str, object]]) -> None:
    global _provider
    _provider = provider


def _keyring() -> types.ModuleType | None:
    try:
        import keyring  # type: ignore[import-not-found,unused-ignore]
    except ImportError:
        return None
    return keyring


def _lookup(ref: Ref, key: Key | None, service: str) -> tuple[str, str]:
    var = ref.env if ref.env is not None else env_name(ref.name)
    value = os.environ.get(var)
    if value:
        return value, f"env {var}"
    places = [f"env {var} {'unset' if value is None else 'empty'}"]
    place = f"keyring {service}/{ref.name}"
    try:
        module = _keyring()
        if module is None:
            raise ImportError
        value = module.get_password(service, ref.name)
        if value:
            return value, place
        places.append(f"{place} empty")
    except ImportError:
        places.append(EXTRA_HINT)
    except Exception as e:  # noqa: BLE001 -- backend messages may contain secret values
        places.append(f"{place} failed: {type(e).__name__}")
    text = "; ".join(places)
    prefix = f"{key_text(key)}: " if key is not None else ""
    raise SecretError(
        f"{prefix}secret '{ref.name}' not found ({text})", name=ref.name, places=text
    ) from None


register_feature(
    Feature(
        "secrets",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/secrets.md, docs/adr/0035-secrets.md",
        summary="secret values are referenced from the environment or the keyring, never stored",
        default_on=True,
        tunes=("secrets.keyring_service",),
        commands=("secret",),
    ),
    module=__name__,
)
