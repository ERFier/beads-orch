from __future__ import annotations

import sys
import types
import urllib.error

import pytest

from beads_orch import loop
from beads_orch import notify as notify_module
from beads_orch.config import C


@pytest.fixture
def setup_notify(monkeypatch: pytest.MonkeyPatch):
    values: dict[tuple[str, str], str] = {}
    keyring = types.ModuleType("keyring")
    keyring.get_password = lambda service, name: values.get((service, name))  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "keyring", keyring)
    monkeypatch.setattr(C, "keyring_service", "test-service")
    monkeypatch.setattr(C, "notify", {}, raising=False)
    sent = []
    monkeypatch.setattr(
        notify_module.urllib.request, "urlopen", lambda req, timeout: sent.append(req)
    )
    logs = []
    monkeypatch.setattr(notify_module, "log", logs.append)
    monkeypatch.setattr(notify_module, "HOOKS", {})
    return values, sent, logs


def test_req207_token_is_sent_and_empty_token_is_omitted(setup_notify) -> None:
    values, sent, _logs = setup_notify
    C.notify = {"ntfy_url": {"secret": "ntfy-url"}, "ntfy_token": {"secret": "ntfy-token"}}
    values["test-service", "ntfy-url"] = "https://ntfy.example/topic"
    values["test-service", "ntfy-token"] = "tk_abc"

    notify_module.notify("hello", "title")

    assert sent[-1].get_header("Authorization") == "Bearer tk_abc"
    assert sent[-1].get_header("Title") == "title"
    assert sent[-1].get_header("Tags") == "robot"

    C.notify["ntfy_token"] = ""
    notify_module.notify("hello")
    assert sent[-1].get_header("Authorization") is None


def test_req207_token_with_line_break_is_rejected_without_logging_token(setup_notify) -> None:
    values, sent, logs = setup_notify
    C.notify = {"ntfy_url": "https://ntfy.example/topic", "ntfy_token": {"secret": "ntfy-token"}}
    values["test-service", "ntfy-token"] = "tk\nX-Evil: 1"

    notify_module.notify("hello")

    assert not sent
    assert any("[notify] ntfy_token" in line for line in logs)
    assert all("tk\nX-Evil: 1" not in line for line in logs)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (urllib.error.URLError("x s3cr3t"), "ntfy failed: URLError"),
        (
            urllib.error.HTTPError("https://ntfy.example/s3cr3t", 403, "s3cr3t", {}, None),
            "ntfy failed: HTTPError (HTTP 403)",
        ),
    ],
)
def test_req204_transport_failures_log_only_safe_details(
    setup_notify, monkeypatch: pytest.MonkeyPatch, error: Exception, expected: str
) -> None:
    _values, _sent, logs = setup_notify
    C.notify = {"ntfy_url": "https://ntfy.example/s3cr3t"}
    monkeypatch.setattr(
        notify_module.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(error),
    )

    notify_module.notify("hello")

    assert expected in logs
    assert all("s3cr3t" not in line for line in logs)


def test_req206_unresolved_url_and_empty_url_log_notification_text(setup_notify) -> None:
    _values, sent, logs = setup_notify
    C.notify = {"ntfy_url": {"secret": "ntfy-url"}}

    notify_module.notify("question open")

    assert not sent
    assert any("ntfy-url" in line for line in logs)
    assert any("question open" in line for line in logs)

    logs.clear()
    C.notify = {"ntfy_url": ""}
    notify_module.notify("question open")
    assert any("NOTIFY orch:" in line for line in logs)


def test_literal_url_posts_with_title_and_tags_headers(setup_notify) -> None:
    _values, sent, _logs = setup_notify
    C.notify = {"ntfy_url": "https://ntfy.example/topic"}

    notify_module.notify("hello", "approval")

    assert len(sent) == 1
    assert sent[0].get_header("Title") == "approval"
    assert sent[0].get_header("Tags") == "robot"


def test_req206_unresolved_reference_logged_at_start_of_run(
    setup_notify, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    class Sentinel(Exception):
        pass

    def stop(_dir):
        raise Sentinel

    lines: list[str] = []
    monkeypatch.setattr(C, "raw", {"notify": {"ntfy_url": {"secret": "ntfy-url"}}}, raising=False)
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(loop, "log", lines.append)
    monkeypatch.setattr(loop.signal, "signal", lambda *a: None)
    monkeypatch.setattr(loop, "_acquire_lock", lambda path: lambda: None)
    monkeypatch.setattr("beads_orch.preflight.check", lambda cfg: None)
    monkeypatch.setattr(loop, "write_agent_wrapper", stop)

    with pytest.raises(Sentinel):
        loop.run(once=True)

    assert len(lines) == 1
    assert "ntfy-url" in lines[0] and "[notify] ntfy_url" in lines[0]
