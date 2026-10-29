"""Extension points: ticket kinds, agent strategies and event hooks, plus plugin loading.

A plugin is a Python module or file listed in orch.toml under [plugins]. It
registers behaviour with the decorators below; see docs/extending.md.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from .config import C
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
STEP_KIND_RE = re.compile(r"[a-z][a-z0-9-]{0,39}:?")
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
