"""Notifications: ntfy by default, or any `notify` hook from a plugin."""

from __future__ import annotations

import urllib.request

from .config import C
from .hooks import HOOKS, emit
from .util import log


def notify(text: str, title: str = "orch") -> None:
    if HOOKS.get("notify"):
        emit("notify", text=text, title=title)
        return
    url = C.notify.get("ntfy_url")
    if not url:
        log(f"NOTIFY {title}:\n{text}")
        return
    if not url.startswith(("https://", "http://")):
        log(f"ntfy_url must be http(s), got {url.split(':', 1)[0]}:… — not sent")
        return
    req = urllib.request.Request(  # noqa: S310 - scheme checked above
        url,
        data=text.encode(),
        method="POST",
        headers={"Title": title, "Tags": "robot"},
    )
    try:
        urllib.request.urlopen(req, timeout=10)  # noqa: S310 - scheme checked above
    except Exception as e:  # noqa: BLE001 - a notification must never stop the dispatcher
        log(f"ntfy failed: {e}")
