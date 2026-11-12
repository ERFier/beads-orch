from __future__ import annotations

import ast
import json
import signal
import sys
import types
import urllib.error
from pathlib import Path

import pytest

from beads_orch.adapters import notify as notify_module
from beads_orch.app import questions as app_questions
from beads_orch.app.loop import run as loop_run
from beads_orch.platform import hooks as hooks_module
from beads_orch.platform.config import C
from beads_orch.store.questions import FileQuestions, question_from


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


def test_req206_a_b_unresolved_url_and_empty_url_log_notification_text(setup_notify) -> None:
    _values, sent, logs = setup_notify
    C.notify = {"ntfy_url": {"secret": "ntfy-url"}}

    notify_module.notify("question open")

    assert not sent
    assert any("ntfy-url" in line for line in logs)
    assert any("question open" in line for line in logs)

    logs.clear()
    C.notify = {"ntfy_url": ""}
    notify_module.notify("question open", "t")
    assert not sent
    assert logs == ["NOTIFY t:\n    question open"]


def test_literal_url_posts_with_title_and_tags_headers(setup_notify) -> None:
    _values, sent, _logs = setup_notify
    C.notify = {"ntfy_url": "https://ntfy.example/topic"}

    notify_module.notify("hello", "approval")

    assert len(sent) == 1
    assert sent[0].get_header("Title") == "approval"
    assert sent[0].get_header("Tags") == "robot"


@pytest.mark.parametrize(
    ("priority", "expected"),
    [(1, "1"), (2, "2"), (3, None), (4, "4"), (5, "5")],
    ids=["min", "low", "default", "high", "urgent"],
)
def test_req350_priority(setup_notify, priority: int, expected: str | None) -> None:
    _values, sent, _logs = setup_notify
    C.notify = {"ntfy_url": "https://ntfy.example/topic"}

    notification = notify_module.Notification(
        "message", "action", priority, "title", "hello", None, None
    )
    assert notify_module._ntfy(notification)

    assert sent[0].get_header("Priority") == expected


def test_req350_default_event_priorities(setup_notify) -> None:
    _values, sent, _logs = setup_notify
    C.notify = {"ntfy_url": "https://ntfy.example/topic", "channels": ["ntfy"]}

    notify_module.event("released", "released")
    notify_module.event("question", "question")

    assert sent[0].get_header("Priority") == "2"
    assert sent[1].get_header("Priority") is None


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
    monkeypatch.setattr("beads_orch.app.loop.order.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lines.append)
    monkeypatch.setattr(signal, "signal", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery._acquire_lock", lambda path: lambda: None)
    monkeypatch.setattr("beads_orch.app.loop.run._acquire_lock", lambda path: lambda: None)
    monkeypatch.setattr("beads_orch.app.preflight.check", lambda cfg: None)
    monkeypatch.setattr("beads_orch.app.loop.run.write_agent_wrapper", stop)

    with pytest.raises(Sentinel):
        loop_run.run(once=True)

    assert len(lines) == 1
    assert "ntfy-url" in lines[0] and "[notify] ntfy_url" in lines[0]


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("s3cr3t", "ntfy_url must be http(s) — not sent"),
        ("ftp://x/s3cr3t", "ntfy_url must be http(s), got ftp:… — not sent"),
    ],
)
def test_req204_b_scheme_less_and_foreign_scheme_urls_are_not_sent(
    setup_notify, url: str, expected: str
) -> None:
    values, sent, logs = setup_notify
    C.notify = {"ntfy_url": {"secret": "ntfy-url"}}
    values["test-service", "ntfy-url"] = url

    notify_module.notify("hello")

    assert expected in logs
    assert not sent
    assert all("s3cr3t" not in line for line in logs)


def test_req204_c_plugin_notify_handler_receives_only_text_and_title(
    setup_notify, monkeypatch: pytest.MonkeyPatch
) -> None:
    _values, sent, _logs = setup_notify
    C.notify = {"ntfy_url": "https://ntfy.example/s3cr3t", "ntfy_token": "tk"}
    calls: list[dict] = []
    hooks = {"notify": [lambda **kw: calls.append(kw)]}
    monkeypatch.setattr(notify_module, "HOOKS", hooks)
    monkeypatch.setattr(hooks_module, "HOOKS", hooks)

    notify_module.notify("hello", "title")

    assert calls == [{"text": "hello", "title": "title"}]
    assert not sent


@pytest.mark.parametrize("token", ["tk abc", "tk\r", "tk\x00", "tk\x7f", "tké", "tk ", "tk\u2028"])
def test_req207_b_invalid_token_characters_are_not_sent_or_logged(setup_notify, token: str) -> None:
    values, sent, logs = setup_notify
    C.notify = {"ntfy_url": "https://ntfy.example/topic", "ntfy_token": {"secret": "ntfy-token"}}
    values["test-service", "ntfy-token"] = token

    notify_module.notify("hello")

    assert not sent
    assert any("[notify] ntfy_token" in line for line in logs)
    assert all(token not in line for line in logs)


def test_req207_c_token_is_not_looked_up_when_the_url_is_rejected(
    setup_notify, monkeypatch: pytest.MonkeyPatch
) -> None:
    _values, sent, _logs = setup_notify
    lookups: list[tuple[str, str]] = []
    monkeypatch.setattr(
        sys.modules["keyring"],
        "get_password",
        lambda service, name: lookups.append((service, name)),
    )
    C.notify = {"ntfy_url": "ftp://x/topic", "ntfy_token": {"secret": "ntfy-token"}}

    notify_module.notify("hello")

    assert not sent
    assert ("test-service", "ntfy-token") not in lookups


def test_req207_d_notify_module_starts_no_process() -> None:
    tree = ast.parse(Path(notify_module.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.Call):
            f = node.func
            assert not (isinstance(f, ast.Name) and f.id == "sh")
            assert not (isinstance(f, ast.Attribute) and f.attr in {"sh", "run", "Popen"})
    assert "subprocess" not in imported
    assert "sh" not in imported


def _question_env(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)
    monkeypatch.setattr(C, "roles", {}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"r": {}}, raising=False)
    monkeypatch.setattr(C, "system", "r", raising=False)


def _save_question(q: dict) -> None:
    C.qdir.mkdir(parents=True, exist_ok=True)
    (C.qdir / f"{q['db']}__{q['id']}.json").write_text(json.dumps(q), encoding="utf-8")


def test_req270_notification_claimed_once(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    _question_env(tmp_path, monkeypatch)
    q = {"id": "q1", "db": "r", "blocks": "t-1", "question": "Why?", "answer": None}
    _save_question({**q, "notify_deferred": True})
    sent: list[str] = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event", lambda name, text, **k: sent.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event", lambda name, text, **k: sent.append(text)
    )
    barrier = threading.Barrier(2)

    def run() -> None:
        barrier.wait()
        app_questions.router().release([question_from({**q, "notify_deferred": True})])

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(sent) == 1
    assert FileQuestions().of_ticket("r", "q1").notify_deferred is False


def test_emit_with_raising_hook_returns_and_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    logs: list[str] = []
    monkeypatch.setattr(hooks_module, "log", logs.append)

    def boom(**kw):
        raise RuntimeError("x")

    monkeypatch.setattr(hooks_module, "HOOKS", {"ticket_done": [boom, lambda **kw: 7]})
    assert hooks_module.emit("ticket_done") == [7]
    assert len(logs) == 1 and "boom" in logs[0]


def test_emit_from_two_threads_never_interleaves_a_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    events: list[str] = []
    inside = threading.Event()
    release = threading.Event()

    def slow(**kw):
        events.append("in")
        inside.set()
        release.wait(5)
        events.append("out")

    monkeypatch.setattr(hooks_module, "HOOKS", {"ticket_done": [slow]})
    first = threading.Thread(target=hooks_module.emit, args=("ticket_done",))
    second = threading.Thread(target=hooks_module.emit, args=("ticket_done",))
    first.start()
    assert inside.wait(5)
    second.start()
    # the second emit is blocked on the lock until the first hook returns
    release.set()
    first.join()
    second.join()
    assert events == ["in", "out", "in", "out"]


def test_req270_claim_does_not_nest_the_state_lock(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from beads_orch.platform import statelock

    _question_env(tmp_path, monkeypatch)
    real = statelock._acquire_lock

    def acquire(lock_path):  # a nested take fails at once instead of after 10 s
        if Path(lock_path).exists():
            raise TimeoutError(f"nested take of {lock_path}")
        return real(lock_path)

    monkeypatch.setattr(statelock, "_acquire_lock", acquire)
    q = {"id": "q1", "db": "r", "blocks": "t-1", "question": "Why?", "answer": None}
    _save_question(q)
    repo = FileQuestions()
    repo.update("r", "q1", lambda cur: cur.deferred())
    assert repo.of_ticket("r", "q1").notify_deferred is True
    claimed = repo.claim("r", "q1")
    assert claimed is not None and claimed.notify_deferred is False
    assert repo.claim("r", "q1") is None  # not ours any more
    assert not (C.data / "state.lock").exists()


def test_req270_log_lines_of_two_threads_stay_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    import time

    from beads_orch.platform import util

    chunks: list[str] = []

    class Slow:
        def write(self, text: str) -> int:
            chunks.append(text)
            time.sleep(0.0005)  # hands the other thread a turn between two writes of a line
            return len(text)

        def flush(self) -> None:
            pass

    monkeypatch.setattr(sys, "stdout", Slow())

    def spam(ch: str) -> None:
        for _ in range(40):
            util.log(ch * 200)

    threads = [threading.Thread(target=spam, args=(ch,)) for ch in "ab"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    lines = "".join(chunks).split("\n")
    assert lines.pop() == ""
    assert len(lines) == 80
    assert all(
        line.startswith("[orch ") and set(line.split("] ", 1)[1]) in ({"a"}, {"b"})
        for line in lines
    )
