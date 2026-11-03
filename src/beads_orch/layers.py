"""Best-effort source locations for layered TOML configuration."""

from __future__ import annotations

import copy
import importlib.metadata
import json
import os
import re
import stat
import sys
import tomllib
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from . import confkeys, schedule, secrets
from .hooks import Feature, register_feature
from .util import git, log

_SEGMENT = r"""(?:[A-Za-z0-9_-]+|"(?:\\[^\r\n]|[^"\\\r\n])*"|'[^'\r\n]*')"""
_KEY = rf"{_SEGMENT}(?:\s*\.\s*{_SEGMENT})*"
_ASSIGNMENT = re.compile(rf"(?P<key>{_KEY})\s*=\s*(?P<value>.*)", re.DOTALL)


def _statements(text: str) -> Iterator[tuple[int, str]]:
    """Split outside strings/containers, discarding comments but preserving lines."""
    parts: list[str] = []
    line = start_line = 1
    depth = 0
    quote = ""
    i = 0
    while i < len(text):
        char = text[i]
        if quote:
            if quote[0] == '"' and char == "\\" and i + 1 < len(text):
                parts.append(text[i : i + 2])
                line += text[i + 1] == "\n"
                i += 2
                continue
            if text.startswith(quote, i):
                end = i + len(quote)
                if len(quote) == 3:
                    # TOML permits one or two quote characters before the closer.
                    while end < len(text) and text[end] == quote[0]:
                        end += 1
                parts.append(text[i:end])
                i = end
                quote = ""
                continue
            if char == "\n" and len(quote) == 1:
                quote = ""  # Recover from an invalid single-line string.
        elif char == "#":
            end = text.find("\n", i)
            i = len(text) if end == -1 else end
            continue
        elif char in "\"'":
            quote = char * 3 if text.startswith(char * 3, i) else char
            parts.append(quote)
            i += len(quote)
            continue
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth = max(0, depth - 1)

        if char == "\n":
            line += 1
            if not quote and not depth:
                yield start_line, "".join(parts).strip()
                parts = []
                start_line = line
            else:
                parts.append(char)
        else:
            parts.append(char)
        i += 1
    if parts:
        yield start_line, "".join(parts).strip()


def _key_path(key: str) -> tuple[str, ...] | None:
    """Use stdlib TOML key decoding, including quoted segments and escapes."""
    if re.fullmatch(_KEY, key) is None:
        return None
    try:
        value: Any = tomllib.loads(f"{key} = 0")
    except (ValueError, RecursionError):
        return None
    path: list[str] = []
    while isinstance(value, dict):
        segment, value = next(iter(value.items()))
        path.append(segment)
    return tuple(path)


def _inline_paths(value: str, path: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    """Walk inline tables iteratively; arrays remain whole leaves."""
    if not value.startswith("{"):
        return
    try:
        parsed = tomllib.loads(f"value = {value}")["value"]
    except (ValueError, RecursionError):
        return
    pending = [(path, parsed)]
    while pending:
        prefix, table = pending.pop()
        if isinstance(table, dict):
            for key, child in table.items():
                child_path = (*prefix, key)
                yield child_path
                if isinstance(child, dict):
                    pending.append((child_path, child))


def locate(text: str) -> dict[str, int]:
    """Return 1-based assignment lines, omitting locations we cannot determine.

    This scanner is not a TOML validator. Malformed statements are ignored and
    never prevent the caller from loading configuration or reporting its errors.
    Arrays of tables have one location, at their first header, rather than
    locations for individual elements.
    """
    locations: dict[str, int] = {}
    table: tuple[str, ...] | None = ()
    arrays: set[tuple[str, ...]] = set()
    for line, statement in _statements(text):
        if statement.startswith("["):
            array = statement.startswith("[[")
            opening, closing = ("[[", "]]") if array else ("[", "]")
            table = (
                _key_path(statement[len(opening) : -len(closing)].strip())
                if statement.endswith(closing)
                else None
            )
            if table is not None and array:
                if not any(table[: len(parent)] == parent for parent in arrays):
                    locations.setdefault(".".join(table), line)
                arrays.add(table)
            continue
        if table is None or any(table[: len(parent)] == parent for parent in arrays):
            continue
        match = _ASSIGNMENT.fullmatch(statement)
        if match is None:
            continue
        key = _key_path(match["key"])
        if key is None:
            continue
        path = (*table, *key)
        locations[".".join(path)] = line
        for child in _inline_paths(match["value"], path):
            locations[".".join(child)] = line
    return locations


# --- merging (ADR-0086, Decisions 2, 3, 7) ---------------------------------

STRICT_SCOPES = frozenset({"user", "team", "repo"})
_RESERVED = "layer"
_MAX_TEXT = 120


@dataclass(frozen=True)
class Layer:
    """One parsed configuration file. A repo layer's data keys carry `repos.<db>.`."""

    scope: str
    source: str
    data: dict
    lines: dict[str, int]
    repo: str | None = None
    raw: dict | None = None  # the file's parsed data before any stripping (file layers only)
    version: tuple[int, int] | None = None  # (st_mtime_ns, st_size) from the stat before the read


class LayerError(ValueError):
    """A layer breaks a scope, catalog or lock rule."""

    def __init__(self, source: str, line: int | None, key: str, message: str) -> None:
        self.source = source
        self.line = line
        self.key = _clean(key)
        self.message = message
        super().__init__(f"{source}:{'?' if line is None else line}: {message}")


@dataclass
class Setting:
    """Provenance of one leaf: where it was set, what it replaced and what locks it."""

    scope: str
    source: str
    line: int | None
    value: Any
    overrides: list[Setting] = field(default_factory=list)
    locked_by: tuple[str, int | None] | None = None
    unset: bool = False


@dataclass
class Merged:
    data: dict
    settings: dict[str, Setting]


def _clean(text: object, limit: int = _MAX_TEXT) -> str:
    """Make file-derived text safe for a message: mask control characters, cut long text."""
    out = "".join("?" if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in str(text))
    return out if len(out) <= limit else out[:limit] + "..."


_MAX_DEPTH = 32


def _data_leaves(layer: Layer) -> Iterator[tuple[str, Any]]:
    """Scalars, arrays and arrays of tables are leaves; tables are walked iteratively."""
    stack: list[tuple[str, Iterator[tuple[Any, Any]], int]] = [
        ("", iter([(k, v) for k, v in layer.data.items() if k != _RESERVED]), 1)
    ]
    while stack:
        prefix, items, depth = stack[-1]
        for key, value in items:
            path = f"{prefix}{key}"
            if isinstance(value, dict) and not value:
                yield path, value  # an empty table: kept, never replaces anything
            elif isinstance(value, dict):
                if depth >= _MAX_DEPTH:
                    raise LayerError(
                        layer.source, layer.lines.get(path), path[:_MAX_TEXT], "nesting too deep"
                    )
                stack.append((f"{path}.", iter(list(value.items())), depth + 1))
                break
            yield path, value
        else:
            stack.pop()


def _scope_text(path: str, scope: str) -> str:
    key = confkeys.lookup(path)
    allowed = key.allowed_scopes() if key else ()
    return (
        f"{_clean(path)} may not be set in the {scope} scope "
        f"(allowed: {', '.join(allowed) or 'none'})"
    )


def _prefix_allows(path: str, scope: str) -> bool:
    """A table prefix may be locked or unset only if the scope may set every key below it."""
    parts = tuple(path.split("."))
    below = [
        k
        for k in confkeys.KEYS
        if len(parts) < len(pattern := tuple(k.path.split(".")))
        and confkeys._matches(pattern[: len(parts)], parts)
    ]
    return bool(below) and all(scope in k.allowed_scopes() for k in below)


def _may_set(path: str, scope: str) -> bool:
    if confkeys.lookup(path) is not None:
        return confkeys.allowed(path, scope)
    return confkeys.is_prefix(path) and _prefix_allows(path, scope)


def _declared(path: str) -> bool:
    return confkeys.lookup(path) is not None or confkeys.is_prefix(path)


def _layer_lists(layer: Layer) -> dict[str, list[str]]:
    """The validated `[layer]` table with keys as given in the file."""
    table = layer.data.get(_RESERVED)
    if table is None:
        return {}
    where = layer.lines.get(_RESERVED)

    def fail(key: str, text: str) -> LayerError:
        return LayerError(layer.source, layer.lines.get(key, where), key, text)

    if not isinstance(table, dict):
        raise fail(_RESERVED, "[layer] must be a table")
    out: dict[str, list[str]] = {}
    for name, value in table.items():
        key = f"{_RESERVED}.{name}"
        if name not in ("unset", "lock"):
            raise fail(key, f"unknown key {_clean(key)} (only layer.unset and layer.lock)")
        if (
            not isinstance(value, list)
            or not all(isinstance(v, str) for v in value)
            or not all(v and all(v.split(".")) for v in value)
        ):
            raise fail(key, f"{key} must be an array of dotted keys")
        if any("*" in v.split(".") for v in value):
            raise fail(key, f"{key} must not contain wildcard segments")
        out[name] = value
    return out


def _absolute(layer: Layer, key: str) -> str:
    return f"repos.{layer.repo}.{key}" if layer.repo is not None else key


def _check_scope_entry(layer: Layer, rel: str, name: str) -> None:
    """One `[layer]` unset or lock entry must be declared and settable in the layer's scope."""
    path = _absolute(layer, rel)
    line = layer.lines.get(f"{_RESERVED}.{name}")
    if not _declared(path):
        raise LayerError(layer.source, line, path, f"unknown key {_clean(path)} in layer.{name}")
    if not _may_set(path, layer.scope):
        raise LayerError(layer.source, line, path, _scope_text(path, layer.scope))


def check_layer(layer: Layer, *, strict: bool) -> None:
    """Validate one layer against the catalog; raise LayerError on the first problem."""
    for name, keys in _layer_lists(layer).items():
        for rel in keys:
            _check_scope_entry(layer, rel, name)
    own = f"repos.{layer.repo}" if layer.scope == "repo" else None
    for path, value in _data_leaves(layer):
        line = layer.lines.get(path)
        if layer.scope == "repo" and (own is None or not _under(path, own)):
            raise LayerError(
                layer.source, line, path, f"{_clean(path)} is outside this repo ({_clean(own)})"
            )
        if confkeys.lookup(path) is None:
            if isinstance(value, dict) and not value and confkeys.is_prefix(path):
                continue
            if strict:
                raise LayerError(layer.source, line, path, f"unknown key {_clean(path)}")
            continue
        if not confkeys.allowed(path, layer.scope):
            raise LayerError(layer.source, line, path, _scope_text(path, layer.scope))


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + ".")


def _set_path(data: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    node = data
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = node[part] = {}
        node = child
    node[parts[-1]] = value


def _blocked(data: dict, path: str) -> bool:
    """True when a non-table value sits at `path` or above it."""
    node: Any = data
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return not isinstance(node, dict)


def _ensure_table(data: dict, path: str) -> None:
    node = data
    for part in path.split("."):
        child = node.get(part)
        if not isinstance(child, dict):
            child = node[part] = {}
        node = child


def _drop_path(data: dict, path: str) -> None:
    parts = path.split(".")
    trail: list[tuple[dict, str]] = []
    node = data
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            return
        trail.append((node, part))
        node = child
    node.pop(parts[-1], None)
    for parent, part in reversed(trail):
        if parent[part]:
            break
        del parent[part]


def _flat(setting: Setting) -> Setting:
    return replace(setting, overrides=[])


def _violation(
    locks: dict[str, tuple[str, int | None]], layer: Layer, path: str, line: int | None, *, rm: bool
) -> None:
    for locked, (src, lline) in locks.items():
        if _under(path, locked) or _under(locked, path):
            raise LayerError(
                layer.source,
                line,
                path,
                f"{_clean(path)} may not be {'unset' if rm else 'set'}: "
                f"{_clean(locked)} is locked by {_clean(src, 240)}:"
                f"{'?' if lline is None else lline}",
            )


def merge(layers: list[Layer]) -> Merged:
    """Merge layers in the given order (ADR-0086); defaults never enter `data`."""
    data: dict = {}
    settings: dict[str, Setting] = {}
    locks: dict[str, tuple[str, int | None]] = {}
    for layer in layers:
        check_layer(layer, strict=layer.scope in STRICT_SCOPES)
        lists = _layer_lists(layer)
        unset_line = layer.lines.get(f"{_RESERVED}.unset")
        for rel in lists.get("unset", []):
            path = _absolute(layer, rel)
            _violation(locks, layer, path, unset_line, rm=True)
            gone = [k for k in settings if _under(k, path)]
            removed = [_flat(settings.pop(k)) for k in gone]
            _drop_path(data, path)
            settings[path] = Setting(
                layer.scope, layer.source, unset_line, None, removed, None, unset=True
            )
        for path, value in _data_leaves(layer):
            line = layer.lines.get(path)
            if isinstance(value, dict) and not _blocked(data, path):
                if any(_under(path, locked) for locked in locks):
                    _violation(locks, layer, path, line, rm=False)
                _ensure_table(data, path)
                continue
            _violation(locks, layer, path, line, rm=False)
            replaced = [_flat(settings.pop(k)) for k in [k for k in settings if _under(k, path)]]
            parts = path.split(".")
            for i in range(1, len(parts)):  # a scalar above a new table gives way to it
                above = ".".join(parts[:i])
                if above in settings and not settings[above].unset:
                    replaced.append(_flat(settings.pop(above)))
            if path in settings:
                replaced.insert(0, _flat(settings[path]))
            _set_path(data, path, copy.deepcopy(value))
            settings[path] = Setting(layer.scope, layer.source, line, value, replaced)
        lock_line = layer.lines.get(f"{_RESERVED}.lock")
        for rel in lists.get("lock", []):
            locks.setdefault(_absolute(layer, rel), (layer.source, lock_line))
        for locked, by in locks.items():
            for key, setting in settings.items():
                if _under(key, locked) and setting.locked_by is None:
                    setting.locked_by = by
    return Merged(data, settings)


def effective(merged: Merged, path: str) -> Setting:
    """The setting that wins for `path`; the catalog default is scope `orch`."""
    setting = merged.settings.get(path)
    if setting is not None and not setting.unset:
        return setting
    if setting is None:
        parts = path.split(".")
        for i in range(len(parts) - 1, 0, -1):
            cover = merged.settings.get(".".join(parts[:i]))
            if cover is not None and cover.unset:
                setting = cover
                break
    key = confkeys.lookup(path)
    overrides = [_flat(setting)] if setting is not None else []
    if key is not None and key.default is not confkeys.NO_DEFAULT:
        return Setting("orch", "catalog", None, copy.deepcopy(key.default), overrides)
    if setting is not None:
        return setting
    return Setting("orch", "catalog", None, None, [], None, unset=True)


# --- the pinned team layer (ADR-0086, Decision 6) ----------------------------

_REV = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_TEAM_FILE = "orch-team.toml"
_GIT_KEYS = ("path", "rev")
_PKG_KEYS = ("package", "version")


def _team_fail(source: str, key: str, message: str) -> LayerError:
    return LayerError(source, None, key, message)


def _team_text(team: dict, key: str) -> str | None:
    value = team.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise _team_fail("team", f"team.{key}", f"team.{key} must be a non-empty string")
    return value


def _team_file(team: dict) -> str:
    name = _team_text(team, "file") or _TEAM_FILE
    parts = name.replace("\\", "/").split("/")
    if name.startswith(("/", "-")) or ".." in parts or "" in parts or ":" in name:
        raise _team_fail(
            "team", "team.file", f"team.file must be a relative path without '..': {_clean(name)}"
        )
    return name


def _team_parse(source: str, text: str) -> Layer:
    try:
        data = tomllib.loads(text)
    except (ValueError, RecursionError) as exc:
        raise LayerError(source, None, "file", _clean(exc)) from exc
    layer = Layer("team", source, data, locate(text), raw=data)
    check_layer(layer, strict=True)
    return layer


def _team_git(team: dict, home: Path, file: str) -> Layer:
    rev = _team_text(team, "rev")
    path = _team_text(team, "path")
    if path is None or rev is None:
        raise _team_fail("team", "team.rev", "team.path and team.rev must be set together")
    if _REV.fullmatch(rev) is None:
        raise _team_fail(
            "team", "team.rev", f"team.rev needs a full commit id (40 or 64 hex), got {_clean(rev)}"
        )
    source = f"{path}@{rev[:12]}:{file}"
    where = home / path
    if not where.is_dir():
        raise _team_fail(source, "team.path", f"team.path {_clean(path)} is not a directory")
    try:
        done = git("show", f"{rev}:{file}", cwd=where, check=False, timeout=60, binary=True)
    except (OSError, ValueError) as exc:
        raise _team_fail(source, "team.rev", f"git failed: {_clean(exc)}") from exc
    if done.returncode != 0:
        stderr = done.stderr.decode("utf-8", "replace").strip()
        raise _team_fail(
            source,
            "team.rev",
            f"cannot read {_clean(file)} at commit {rev} in {_clean(path)} "
            f"(orch never fetches): {_clean(stderr)}",
        )
    try:
        text = done.stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _team_fail(source, "file", "not valid UTF-8") from exc
    return _team_parse(source, text)


def _team_package(team: dict, file: str) -> Layer:
    package = _team_text(team, "package")
    pin = _team_text(team, "version")
    if package is None or pin is None:
        raise _team_fail(
            "team", "team.version", "team.package and team.version must be set together"
        )
    source = f"{package}=={pin}:{file}"
    try:
        dist = importlib.metadata.distribution(package)
    except importlib.metadata.PackageNotFoundError:
        raise _team_fail(
            source, "team.package", f"team distribution {_clean(package)} is not installed"
        ) from None
    if dist.version != pin:
        raise _team_fail(
            source,
            "team.version",
            f"team distribution {_clean(package)} is pinned to {_clean(pin)} "
            f"but {_clean(dist.version)} is installed",
        )
    found = [p for p in dist.files or [] if str(p) == file or p.name == file]
    if len(found) != 1:
        raise _team_fail(
            source,
            "team.file",
            f"{'no' if not found else 'several'} file named {_clean(file)} "
            f"in {_clean(package)}=={_clean(pin)}",
        )
    try:
        text = Path(str(dist.locate_file(found[0]))).read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        raise _team_fail(source, "file", _clean(exc)) from exc
    return _team_parse(source, text)


def team_layer(team: dict, home: Path) -> Layer | None:
    """Read the pinned team file from a git commit or an installed distribution; no fetch.

    Returns None for an empty `[team]` table; raises LayerError naming the form and the pin.
    """
    if not isinstance(team, dict):
        raise _team_fail("team", "team", "[team] must be a table")
    git_form = [k for k in _GIT_KEYS if k in team]
    pkg_form = [k for k in _PKG_KEYS if k in team]
    if git_form and pkg_form:
        raise _team_fail("team", "team", "[team] sets path/rev and package/version: use one form")
    if not git_form and not pkg_form:
        if not team:
            return None
        raise _team_fail("team", "team", "[team] needs path and rev, or package and version")
    file = _team_file(team)
    return _team_git(team, home, file) if git_form else _team_package(team, file)


def _team_problems(cfg: Any) -> list[str]:
    try:
        team_layer(cfg.raw.get("team"), cfg.home)
    except LayerError as exc:
        return [str(exc)]
    return []


register_feature(
    Feature(
        "team-config",
        "0.47.0",
        ("team",),
        docs="docs/adr/0086-layered-config.md, Decision 6",
        summary="a pinned team configuration file, from a git commit or an installed package",
        applies=lambda cfg: "team" in cfg.raw,
        check=_team_problems,
    ),
    module=__name__,
)


# --- loading (ADR-0086, Decisions 1 and 8) -----------------------------------

# orch.toml tables that belong to the machine file; they stay unread there.
_MACHINE_ONLY = ("host", "schedule", "profiles")


def user_path(env: Mapping[str, str] | None = None, *, windows: bool | None = None) -> Path:
    """Locate the user file; an empty `ORCH_USER_CONFIG` counts as unset."""
    if env is None:
        env = os.environ
    if windows is None:
        windows = sys.platform == "win32"
    if override := env.get("ORCH_USER_CONFIG"):
        return Path(override)
    if windows:
        return Path(env["APPDATA"]) / "orch" / "user.toml"
    base = Path(xdg) if (xdg := env.get("XDG_CONFIG_HOME")) else Path.home() / ".config"
    return base / "orch" / "user.toml"


def read_file(path: Path, scope: str) -> Layer | None:
    """Parse one layer file; None when it is missing, LayerError when it is unusable."""
    source = str(path)
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise LayerError(source, None, "file", "expected a readable regular file")
        text = path.read_text(encoding="utf-8")
        data = tomllib.loads(text)
    except FileNotFoundError:
        return None
    except LayerError:
        raise
    except (OSError, ValueError, RecursionError) as exc:  # ValueError covers TOML and decoding
        raise LayerError(source, None, "file", _clean(exc)) from exc
    version = (info.st_mtime_ns, info.st_size)
    return Layer(scope, source, data, locate(text), raw=data, version=version)


@dataclass
class Loaded:
    """The layers of one load, their merge, and what doctor and `orch config show` report."""

    layers: list[Layer]
    merged: Merged
    stray: list[tuple[str, str]] = field(default_factory=list)  # (source, top-level table)
    states: dict[str, str] = field(default_factory=dict)  # scope -> "loaded" | "absent"
    machine_path: Path | None = None  # where the machine file is (or would be)
    fingerprint: tuple = ()  # source states seen before each read (reload comparison)

    def layer(self, scope: str) -> Layer | None:
        return next((layer for layer in self.layers if layer.scope == scope), None)

    @property
    def machine_raw(self) -> dict | None:
        """The machine file's unstripped data for schedule.py; None when the file is absent."""
        layer = self.layer("machine")
        return layer.raw if layer is not None else None

    @property
    def machine_version(self) -> tuple[int, int] | None:
        """The machine file's (mtime_ns, size) from the stat before its read."""
        layer = self.layer("machine")
        return layer.version if layer is not None else None


# --- the repo layer (ADR-0086, Decision 5) ------------------------------------

_REPO_FILE = ".orch/repo.toml"
_MAX_REPO_PATH = 200
_MAX_REASON = 400
_ignored_logged: set[tuple[str, str]] = set()


def _repo_path_problem(path: object) -> str | None:
    if not isinstance(path, str) or not path:
        return "must be a non-empty string"
    if len(path) > _MAX_REPO_PATH:
        return f"must be at most {_MAX_REPO_PATH} characters"
    if any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in path):
        return "must not contain control characters"
    parts = path.replace("\\", "/").split("/")
    if path.startswith(("/", "-")) or ".." in parts or "" in parts or ":" in path:
        return "must be a relative path inside the repo without '..'"
    return None


def _first_leaf(key: str, value: Any) -> str:
    """The dotted path of the first leaf below a top-level key, for a message."""
    path = key
    while isinstance(value, dict) and value:
        name, value = next(iter(value.items()))
        path = f"{path}.{name}"
    return path


def _repo_value_checks(data: dict) -> None:
    """The `Config.load` checks that read `repos`, run on the candidate merge."""
    from . import config

    repos, roles = data["repos"], data.get("roles", {})
    config._check_general(data.get("general", {}))
    config._check_gate_keys(data.get("general", {}), repos)
    for db, repo in repos.items():
        if isinstance(repo, dict) and "test_command" in repo:
            if not isinstance(repo["test_command"], str):
                raise config.ConfigError(
                    f"orch.toml: [repos.{db}] test_command must be a string, "
                    f"got {repo['test_command']!r}"
                )
    config._check_gate_rules(repos)
    config._check_gate_backends(repos)
    config._check_approval(repos)
    config._check_gate_target(repos, roles)
    config._check_conflict_role(repos, roles)
    config._check_test_budget(repos)
    pipelines = config._check_pipelines(repos, roles)
    system = data.get("workspace", {}).get("system_repo", "")
    config._check_candidates(data.get("candidates"), roles, repos, system, pipelines)


def _repo_tip(repo: Path, base: str) -> str:
    try:
        done = git("rev-parse", "--verify", "-q", f"{base}^{{commit}}", cwd=repo, check=False)
    except (OSError, ValueError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _repo_read(db: str, rc: Any, repo: Path, base: str, tip: str) -> tuple[str, str, str | None]:
    """(source, text, reason): the repo file at the base tip, never from a worktree."""
    problem = _repo_path_problem(rc)
    if problem is not None:
        key = f"repos.{db}.repo_config"
        raise LayerError(key, None, key, f"{key} {problem}")
    source = f"{db}@{base}:{rc}"
    if not tip:
        return source, "", f"cannot read {_clean(rc)}: no commit on base branch {_clean(base)}"
    try:
        done = git("show", f"{tip}:{rc}", cwd=repo, check=False, timeout=60, binary=True)
    except (OSError, ValueError) as exc:
        return source, "", f"git failed: {_clean(exc)}"
    if done.returncode != 0:
        return source, "", f"{_clean(rc)} is missing on base branch {_clean(base)}"
    try:
        return source, done.stdout.decode("utf-8"), None
    except UnicodeDecodeError:
        return source, "", f"{_clean(rc)} is not valid UTF-8"


def _repo_parse(db: str, source: str, text: str) -> Layer:
    try:
        data = tomllib.loads(text)
    except (ValueError, RecursionError) as exc:
        raise LayerError(source, None, "file", f"cannot parse: {_clean(exc)}") from exc
    lines = locate(text)
    body = {k: v for k, v in data.items() if k != _RESERVED}
    for key, value in body.items():
        path = f"repos.{db}.{key}"
        if confkeys.lookup(path) is None and not confkeys.is_prefix(path):
            leaf = _first_leaf(key, value)
            raise LayerError(
                source,
                lines.get(leaf),
                leaf,
                f"{_clean(leaf)} is not a repo key (the repo file may set only keys of {db})",
            )
    keyed = {
        (k if k.split(".")[0] == _RESERVED else f"repos.{db}.{k}"): n for k, n in lines.items()
    }
    top = {_RESERVED: data[_RESERVED]} if _RESERVED in data else {}
    layer = Layer("repo", source, {**top, "repos": {db: body}}, keyed, repo=db, raw=data)
    check_layer(layer, strict=True)
    return layer


def repo_layer(
    db: str,
    rc: Any,
    root: Path,
    merged: Merged,
    layers: list[Layer],
    tips: dict[str, tuple[str, str]] | None = None,
) -> tuple[Layer | None, str | None]:
    """Read repo `db`'s file from its base branch tip: (layer, None) or (None, ignore reason).

    A bad `repo_config` value raises LayerError (a workspace error); anything wrong with
    the file, its keys, a lock or the merged values ignores the file as a whole.
    """
    entry = merged.data.get("repos", {}).get(db, {})
    repo = (root / str(entry.get("path", db))).resolve()
    base = str(entry.get("base_branch", "main"))
    tip = _repo_tip(repo, base)
    if tips is not None:
        tips[db] = (base, tip)  # the tip this load read, for the reload fingerprint
    source, text, reason = _repo_read(db, rc, repo, base, tip)
    layer: Layer | None = None
    if reason is None:
        try:
            layer = _repo_parse(db, source, text)
            _repo_value_checks(merge([*layers, layer]).data)
        except LayerError as exc:
            layer, reason = None, _clean(exc.message, _MAX_REASON)
        except ValueError as exc:  # ConfigError from the existing value checks
            layer, reason = None, _clean(exc, _MAX_REASON)
    if reason is not None and (db, tip) not in _ignored_logged:
        _ignored_logged.add((db, tip))
        log(f"{db}: repo config ignored: {reason}")
    return layer, reason


def _repo_applies(cfg: Any) -> bool:
    for db, entry in cfg.repos.items():
        if not isinstance(entry, dict) or "repo_config" in entry:
            continue
        repo = (cfg.root / str(entry.get("path", db))).resolve()
        base = str(entry.get("base_branch", "main"))
        if not repo.is_dir():
            continue
        try:
            done = git("cat-file", "-e", f"{base}:{_REPO_FILE}", cwd=repo, check=False, timeout=60)
        except (OSError, ValueError):
            continue
        if done.returncode == 0:
            return True
    return False


register_feature(
    Feature(
        "repo-config",
        "0.47.0",
        ("repos.*.repo_config",),
        docs="docs/adr/0086-layered-config.md, Decision 5",
        summary="an opt-in repository configuration file read from the base branch",
        applies=_repo_applies,
        configured=lambda cfg: any(
            isinstance(entry, dict) and "repo_config" in entry for entry in cfg.repos.values()
        ),
    ),
    module=__name__,
)


def _known_tables() -> frozenset[str]:
    return frozenset(key.path.split(".")[0] for key in confkeys.KEYS)


def _without(layer: Layer, drop: list[str]) -> Layer:
    return replace(layer, data={k: v for k, v in layer.data.items() if k not in drop})


def load_layers(orch_toml: Path, env: Mapping[str, str] | None = None) -> Loaded:
    """Build the orch, team, user, machine and workspace layers and merge them."""
    own = _file_state(orch_toml)  # stat before the read: a change in between reloads again
    text = orch_toml.read_text(encoding="utf-8")
    workspace = Layer("workspace", str(orch_toml), tomllib.loads(text), locate(text))
    team_state = _team_package_state(workspace.data.get("team"))
    layers = [Layer("orch", "catalog", {}, {})]
    raw_team = workspace.data.get("team")
    team = team_layer(raw_team, orch_toml.parent) if raw_team is not None else None
    if team is not None:
        layers.append(team)
    stray: list[tuple[str, str]] = []
    states = {"orch": "loaded", "team": "absent" if team is None else "loaded"}
    try:
        paths = {"user": user_path(env), "machine": schedule.settings_path(env)}
    except KeyError as exc:  # Windows without APPDATA
        name = str(exc.args[0])
        raise LayerError("environment", None, name, f"{name} is not set") from None
    seen = {scope: _file_state(path) for scope, path in paths.items()}
    found = {scope: read_file(path, scope) for scope, path in paths.items()}
    for scope, layer in found.items():
        states[scope] = "absent" if layer is None else "loaded"
        if layer is None:
            continue
        if scope == "machine":
            known = _known_tables()
            odd = [k for k in layer.data if k not in known]
            stray.extend((layer.source, k) for k in odd)
            layer = _without(layer, odd)
        layers.append(layer)
    odd = [k for k in _MACHINE_ONLY if k in workspace.data]
    stray.extend((workspace.source, k) for k in odd)
    states["workspace"] = "loaded"
    layers.append(_without(workspace, odd))
    merged = merge(layers)
    root = (orch_toml.parent / merged.data["workspace"].get("root", "..")).resolve()
    tips: dict[str, tuple[str, str]] = {}
    for db, entry in merged.data.get("repos", {}).items():
        if not isinstance(entry, dict) or "repo_config" not in entry:
            continue
        layer, reason = repo_layer(db, entry["repo_config"], root, merged, layers, tips)
        states[f"repo.{db}"] = "loaded" if reason is None else f"ignored: {reason}"
        if layer is not None:
            layers.append(layer)
            merged = merge(layers)
    seen_print: tuple[tuple, ...] = (own, seen["user"], seen["machine"], team_state)
    seen_print += tuple(("repo", db, *tips[db]) for db in sorted(tips))
    return Loaded(
        layers, merged, stray, states, machine_path=paths["machine"], fingerprint=seen_print
    )


# --- reload fingerprint (ADR-0086, Decision 9) -------------------------------

_MISSING = ("missing",)
_UNREADABLE = ("unreadable",)


def _file_state(path: Path) -> tuple:
    """(path, mtime_ns, size); a missing and an unreadable file get distinct stable markers."""
    try:
        info = path.stat()
    except FileNotFoundError:
        return (str(path), *_MISSING)
    except OSError:
        return (str(path), *_UNREADABLE)
    return (str(path), info.st_mtime_ns, info.st_size)


def _team_package_state(team: Any) -> tuple:
    """The installed team file's state for the package form; the pin is in orch.toml."""
    if not isinstance(team, dict) or "package" not in team:
        return ()
    try:
        file = _team_file(team)
        dist = importlib.metadata.distribution(str(team["package"]))
        found = [p for p in dist.files or [] if str(p) == file or p.name == file]
        if len(found) != 1:
            return ("team-package", *_MISSING)
        return ("team-package", _file_state(Path(str(dist.locate_file(found[0])))))
    except (importlib.metadata.PackageNotFoundError, LayerError, OSError, ValueError):
        return ("team-package", *_UNREADABLE)


def fingerprint(cfg: Any) -> tuple:
    """What a reload must compare: every source file and each repo-config base tip.

    Only reads (`stat`, `git rev-parse`); never fetches.
    """
    parts: list[tuple] = [
        _file_state(cfg.path),
        _file_state(user_path()),
        _file_state(schedule.settings_path()),
        _team_package_state(cfg.raw.get("team")),
    ]
    for db, entry in sorted(cfg.repos.items()):
        if not isinstance(entry, dict) or "repo_config" not in entry:
            continue
        repo = (cfg.root / str(entry.get("path", db))).resolve()
        base = str(entry.get("base_branch", "main"))
        parts.append(("repo", db, base, _repo_tip(repo, base)))
    return tuple(parts)


# --- `orch config show` records (ADR-0086, Decision 10) -----------------------

_MISSING_VALUE = object()


@dataclass
class Selection:
    """What `orch config show` was asked for."""

    repo: str | None = None
    role: str | None = None
    path: str | None = None
    ticket: str | None = None
    paths: list[str] = field(default_factory=list)
    key: str | None = None
    diff: bool = False


@dataclass
class KeyRecord:
    """One effective key with its provenance; a secret key never carries its value."""

    key: str
    value: Any
    secret: dict | None
    scope: str
    source: str
    line: int | None
    default: Any
    allowed: list[str]
    overrides: list[dict]
    locked_by: dict | None


def _mask(text: object) -> str:
    """Mask control characters of file-derived text (like `orch prompts show`)."""
    return "".join(
        "?" if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in str(text)
    )


def _mask_value(value: Any) -> Any:
    if isinstance(value, str):
        return _mask(value)
    if isinstance(value, list):
        return [_mask_value(v) for v in value]
    if isinstance(value, dict):
        return {_mask(k): _mask_value(v) for k, v in value.items()}
    return value


def _get(data: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            return _MISSING_VALUE
        data = data[part]
    return data


def _expand(parts: list[str], data: dict, prefix: tuple[str, ...] = ()) -> Iterator[str]:
    """Concrete paths of a catalog pattern; `*` stands for the configured names."""
    if not parts:
        yield ".".join(prefix)
        return
    head, rest = parts[0], parts[1:]
    if head != "*":
        yield from _expand(rest, data, (*prefix, head))
        return
    node = _get(data, ".".join(prefix)) if prefix else data
    if isinstance(node, dict):
        for name in list(node):
            yield from _expand(rest, data, (*prefix, str(name)))


def _leaf_paths(data: dict, path: str) -> Iterator[str]:
    node = _get(data, path)
    known = confkeys.lookup(path)
    if isinstance(node, dict) and node and not (known is not None and known.secret):
        for name in list(node):
            yield from _leaf_paths(data, f"{path}.{name}")
    else:
        yield path


def _secret_info(value: Any, path: str, service: str) -> dict:
    key = tuple(path.split(".", 1)) if path.count(".") == 1 else None
    try:
        text = secrets.source(value, key, service)  # type: ignore[arg-type]
    except secrets.SecretError:
        try:
            ref = secrets.parse_ref(value, key)  # type: ignore[arg-type]
        except secrets.SecretError:
            return {"source": "invalid", "resolves": False}
        if ref is None:
            return {"source": "invalid", "resolves": False}
        var = ref.env if ref.env is not None else secrets.env_name(ref.name)
        return {"source": f"env {var}", "resolves": False}
    return {"source": "plain" if text == "literal" else text, "resolves": text != "not set"}


def _plain(setting: Setting) -> dict:
    return {"scope": setting.scope, "source": setting.source, "line": setting.line}


def _role_tools(data: dict, role: str) -> set[str]:
    rc = _get(data, f"roles.{role}")
    if not isinstance(rc, dict):
        return set()
    tools = rc.get("tools")
    names = tools if isinstance(tools, list) else [rc.get("tool")]
    return {str(n) for n in names if isinstance(n, str)}


def _selected(path: str, sel: Selection, data: dict) -> bool:
    parts = path.split(".")
    if sel.key is not None and path != sel.key and not path.startswith(sel.key + "."):
        return False
    if sel.repo is not None and parts[0] == "repos" and len(parts) > 1 and parts[1] != sel.repo:
        return False
    if sel.role is not None and len(parts) > 1:
        if parts[0] == "roles" and parts[1] != sel.role:
            return False
        if parts[0] == "tools" and parts[1] not in _role_tools(data, sel.role):
            return False
    return True


def records(cfg: Any, selection: Selection) -> list[KeyRecord]:
    """The effective keys in catalog order, filtered by the selection."""
    merged: Merged = cfg.layers.merged
    data = merged.data
    service = secrets.keyring_service(data)
    out: list[KeyRecord] = []
    seen: set[str] = set()
    for decl in confkeys.KEYS:
        for concrete in _expand(decl.path.split("."), data):
            for path in _leaf_paths(data, concrete):
                if path in seen or not _selected(path, selection, data):
                    continue
                seen.add(path)
                known = confkeys.lookup(path) or decl
                node = _get(data, path)
                if known.secret and isinstance(node, dict) and node:
                    # a reference table: its first member carries the provenance
                    first = next(iter(k for k in merged.settings if _under(k, path)), path)
                    setting = replace(effective(merged, first), value=copy.deepcopy(node))
                else:
                    setting = effective(merged, path)
                if setting.unset:
                    continue
                has_default = known.default is not confkeys.NO_DEFAULT and not known.secret
                default = copy.deepcopy(known.default) if has_default else None
                if selection.diff and has_default and setting.value == known.default:
                    continue
                locked = None
                if setting.locked_by is not None:
                    locked = {"source": setting.locked_by[0], "line": setting.locked_by[1]}
                if known.secret:
                    secret = _secret_info(setting.value, path, service)
                    value = None
                    overrides = [_plain(o) for o in setting.overrides]
                else:
                    secret = None
                    value = copy.deepcopy(setting.value)
                    overrides = [
                        {**_plain(o), "value": copy.deepcopy(o.value)} for o in setting.overrides
                    ]
                out.append(
                    KeyRecord(
                        path,
                        value,
                        secret,
                        setting.scope,
                        setting.source,
                        setting.line,
                        default,
                        list(known.allowed_scopes()),
                        overrides,
                        locked,
                    )
                )
    return out


def components(cfg: Any, repo: str | None, paths: list[str]) -> list[dict]:
    """Per gate stage: the gate rules the paths match and the command a change touching only
    them runs (the existing rule selection)."""
    from . import gitops

    if repo is None or not paths:
        return []
    merged: Merged = cfg.layers.merged
    rules = _get(merged.data, f"repos.{repo}.gate_rules")
    if not isinstance(rules, list):
        return []
    setting = effective(merged, f"repos.{repo}.gate_rules")
    out = []
    for stage in gitops.GATE_STAGES:
        eligible = [r for r in rules if stage in r.get("stages", gitops.GATE_STAGES)]
        if not eligible:
            continue
        hit = [
            {
                "name": r["name"],
                "paths": list(r["paths"]),
                "source": setting.source,
                "line": setting.line,
            }
            for r in eligible
            if any(gitops.glob_match(g, p) for g in r["paths"] for p in paths)
        ]
        choice = gitops.choose_rules(rules, stage, tuple(paths))
        out.append(
            {
                "stage": stage,
                "rules": hit,
                "command": choice.command or None,
                "reason": choice.reason or None,
            }
        )
    return out


def scope_lines(cfg: Any) -> list[dict]:
    """One entry per scope: its source and whether it was loaded, absent or ignored."""
    loaded: Loaded = cfg.layers
    out = []
    for scope, state in loaded.states.items():
        name, _, db = scope.partition(".")
        layer = next(
            (lay for lay in loaded.layers if lay.scope == name and (not db or lay.repo == db)),
            None,
        )
        if layer is not None:
            source = layer.source
        elif scope == "machine" and loaded.machine_path is not None:
            source = str(loaded.machine_path)
        elif scope == "orch":
            source = "catalog"
        elif db:
            source = f"repo {db}:{_REPO_FILE}"
        else:
            source = ""
        word, _, reason = state.partition(": ")
        out.append({"scope": scope, "source": source, "state": word, "reason": reason or None})
    return out


def _where(scope: str, source: str, line: int | None) -> str:
    if scope == "orch":
        return "orch default"
    return f"{scope} {source}" + ("" if line is None else f":{line}")


def _key_line(rec: KeyRecord) -> str:
    if rec.secret is not None:
        state = "resolves" if rec.secret["resolves"] else "does not resolve"
        value = f"<secret {rec.secret['source']}, {state}>"
    else:
        value = json.dumps(_mask_value(rec.value), ensure_ascii=False)
    cols = [f"{rec.key} = {value}", _where(rec.scope, rec.source, rec.line)]
    if rec.overrides:
        cols.append(
            "overrides "
            + "; ".join(_where(o["scope"], o["source"], o["line"]) for o in rec.overrides)
        )
    if rec.locked_by is not None:
        line = rec.locked_by["line"]
        cols.append(f"locked by {rec.locked_by['source']}" + ("" if line is None else f":{line}"))
    return _mask("   ".join(cols))


def render_text(recs: list[KeyRecord], scopes: list[dict], comps: list[dict]) -> str:
    lines = [_key_line(r) for r in recs]
    for comp in comps:
        names = ", ".join(r["name"] for r in comp["rules"]) or "none"
        command = comp["command"] if comp["command"] else f"not chosen ({comp['reason']})"
        lines.append(_mask(f"component gate {comp['stage']}: rules {names}; command {command}"))
    for sc in scopes:
        state = sc["state"] + (f": {sc['reason']}" if sc["reason"] else "")
        lines.append(_mask(f"scope {sc['scope']}   {sc['source']}   {state}"))
    return "\n".join(lines) + "\n"


def render_json(
    selection: Selection, recs: list[KeyRecord], scopes: list[dict], comps: list[dict]
) -> dict:
    return {
        "v": 1,
        "selection": {
            "repo": selection.repo,
            "role": selection.role,
            "path": selection.path,
            "ticket": selection.ticket,
            "paths": list(selection.paths),
        },
        "scopes": scopes,
        "keys": [asdict(r) for r in recs],
        "components": comps,
    }
