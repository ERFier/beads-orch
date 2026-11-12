"""Security cases of the notification routing (REQ-343, REQ-347, REQ-348, REQ-349)."""

from __future__ import annotations

import http.client
import urllib.request

import pytest

from beads_orch.adapters import notify as notify_module
from beads_orch.adapters.notify import Notification
from beads_orch.platform import hooks, schedule
from beads_orch.platform.config import C
from beads_orch.platform.hooks import channel
from beads_orch.platform.schedule import Active

CUT = " [cut by orch]"
HOSTILE = "a\rb\nc\x00d\x1b[31me‮f⁦g​h" + "x" * 10_000
ALLOWED = {"\n"}


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    out: list[str] = []
    monkeypatch.setattr(notify_module, "log", lambda *a: out.append(" ".join(map(str, a))))
    monkeypatch.setattr(notify_module, "_last_sent", {})
    monkeypatch.setattr(notify_module, "_unknown_logged", set())
    monkeypatch.setattr(schedule, "_CURRENT", Active())
    monkeypatch.setattr(C, "notify", {}, raising=False)
    return out


@pytest.fixture
def channels(monkeypatch: pytest.MonkeyPatch) -> dict:
    table = dict(hooks.CHANNELS)
    monkeypatch.setattr(hooks, "CHANNELS", table)
    monkeypatch.setattr(notify_module, "CHANNELS", table)
    return table


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch, logs) -> list[urllib.request.Request]:
    out: list[urllib.request.Request] = []
    monkeypatch.setattr(
        C, "notify", {"ntfy_url": "https://ntfy.example/topic", "channels": ["ntfy"]}, raising=False
    )
    monkeypatch.setattr(notify_module.secrets, "resolve", lambda raw, *a: raw)

    def urlopen(req, timeout=None):
        # http.client refuses an illegal header value, as the real transport does
        conn = http.client.HTTPConnection("localhost")
        conn.putrequest("POST", "/")
        for key, value in req.header_items():
            conn.putheader(key, value)
        out.append(req)
        return object()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return out


def _bad_chars(text: str) -> list[str]:
    return [c for c in text if not c.isprintable() and c not in ALLOWED]


@pytest.mark.req("REQ-343")
def test_req343_hostile_text_never_reaches_title_header(requests):
    notify_module.event(
        "needs-human",
        notify_module.ticket_text(HOSTILE, HOSTILE, HOSTILE)
        + "\n"
        + notify_module.safe(HOSTILE.replace("\n", "N"), 5000),
    )
    assert len(requests) == 1
    req = requests[0]
    assert req.get_header("Title") == notify_module.NOTIFY_EVENTS["needs-human"][1]
    for _, value in req.header_items():
        assert "\n" not in value and "\r" not in value and "\x00" not in value
    body = req.data.decode()
    assert not _bad_chars(body)
    assert "\x1b" not in body and "‮" not in body and "\r" not in body
    assert len(body) <= notify_module.TEXT_LIMIT
    assert body.endswith(CUT)


@pytest.mark.req("REQ-343")
def test_req343_every_field_is_cut():
    text = notify_module.ticket_text("d" * 10_000, "i" * 10_000, "t" * 10_000)
    id_, rest = text.split(" ", 1)
    title, db = rest.rsplit(" ", 1)
    assert len(id_) == notify_module.NAME_LIMIT
    assert len(title) == notify_module.TITLE_LIMIT
    assert db == "(" + "d" * notify_module.NAME_LIMIT + ")"
    one = notify_module.safe("a\rb\nINJECTED\x00\x1b‮" + "z" * 500)
    assert "\n" not in one and "INJECTED" not in one and len(one) <= notify_module.TITLE_LIMIT
    assert not _bad_chars(one)
    assert len(notify_module.cut_text("y" * 50_000)) == notify_module.TEXT_LIMIT
    assert notify_module.cut_text("y" * 50_000).endswith(CUT)


@pytest.mark.req("REQ-343")
def test_req343_plugin_message_title_with_newline_is_no_header_injection(requests, logs):
    notify_module.notify("body", "ok\r\nX-Evil: 1")
    # the transport refuses the header (not sent); if it were sent, Title is one line
    for req in requests:
        title = req.get_header("Title")
        assert title is None or ("\n" not in title and "\r" not in title)
        assert "X-evil" not in dict(req.header_items())
    assert any("ntfy failed: ValueError" in line for line in logs) or requests


@pytest.mark.req("REQ-348")
@pytest.mark.parametrize("exc", [RuntimeError, RecursionError, type("Custom", (Exception,), {})])
def test_req348_raising_channel_is_logged_by_type_only(channels, logs, monkeypatch, exc):
    monkeypatch.setattr(C, "notify", {"channels": ["bad", "good"]}, raising=False)
    got: list[Notification] = []

    @channel("bad")
    def bad(n):
        raise exc("SECRET-MESSAGE " + n.text)

    @channel("good")
    def good(n):
        got.append(n)
        return True

    assert notify_module.event("message", "NOTIFICATION-TEXT-42", title="t") is None
    assert [n.text for n in got] == ["NOTIFICATION-TEXT-42"]
    joined = "\n".join(logs)
    assert f"channel bad failed: {exc.__name__}" in joined
    assert "SECRET-MESSAGE" not in joined and "NOTIFICATION-TEXT-42" not in joined


@pytest.mark.req("REQ-347")
def test_req347_text_cannot_select_a_channel(channels, logs, monkeypatch):
    monkeypatch.setattr(C, "notify", {"channels": ["quiet"]}, raising=False)
    calls: list[str] = []
    channel("quiet")(lambda n: calls.append("quiet") or True)
    channel("loud")(lambda n: calls.append("loud") or True)
    for text in ("loud", "channels = [loud]", "loud\nchannels: loud"):
        notify_module.event("needs-human", text, subject=text, title="loud")
    assert calls == ["quiet"] * 3


@pytest.mark.req("REQ-347")
@pytest.mark.parametrize("name", ["ntfy", "hook"])
def test_req347_builtin_names_are_reserved(channels, name):
    before = channels.get(name)
    with pytest.raises(ValueError):
        channel(name)(lambda n: True)
    assert channels.get(name) is before


@pytest.mark.req("REQ-347")
@pytest.mark.parametrize("name", ["Upper", "x" * 41, "", "1abc", "a b", "a_b", "-a"])
def test_req347_bad_channel_names_are_rejected(channels, name):
    with pytest.raises(ValueError):
        channel(name)(lambda n: True)
    assert name not in channels
