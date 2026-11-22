"""Extension points: ticket kinds, agent strategies and event hooks, plus plugin loading.

A plugin is a Python module or file listed in orch.toml under [plugins]. It
registers behaviour with the decorators below; see docs/extending.md.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
import sys
import threading
from collections.abc import Callable, Collection, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.units import UnitKind
from .config import C
from .feature_registry import (  # noqa: F401
    _FEATURE_MODULES,
    FEATURE_COMMAND_RE,
    FEATURE_KEY_RE,
    FEATURE_NAME_RE,
    FEATURE_PROMPT_RE,
    FEATURE_SINCE_RE,
    FEATURES,
    Feature,
    register_feature,
)
from .util import log

if TYPE_CHECKING:
    from ..core.events import Event

KINDS: dict[str, Callable] = {}
#: name -> instance of a `strategies.Strategy` subclass; typed at the use sites (platform may
#: not import the adapter that defines the class, ADR-0168 Decision 2).
STRATEGIES: dict[str, Any] = {}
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

BUILTIN_FEATURE_MODULES: tuple[str, ...] = (
    "beads_orch.app.candidates",
    "beads_orch.adapters.notify",
    "beads_orch.adapters.containers",
    "beads_orch.app.kinds.common",
    "beads_orch.app.agents",
    "beads_orch.app.pipeline.propose",
    "beads_orch.app.propagation",
    "beads_orch.app.debt",
    "beads_orch.app.sizedebt",
    "beads_orch.app.reqs",
    "beads_orch.app.basegate",
    "beads_orch.app.boundarydebt",
    "beads_orch.app.pathdebt",
    "beads_orch.app.reviewreq",
    "beads_orch.app.approval",
    "beads_orch.platform.layers",
    "beads_orch.adapters.gatebackends",
    "beads_orch.app.gitops",
    "beads_orch.app.pool",
    "beads_orch.platform.schedule",
    "beads_orch.app.loop.common",
    "beads_orch.app.flakydebt",
    "beads_orch.store.decisions",
    "beads_orch.store.state",
    "beads_orch.platform.journal",
    "beads_orch.app.graph",
    "beads_orch.app.ticketflow",
    "beads_orch.app.doctor",
    "beads_orch.adapters.beads.bd",
    "beads_orch.app.admission",
    "beads_orch.app.archreview",
    "beads_orch.platform.secrets",
    "beads_orch.platform.hooks",
)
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


def plugin_hooks(event: Event) -> None:
    """Event-bus subscriber `plugin-hooks`: map domain events to the plugin hooks (REQ-584).

    The `merged` hook runs for ticket and change merges only; a release run's merge calls no hook.
    """
    name = getattr(event, "NAME", "")
    if name == "UnitMerged" and event.unit.kind in (UnitKind.TICKET, UnitKind.CHANGE):
        emit(
            "merged",
            db=event.unit.db,
            ticket=dict(event.row),
            branch=getattr(event, "source", ""),
        )
    elif name == "UnitClosed" and getattr(event, "outcome", "") == "unchanged":
        emit(
            "closed_unchanged",
            db=event.unit.db,
            ticket=dict(event.row),
            target=getattr(event, "target", ""),
        )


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
            print(f"orch: {e}", file=sys.stderr)
            raise SystemExit(2) from None


register_feature(
    Feature(
        "plugins",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/prompts-and-plugins.md, docs/extending.md",
        summary="Python plugins add hooks, channels and other extension points",
        default_on=True,
        tunes=("plugins",),
    ),
    module=__name__,
)
