"""Extension points: ticket kinds, agent strategies and event hooks, plus plugin loading.

A plugin is a Python module or file listed in orch.toml under [plugins]. It
registers behaviour with the decorators below; see docs/extending.md.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
import threading
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .config import C, Config
from .util import log

if TYPE_CHECKING:
    from .strategies import Strategy

KINDS: dict[str, Callable] = {}
STRATEGIES: dict[str, Strategy] = {}
HOOKS: dict[str, list[Callable]] = {}
STEP_KINDS: dict[str, Callable] = {}
BUILTIN_STEP_KINDS = frozenset(
    {
        "close-candidates",
        "release",
        "follow-up",
        "restart-self",
        "propose",
        "approve-proposal",
        "plan",
        "command:",
        "human:",
    }
)


def step_kind_key(step: str, kinds: Collection[str]) -> str | None:
    """The key of `kinds` that serves `step`: the step itself or its `name:` prefix."""
    if step in kinds:
        return step
    if ":" in step:
        prefix = step.split(":", 1)[0] + ":"
        if prefix in kinds:
            return prefix
    return None


GATE_BACKENDS: dict[str, type] = {}
BUILTIN_GATE_BACKENDS = frozenset({"shell"})
GATE_BACKEND_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
REVIEW_PROVIDERS: dict[str, type] = {}
BUILTIN_REVIEW_PROVIDERS = frozenset({"github", "gitlab"})
REVIEW_PROVIDER_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
CHANNELS: dict[str, Callable[[Any], object]] = {}
BUILTIN_CHANNELS = frozenset({"ntfy", "hook"})
CHANNEL_NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
STEP_KIND_RE = re.compile(r"[a-z][a-z0-9-]{0,39}:?")
FEATURE_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
FEATURE_SINCE_RE = re.compile(r"^\d{1,4}\.\d{1,4}(\.\d{1,6})?$")
FEATURE_KEY_RE = re.compile(r"^(?:[A-Za-z0-9_-]+|\*)(?:\.(?:[A-Za-z0-9_-]+|\*)){0,5}$")


@dataclass(frozen=True)
class Feature:
    name: str
    since: str
    keys: tuple[str, ...]
    docs: str
    summary: str
    applies: Callable[[Config], bool] | None = None
    configured: Callable[[Config], bool] | None = None
    check: Callable[[Config], list[str]] | None = None
    default_on: bool = False
    tunes: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    prompts: tuple[str, ...] = ()


FEATURES: list[Feature] = []
_FEATURE_MODULES: dict[str, str] = {}
BUILTIN_FEATURE_MODULES: tuple[str, ...] = (
    "beads_orch.candidates",
    "beads_orch.notify",
    "beads_orch.containers",
    "beads_orch.kinds",
    "beads_orch.agents",
    "beads_orch.pipeline",
    "beads_orch.reviewreq",
    "beads_orch.approval",
    "beads_orch.layers",
    "beads_orch.gatebackends",
    "beads_orch.gitops",
    "beads_orch.pool",
    "beads_orch.schedule",
    "beads_orch.loop",
    "beads_orch.decisions",
    "beads_orch.state",
    "beads_orch.journal",
    "beads_orch.graph",
    "beads_orch.doctor",
)
FEATURE_COMMAND_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
FEATURE_PROMPT_RE = re.compile(r"^[a-z0-9-]{1,40}\.md$")
EVENTS = {
    "merged",
    "answered",
    "needs_human",
    "delegated",
    "notify",
    "ticket_done",
    "closed_unchanged",
    "gate_flaky",
    "provider_paused",
    "provider_resumed",
}
_loaded = False


def register_feature(feature: Feature, *, module: str | None = None) -> Feature:
    """Register a descriptor for a user configurable feature."""
    name = feature.name
    if not isinstance(name, str) or not FEATURE_NAME_RE.fullmatch(name):
        raise ValueError(f"feature {name!r}: name does not match {FEATURE_NAME_RE.pattern}")
    if not isinstance(feature.since, str) or not FEATURE_SINCE_RE.fullmatch(feature.since):
        raise ValueError(f"feature {name!r}: since does not match {FEATURE_SINCE_RE.pattern}")
    default_on = feature.default_on
    if not isinstance(default_on, bool):
        raise ValueError(f"feature {name!r}: default_on must be a bool")
    low = 0 if default_on else 1
    if (
        not isinstance(feature.keys, tuple)
        or not low <= len(feature.keys) <= 8
        or any(
            not isinstance(key, str) or not FEATURE_KEY_RE.fullmatch(key) for key in feature.keys
        )
    ):
        raise ValueError(f"feature {name!r}: keys must be a tuple of {low}..8 valid paths")
    for field, limit, pattern in (
        ("tunes", 16, FEATURE_KEY_RE),
        ("commands", 8, FEATURE_COMMAND_RE),
        ("prompts", 8, FEATURE_PROMPT_RE),
    ):
        items = getattr(feature, field)
        if (
            not isinstance(items, tuple)
            or len(items) > limit
            or any(not isinstance(item, str) or not pattern.fullmatch(item) for item in items)
        ):
            raise ValueError(
                f"feature {name!r}: {field} must be a tuple of 0..{limit} names "
                f"matching {pattern.pattern}"
            )
    for field in ("docs", "summary"):
        value = getattr(feature, field)
        if not isinstance(value, str) or not 1 <= len(value) <= 200 or not value.isprintable():
            raise ValueError(f"feature {name!r}: {field} must be 1..200 printable characters")
    for field in ("applies", "configured", "check"):
        value = getattr(feature, field)
        if value is not None and not callable(value):
            raise ValueError(f"feature {name!r}: {field} must be callable or None")
    if any(existing.name == name for existing in FEATURES):
        raise ValueError(f"feature {name!r} is already registered")
    FEATURES.append(feature)
    if module is not None:
        _FEATURE_MODULES[name] = module
    return feature


def builtin_features() -> list[Feature]:
    """Return the built-in features, importing their modules but never loading plugins."""
    for module in BUILTIN_FEATURE_MODULES:
        importlib.import_module(module)
    wanted = set(BUILTIN_FEATURE_MODULES)
    return [f for f in FEATURES if _FEATURE_MODULES.get(f.name) in wanted]


def _path_covers(pattern: str, path: str) -> bool:
    """Return whether pattern equals path or is a dot-boundary prefix of it; * is one segment."""
    left, right = pattern.split("."), path.split(".")
    if len(left) > len(right):
        return False
    return all(a == b or a == "*" or b == "*" for a, b in zip(left, right, strict=False))


def features_of_key(path: str, features: Iterable[Feature]) -> list[Feature]:
    """Return the features whose keys or tunes cover the dotted path."""
    return [f for f in features if any(_path_covers(p, path) for p in (*f.keys, *f.tunes))]


def features() -> list[Feature]:
    """Return a copy of the feature registry."""
    return list(FEATURES)


def has_key(raw: dict, path: str) -> bool:
    """Return whether a dotted TOML path reaches any value in raw."""
    values: list[object] = [raw]
    for part in path.split("."):
        next_values: list[object] = []
        for value in values:
            if not isinstance(value, dict):
                continue
            if part == "*":
                next_values.extend(value.values())
            elif part in value:
                next_values.append(value[part])
        values = next_values
        if not values:
            return False
    return bool(values)


def kind(name: str):
    """Register a processor for roles with `kind = "<name>"`.

    The processor is called as fn(db, issue, role, role_config, state).
    """

    def deco(fn):
        KINDS[name] = fn
        return fn

    return deco


def step_kind(name: str, *, builtin: bool = False):
    """Register a pipeline step kind; a name ending in ":" is a prefix kind.

    Built-in names are reserved for pipeline.py (`builtin=True`); a second plugin
    registration of the same name replaces the first.
    """
    if not STEP_KIND_RE.fullmatch(name):
        raise ValueError(f"bad step kind name {name!r}")
    if name in BUILTIN_STEP_KINDS and not builtin:
        raise ValueError(f"step kind {name} is built in")

    def deco(fn):
        if name in STEP_KINDS and not builtin:
            log(f"pipeline: step kind {name} replaced")
        STEP_KINDS[name] = fn
        return fn

    return deco


def channel(name: str, *, builtin: bool = False):
    """Register a notification channel: `fn(notification) -> bool` (True when it sent).

    `ntfy` and `hook` are reserved for notify.py (`builtin=True`); a second plugin
    registration of the same name replaces the first.
    """
    if not CHANNEL_NAME_RE.fullmatch(name):
        raise ValueError(f"bad channel name {name!r}")
    if name in BUILTIN_CHANNELS and not builtin:
        raise ValueError(f"channel {name} is built in")

    def deco(fn):
        if name in CHANNELS and not builtin:
            log(f"notify: channel {name} replaced")
        CHANNELS[name] = fn
        return fn

    return deco


def gate_backend(name: str, *, builtin: bool = False):
    """Register a backend class; shell is reserved for gatebackends.py.

    A second plugin registration of the same name replaces the first.
    """
    if not GATE_BACKEND_RE.fullmatch(name):
        raise ValueError(f"bad gate backend name {name!r}")
    if name in BUILTIN_GATE_BACKENDS and not builtin:
        raise ValueError(f"gate backend {name} is built in")

    def deco(cls):
        if name in GATE_BACKENDS and not builtin:
            log(f"gate: backend {name} replaced")
        GATE_BACKENDS[name] = cls
        return cls

    return deco


def review_provider(name: str, *, builtin: bool = False):
    """Register a review provider class; github and gitlab are reserved for reviewreq.py.

    A second plugin registration of the same name replaces the first.
    """
    if not REVIEW_PROVIDER_RE.fullmatch(name):
        raise ValueError(f"bad review provider name {name!r}")
    if name in BUILTIN_REVIEW_PROVIDERS and not builtin:
        raise ValueError(f"review provider {name} is built in")

    def deco(cls):
        if name in REVIEW_PROVIDERS and not builtin:
            log(f"review: provider {name} replaced")
        REVIEW_PROVIDERS[name] = cls
        return cls

    return deco


def strategy(name: str):
    """Register a Strategy subclass under name; a second registration replaces the first."""

    def deco(cls):
        STRATEGIES[name] = cls()
        return cls

    return deco


def on(event: str):
    """Register a hook. Events and their keyword arguments are listed in docs/extending.md."""
    if event not in EVENTS:
        raise ValueError(f"unknown event {event!r}; known: {sorted(EVENTS)}")

    def deco(fn):
        HOOKS.setdefault(event, []).append(fn)
        return fn

    return deco


_emit_lock = threading.RLock()


def emit(event: str, **kw) -> list:
    """Call all hooks of an event. A failing hook is logged and never stops the dispatcher."""
    results = []
    with _emit_lock:  # plugins see one event at a time; re-entrant for a hook that emits
        for fn in HOOKS.get(event, []):
            try:
                results.append(fn(**kw))
            except Exception as e:  # noqa: BLE001 - plugins must not break the loop
                log(f"hook {fn.__name__} for {event} failed: {e!r}")
    return results


def load_plugins() -> None:
    """Import the modules and files from [plugins] once per process."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    for name in C.plugins.get("modules", []):
        importlib.import_module(name)
        log(f"plugin module {name} loaded")
    for f in C.plugins.get("files", []):
        path = (C.home / f).resolve()
        spec = importlib.util.spec_from_file_location(f"orch_plugin_{Path(f).stem}", path)
        if not spec or not spec.loader:
            raise SystemExit(f"cannot load plugin file {path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        log(f"plugin file {f} loaded")
    if C.plugins:
        # Providers registered by plugins exist only now (REQ-460).
        from . import config as _config

        try:
            _config._check_review_providers(C)
        except _config.ConfigError as e:
            raise SystemExit(f"orch: {e}") from None
