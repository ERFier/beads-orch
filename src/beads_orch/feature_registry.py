"""The feature registry: descriptors of user configurable features (ADR-0065, ADR-0095).

A leaf module on purpose: it imports no other beads_orch module at runtime, so any module,
including `secrets`, which `util` and `config` import, can register a feature without an import
cycle. `hooks` re-exports every name; existing callers keep using `hooks.Feature` and so on.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Config

FEATURE_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
FEATURE_SINCE_RE = re.compile(r"^\d{1,4}\.\d{1,4}(\.\d{1,6})?$")
FEATURE_KEY_RE = re.compile(r"^(?:[A-Za-z0-9_-]+|\*)(?:\.(?:[A-Za-z0-9_-]+|\*)){0,5}$")
FEATURE_COMMAND_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
FEATURE_PROMPT_RE = re.compile(r"^[a-z0-9-]{1,40}\.md$")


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
