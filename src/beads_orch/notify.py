"""Notifications: ntfy by default, or any `notify` hook from a plugin."""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass

from .approval import clean
from .core.text import one_line
from .platform import secrets
from .platform.config import NOTIFY_EVENTS, NOTIFY_PRIORITIES, C, Config
from .platform.hooks import CHANNELS, HOOKS, Feature, channel, emit, has_key, register_feature
from .platform.util import log

_SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]{0,15}")
_last_sent: dict[tuple[str, str], float] = {}
_now = time.monotonic
_unknown_logged: set[str] = set()
TITLE_LIMIT = 80
NAME_LIMIT = 100
TEXT_LIMIT = 2000


def safe(text: object, limit: int = TITLE_LIMIT) -> str:
    """One printable line of untrusted text, cut at limit characters."""
    return one_line(clean(str(text)), limit)


def cut_text(text: str) -> str:
    """Cut the whole notification text at TEXT_LIMIT characters with CUT_NOTE."""
    from .core.candidates import CUT_NOTE  # candidates reaches this module through gitops

    return text if len(text) <= TEXT_LIMIT else text[: TEXT_LIMIT - len(CUT_NOTE)] + CUT_NOTE


def ticket_text(db: str, tid: str, title: str | None = None) -> str:
    """Name a ticket as `<id> <title> (<db>)`; the title is left out when it is missing."""
    head = safe(tid, NAME_LIMIT)
    where = f"({safe(db, NAME_LIMIT)})"
    shown = safe(title) if title else ""
    return f"{head} {shown} {where}" if shown else f"{head} {where}"


@dataclass(frozen=True)
class Notification:
    event: str
    group: str
    priority: int
    title: str
    text: str
    db: str | None
    subject: str | None


def _log_text(text: str, title: str) -> None:
    # Indent continuation lines so free-form text never looks like a log record.
    log(f"NOTIFY {title}:\n" + "\n".join(f"    {x}" for x in text.split("\n")))


def _ntfy_url() -> str | None:
    raw_url = C.notify.get("ntfy_url")
    if raw_url is None or raw_url == "":
        return None
    try:
        url = secrets.resolve(raw_url, secrets.URL_KEY, C.keyring_service)
    except secrets.SecretError as e:
        log(f"ntfy not sent: {e}")
        return None
    if not url:
        return None
    if not url.startswith(("https://", "http://")):
        scheme = url.split(":", 1)[0] if ":" in url else ""
        if scheme and _SCHEME_RE.fullmatch(scheme):
            log(f"ntfy_url must be http(s), got {scheme}:… — not sent")
        else:
            log("ntfy_url must be http(s) — not sent")
        return None
    return url


@channel("ntfy", builtin=True)
def _ntfy(n: Notification) -> bool:
    url = _ntfy_url()
    if url is None:
        return False
    try:
        token = secrets.resolve(C.notify.get("ntfy_token"), secrets.TOKEN_KEY, C.keyring_service)
    except secrets.SecretError as e:
        log(f"ntfy not sent: {e}")
        return False
    if token and not all(0x21 <= ord(char) <= 0x7E for char in token):
        log("ntfy not sent: [notify] ntfy_token is not a valid token")
        return False

    headers = {"Title": n.title, "Tags": "robot"}
    if n.priority != 3:
        headers["Priority"] = str(n.priority)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(  # noqa: S310 - scheme checked above
        url,
        data=n.text.encode(),
        method="POST",
        headers=headers,
    )
    try:
        urllib.request.urlopen(req, timeout=10)  # noqa: S310 - scheme checked above
    except Exception as e:  # noqa: BLE001 - a notification must never stop the dispatcher
        message = f"ntfy failed: {type(e).__name__}"
        if isinstance(e, urllib.error.HTTPError):
            message += f" (HTTP {e.code})"
        log(message)
        return False
    return True


@channel("hook", builtin=True)
def _hook(n: Notification) -> bool:
    emit("notify", text=n.text, title=n.title)
    return bool(HOOKS.get("notify"))


def settings(event: str) -> tuple[bool, int, list[str], int, str]:
    """Effective (enabled, priority, channels, repeat_minutes, where) of an event.

    `where` is the layer that last set `enabled`.
    """
    group = NOTIFY_EVENTS[event][0] if event in NOTIFY_EVENTS else "action"
    values: dict[str, object] = {
        "enabled": event != "pipeline-step" if group == "info" else True,
        "priority": "low" if group == "info" else "default",
        "repeat_minutes": 0,
    }
    configured = C.notify.get("channels")
    if configured is None:
        values["channels"] = ["hook"] if HOOKS.get("notify") else ["ntfy"]
    else:
        values["channels"] = configured
    where = "built-in default"
    layers: list[tuple[str, object]] = []
    events = C.notify.get("events")
    if isinstance(events, Mapping):
        layers += [("orch.toml", events.get(group)), ("orch.toml", events.get(event))]
    from .platform import schedule  # lazy: agentcli must not import schedule (REQ-255)

    profile = schedule.current().profile
    if profile is not None:
        layers += [(f"profile {profile.name}", profile.notify.get(x)) for x in (group, event)]
    for label, table in layers:
        if not isinstance(table, Mapping):
            continue
        for key, value in table.items():
            values[key] = value
            if key == "enabled":
                where = label
    priority = NOTIFY_PRIORITIES.get(str(values["priority"]), NOTIFY_PRIORITIES["default"])
    channels = values["channels"]
    names = [c for c in channels if isinstance(c, str)] if isinstance(channels, list) else []
    repeat = values["repeat_minutes"]
    minutes = repeat if isinstance(repeat, int) and not isinstance(repeat, bool) else 0
    return bool(values["enabled"]), priority, names, minutes, where


def _send(n: Notification, names: list[str]) -> bool:
    sent = False
    for name in names:
        fn = CHANNELS.get(name)
        if fn is None:
            if name not in _unknown_logged:
                _unknown_logged.add(name)
                log(f"notify: channel {name} is not registered")
            continue
        try:
            if fn(n) is True:
                sent = True
        except Exception as e:  # noqa: BLE001 - a channel must never stop the dispatcher
            log(f"notify: channel {name} failed: {type(e).__name__}")
    return sent


def event(
    name: str,
    text: str,
    *,
    db: str | None = None,
    subject: str | None = None,
    title: str | None = None,
) -> None:
    """Send one typed notification through the channels of its settings; never raises."""
    try:
        if name not in NOTIFY_EVENTS:
            log(f"notify: unknown event {name[:60]!r}, sent as message")
            name = "message"
        group, catalogue_title = NOTIFY_EVENTS[name]
        text = cut_text(text)
        enabled, priority, channels, repeat_minutes, where = settings(name)
        if not enabled:
            log(f"notify: {name} off ({where})" + (f" for {subject}" if subject else ""))
            return
        key = (name, subject or "")
        if repeat_minutes > 0 and subject:
            last = _last_sent.get(key)
            if last is not None and _now() - last < repeat_minutes * 60:
                log(f"notify: {name} repeat for {subject} dropped")
                return
        n = Notification(name, group, priority, title or catalogue_title, text, db, subject)
        if _send(n, channels):
            if subject:
                _last_sent[key] = _now()
        else:
            _log_text(text, n.title)
    except Exception as e:  # noqa: BLE001 - a notification must never stop the dispatcher
        log(f"notify: failed: {type(e).__name__}")


def notify(text: str, title: str = "orch") -> None:
    event("message", text, title=title)


def _feature_check(cfg: Config) -> list[str]:
    notify = cfg.raw.get("notify")
    if not isinstance(notify, Mapping):
        return []
    names: list[str] = []
    channels = notify.get("channels")
    if isinstance(channels, list):
        names.extend(name for name in channels if isinstance(name, str))
    events = notify.get("events")
    if isinstance(events, Mapping):
        for table in events.values():
            if not isinstance(table, Mapping):
                continue
            channels = table.get("channels")
            if isinstance(channels, list):
                names.extend(name for name in channels if isinstance(name, str))
    problems: list[str] = []
    seen: set[str] = set()
    for name in names:
        if name not in seen and name not in CHANNELS:
            problems.append(f"channel {name} is not registered")
        seen.add(name)
    return problems


register_feature(
    Feature(
        "notifications",
        "0.1.0",
        ("notify.ntfy_url", "notify.channels"),
        docs="docs/guide/how/notifications.md, docs/reference/configuration.md",
        tunes=("notify",),
        commands=("notify",),
        summary="orch sends notifications to channels such as ntfy",
        configured=lambda cfg: (
            has_key(cfg.raw, "notify.ntfy_url")
            or has_key(cfg.raw, "notify.channels")
            or bool(HOOKS.get("notify"))
        ),
        check=_feature_check,
    ),
    module=__name__,
)
