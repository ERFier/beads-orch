"""Notifications: ntfy by default, or any `notify` hook from a plugin."""

from __future__ import annotations

import re
import urllib.error
import urllib.request

from . import secrets
from .config import C
from .hooks import HOOKS, Feature, emit, has_key, register_feature
from .util import log

_SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]{0,15}")


def _log_text(text: str, title: str) -> None:
    # Indent continuation lines so free-form text never looks like a log record.
    log(f"NOTIFY {title}:\n" + "\n".join(f"    {x}" for x in text.split("\n")))


def notify(text: str, title: str = "orch") -> None:
    if HOOKS.get("notify"):
        emit("notify", text=text, title=title)
        return

    raw_url = C.notify.get("ntfy_url")
    if raw_url is None or raw_url == "":
        _log_text(text, title)
        return
    try:
        url = secrets.resolve(raw_url, secrets.URL_KEY, C.keyring_service)
    except secrets.SecretError as e:
        log(f"ntfy not sent: {e}")
        _log_text(text, title)
        return
    if not url:
        _log_text(text, title)
        return
    if not url.startswith(("https://", "http://")):
        scheme = url.split(":", 1)[0] if ":" in url else ""
        if scheme and _SCHEME_RE.fullmatch(scheme):
            log(f"ntfy_url must be http(s), got {scheme}:… — not sent")
        else:
            log("ntfy_url must be http(s) — not sent")
        _log_text(text, title)
        return

    try:
        token = secrets.resolve(C.notify.get("ntfy_token"), secrets.TOKEN_KEY, C.keyring_service)
    except secrets.SecretError as e:
        log(f"ntfy not sent: {e}")
        _log_text(text, title)
        return
    if token and not all(0x21 <= ord(char) <= 0x7E for char in token):
        log("ntfy not sent: [notify] ntfy_token is not a valid token")
        _log_text(text, title)
        return

    headers = {"Title": title, "Tags": "robot"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(  # noqa: S310 - scheme checked above
        url,
        data=text.encode(),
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


register_feature(
    Feature(
        "notifications",
        "0.1.0",
        ("notify.ntfy_url",),
        docs="README.md, [notify]",
        summary="orch sends ntfy notifications when a ticket needs you",
        configured=lambda cfg: has_key(cfg.raw, "notify.ntfy_url") or bool(HOOKS.get("notify")),
    )
)
