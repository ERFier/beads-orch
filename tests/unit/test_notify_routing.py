from __future__ import annotations

import pytest

from beads_orch.adapters import notify as notify_module
from beads_orch.adapters.notify import Notification
from beads_orch.platform import hooks as hooks_module
from beads_orch.platform import schedule
from beads_orch.platform.config import C
from beads_orch.platform.schedule import Active, Profile


class Rig:
    def __init__(self) -> None:
        self.logs: list[str] = []
        self.urlopen: list[object] = []
        self.chat: list[Notification] = []
        self.ntfy: list[Notification] = []
        self.clock = 1000.0


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch):
    r = Rig()
    monkeypatch.setattr(C, "notify", {}, raising=False)
    monkeypatch.setattr(C, "keyring_service", "test-service", raising=False)
    monkeypatch.setattr(notify_module, "log", r.logs.append)
    monkeypatch.setattr(hooks_module, "log", r.logs.append)
    monkeypatch.setattr(notify_module, "HOOKS", {})
    monkeypatch.setattr(hooks_module, "HOOKS", {})
    monkeypatch.setattr(
        notify_module.urllib.request, "urlopen", lambda req, timeout: r.urlopen.append(req)
    )
    monkeypatch.setattr(schedule, "_CURRENT", Active())
    monkeypatch.setattr(notify_module, "_last_sent", {})
    monkeypatch.setattr(notify_module, "_unknown_logged", set())
    monkeypatch.setattr(notify_module, "_now", lambda: r.clock)
    channels = dict(hooks_module.CHANNELS)
    monkeypatch.setattr(hooks_module, "CHANNELS", channels)
    monkeypatch.setattr(notify_module, "CHANNELS", channels)

    def chat(n: Notification) -> bool:
        r.chat.append(n)
        return True

    channels["chat"] = chat
    # a recording replacement for ntfy, so the layers tests need no URL
    channels["ntfy"] = lambda n: r.ntfy.append(n) is None
    return r


def test_req342_plugin_message(rig: Rig) -> None:
    C.notify = {"channels": ["chat"]}
    notify_module.notify("disk full", "Backup")
    assert [(n.event, n.title, n.text) for n in rig.chat] == [("message", "Backup", "disk full")]


def _profile(**notify: dict) -> Active:
    return Active(profile=Profile("night", notify=notify))


@pytest.mark.parametrize(
    "case",
    ["info-off", "event-beats-group", "no-settings", "channels", "profile-over-event"],
)
def test_req345_layers(rig: Rig, case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if case == "info-off":
        C.notify = {"channels": ["chat"], "events": {"info": {"enabled": False}}}
        notify_module.event("released", "v1", subject="app")
        assert not rig.chat
        assert [x for x in rig.logs if "released" in x and "orch.toml" in x]
    elif case == "event-beats-group":
        C.notify = {
            "channels": ["chat"],
            "events": {"info": {"enabled": False}, "released": {"enabled": True}},
        }
        notify_module.event("released", "v1")
        notify_module.event("ranking", "r")
        assert [n.event for n in rig.chat] == ["released"]
    elif case == "no-settings":
        C.notify = {"ntfy_url": "https://ntfy.example/t"}
        rig.ntfy.clear()
        notify_module.event("ready-to-merge", "x")
        assert [(n.event, n.priority) for n in rig.ntfy] == [("ready-to-merge", 3)]
    elif case == "channels":
        C.notify = {"channels": ["chat"]}
        notify_module.event("question", "x")
        assert len(rig.chat) == 1 and not rig.ntfy
    else:
        C.notify = {
            "channels": ["chat"],
            "events": {"question": {"priority": "low", "channels": ["ntfy"]}},
        }
        monkeypatch.setattr(schedule, "_CURRENT", _profile(question={"priority": "urgent"}))
        notify_module.event("question", "x")
        assert [(n.priority) for n in rig.ntfy] == [5] and not rig.chat


@pytest.mark.parametrize("case", ["night", "office", "outside"])
def test_req346_profile(rig: Rig, case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    C.notify = {"channels": ["chat"]}
    if case == "night":
        monkeypatch.setattr(schedule, "_CURRENT", _profile(**{"merge-blocked": {"enabled": False}}))
        notify_module.event("merge-blocked", "x", subject="app:app-7")
        assert not rig.chat
        assert [x for x in rig.logs if "merge-blocked" in x and "profile night" in x]
    elif case == "office":
        monkeypatch.setattr(schedule, "_CURRENT", Active(profile=Profile("office")))
        notify_module.event("merge-blocked", "x")
        assert len(rig.chat) == 1
    else:
        notify_module.event("question", "x")
        assert len(rig.chat) == 1


@pytest.mark.parametrize("case", ["two", "unknown", "reserved"])
def test_req347_channels(rig: Rig, case: str) -> None:
    if case == "two":
        C.notify = {"channels": ["ntfy", "chat"]}
        notify_module.event("question", "x")
        assert len(rig.ntfy) == 1 and len(rig.chat) == 1
    elif case == "unknown":
        C.notify = {"channels": ["chta"]}
        notify_module.event("question", "x")
        notify_module.event("question", "y")
        assert len([x for x in rig.logs if "chta" in x]) == 1
        assert len([x for x in rig.logs if x.startswith("NOTIFY ")]) == 2
    else:
        with pytest.raises(ValueError):
            hooks_module.channel("ntfy")
        with pytest.raises(ValueError):
            hooks_module.channel("Bad Name")


def test_req348_raising_channel(rig: Rig) -> None:
    def boom(n: Notification) -> bool:
        raise ConnectionError("s3cr3t")

    rig.chat.clear()
    hooks_module.CHANNELS["chat"] = boom
    C.notify = {"channels": ["chat", "ntfy"]}
    assert notify_module.event("question", "x") is None
    assert [x for x in rig.logs if "chat" in x and "ConnectionError" in x]
    assert all("s3cr3t" not in x for x in rig.logs)
    assert len(rig.ntfy) == 1

    hooks_module.CHANNELS["chat"] = lambda n: "yes"
    C.notify = {"channels": ["chat"]}
    rig.logs.clear()
    notify_module.event("question", "x")
    assert [x for x in rig.logs if x.startswith("NOTIFY ")]


@pytest.mark.parametrize("case", ["hook-replaces", "both", "no-url"])
def test_req349_builtin_channels(rig: Rig, case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # the real built-ins, not the recording replacement
    from beads_orch.adapters.notify import _ntfy

    hooks_module.CHANNELS["ntfy"] = _ntfy
    calls: list[dict] = []
    hooks = {"notify": [lambda **kw: calls.append(kw)]}
    if case == "no-url":
        C.notify = {"ntfy_url": ""}
        notify_module.event("question", "x")
        assert not rig.urlopen and [x for x in rig.logs if x.startswith("NOTIFY ")]
        return
    monkeypatch.setattr(notify_module, "HOOKS", hooks)
    monkeypatch.setattr(hooks_module, "HOOKS", hooks)
    C.notify = {"ntfy_url": "https://ntfy.example/t"}
    if case == "both":
        C.notify["channels"] = ["ntfy", "hook"]
    notify_module.event("question", "x")
    assert calls == [{"text": "x", "title": "New question for you"}]
    assert len(rig.urlopen) == (1 if case == "both" else 0)


@pytest.mark.parametrize("case", ["same", "other", "no-subject", "zero"])
def test_req351_repeats(rig: Rig, case: str) -> None:
    C.notify = {
        "channels": ["chat"],
        "events": {"merge-blocked": {"repeat_minutes": 0 if case == "zero" else 60}},
    }
    subjects = {
        "same": ["app:app-7", "app:app-7"],
        "other": ["app:app-7", "app:app-8"],
        "no-subject": [None, None],
        "zero": ["app:app-7", "app:app-7"],
    }[case]
    for s in subjects:
        rig.clock += 60
        notify_module.event("merge-blocked", "x", subject=s)
    assert len(rig.chat) == (1 if case == "same" else 2)
    if case == "same":
        assert [x for x in rig.logs if "merge-blocked" in x and "app:app-7" in x]
