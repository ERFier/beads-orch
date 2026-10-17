"""orch doctor's check registry and checks (ADR-0023)."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import NamedTuple

from .config import Config, all_dbs, role_tools

STATUSES = ("ok", "warn", "fail")
SCOPES = ("host", "repo", "tool")
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_FLAGS = (None, "gate", "live")
_INVALID = "check returned an invalid result"


class Result(NamedTuple):
    status: str  # "ok" | "warn" | "fail"
    message: str
    hint: str = ""  # shown for warn and fail only


@dataclass(frozen=True)
class Context:
    cfg: Config | None  # None when the configuration did not load
    config_error: str | None  # the reason, for the `config` check
    repos: tuple[str, ...]  # all_dbs() order; () without config
    tools: tuple[str, ...]  # tools referenced by a role, first reference first; () without config
    deep: bool = False  # --gate
    live: bool = False  # --live
    item: str | None = None  # the current repo db or tool name; None for host checks


@dataclass(frozen=True)
class Check:
    name: str  # NAME_RE
    scope: str  # SCOPES
    fn: Callable[[Context], list[Result]]
    needs_config: bool = True  # skipped when ctx.cfg is None
    flag: str | None = None  # None, "gate" or "live": runs only with that flag
    doc: str = ""  # one line for --list


class Line(NamedTuple):
    check: str  # the check name
    label: str  # name (host) or "name:item" (repo, tool)
    status: str
    message: str
    hint: str


_REGISTRY: list[Check] = []


def register(check: Check) -> Check:
    if not isinstance(check.name, str) or not NAME_RE.match(check.name):
        raise ValueError(f"doctor check name {check.name!r} does not match {NAME_RE.pattern}")
    if check.scope not in SCOPES:
        raise ValueError(f"doctor check '{check.name}' has unknown scope {check.scope!r}")
    if check.flag not in _FLAGS:
        raise ValueError(f"doctor check '{check.name}' has unknown flag {check.flag!r}")
    if any(c.name == check.name for c in _REGISTRY):
        raise ValueError(f"doctor check '{check.name}' is already registered")
    _REGISTRY.append(check)
    return check


def checks() -> list[Check]:
    return list(_REGISTRY)


def make_context(cfg: Config | None, error: str | None = None) -> Context:
    if cfg is None:
        return Context(cfg=None, config_error=error, repos=(), tools=())
    tools: list[str] = []
    for rc in cfg.roles.values():
        for tool in role_tools(rc):
            if tool not in tools:
                tools.append(tool)
    return Context(cfg=cfg, config_error=error, repos=tuple(all_dbs()), tools=tuple(tools))


def _clean(text: str, n: int) -> str:
    """Replace every non-printable character with `?`, then cut to `n` characters."""
    return "".join(ch if ch.isprintable() else "?" for ch in text)[:n]


def _line(check: Check, item: str | None, status: str, message: str, hint: str) -> Line:
    label = check.name if item is None else f"{check.name}:{_clean(item, 100)}"
    return Line(check.name, label, status, _clean(message, 300), _clean(hint, 200))


def _valid(value: object) -> bool:
    return (
        isinstance(value, Result)
        and value.status in STATUSES
        and isinstance(value.message, str)
        and isinstance(value.hint, str)
    )


def _call(check: Check, ctx: Context, item: str | None) -> list[Line]:
    try:
        results = check.fn(dataclasses.replace(ctx, item=item))
    except Exception as e:  # noqa: BLE001 - a check must never stop the others
        return [_line(check, item, "fail", f"check raised {type(e).__name__}: {e}", "")]
    if not isinstance(results, list):
        return [_line(check, item, "fail", _INVALID, "")]
    return [
        _line(check, item, r.status, r.message, r.hint)
        if _valid(r)
        else _line(check, item, "fail", _INVALID, "")
        for r in results
    ]


def run(
    ctx: Context,
    only: Collection[str] | None = None,
    deep: bool = False,
    live: bool = False,
    report: Callable[[Line], None] | None = None,
) -> list[Line]:
    if only is not None:
        known = {c.name for c in _REGISTRY}
        for name in only:
            if name not in known:
                raise KeyError(name)
    ctx = dataclasses.replace(ctx, deep=deep, live=live)
    flags = {"gate": deep, "live": live}
    lines: list[Line] = []
    for check in checks():
        if only is not None and check.name not in only:
            continue
        if check.flag is not None and not flags[check.flag]:
            continue
        if check.needs_config and ctx.cfg is None:
            continue
        if check.scope == "host":
            items: tuple[str | None, ...] = (None,)
        elif check.scope == "repo":
            items = ctx.repos
        else:
            items = ctx.tools
        for item in items:
            for line in _call(check, ctx, item):
                lines.append(line)
                if report is not None:
                    report(line)
    return lines


_BUILTINS: tuple[Check, ...] = ()

for _c in _BUILTINS:
    register(_c)
