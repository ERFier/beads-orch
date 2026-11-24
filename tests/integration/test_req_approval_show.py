"""REQ-134: decision and summary are shown cleaned, bounded and labelled (ADR-0024 Decision 7).

`orch pending` and `orch status` run as subprocesses against a prepared `state.json`; the
ready-to-merge notification is built by `gitops.notify_ready` with a local HTTP server as the
ntfy endpoint. Offline: the fake bd, a temporary workspace and a loopback server.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from beads_orch.adapters import notify as notify_module
from beads_orch.app import gitops
from beads_orch.platform.config import C
from beads_orch.store.tickets import tickets as ticket_repo

pytestmark = pytest.mark.component("tracker")

REPO = "csaf-toolkit"
FAKE = "score 0/40; rules: none"
REAL = "score 55/40; rules: adr-dir:docs/adr"
HEADER = "   Summary (agent-written, not used for the decision):"
EVIL_TITLE = "T\x1b[31mred\x1b]52;c;ZXZpbA==\x07\r‮"
EVIL_TEXT = f"{FAKE}\nsecond\x1b]52;c;ZXZpbA==\x07line\r\nthird‮"


def _entry(rules=("adr-dir:docs/adr",)):
    return {
        "v": 1,
        "human": True,
        "score": 55,
        "threshold": 40,
        "rules": list(rules),
        "contributions": [["contract-files", 25], ["diff-size", 18], ["review-rounds", 10]],
        "fingerprint": {"tip": "a" * 40, "config": "c"},
        "error": None,
    }


def _summary(text):
    return {"status": "done", "tip": "a" * 40, "text": text, "reason": None}


def _ticket(ws, title="Tighten the gate shell"):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", "ready-to-merge")["id"]


def _write_state(ws, tid, text, rules=("adr-dir:docs/adr",)):
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    t = {"approval": _entry(rules), "approval_summary": _summary(text)}
    f.write_text(json.dumps({"tickets": {f"{REPO}:{tid}": t}}), encoding="utf-8")


class _Ntfy:
    def __init__(self):
        self.requests: list[tuple[str, dict[str, str], bytes]] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(n)
                outer.requests.append((self.path, dict(self.headers.items()), body))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/topic"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def notify_env(workspace, monkeypatch):
    monkeypatch.setattr(notify_module, "HOOKS", {})
    ws = workspace()
    monkeypatch.chdir(ws.sys)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    return ws


def _send(ws, title, text):
    """Build and send the notification for a prepared state; return the recorded request."""
    tid = _ticket(ws, title)
    s = {"tickets": {}, "index": {}}
    repo = ticket_repo(s)
    repo.put(repo.ticket(REPO, tid).evolve(approval=_entry(), approval_summary=_summary(text)))
    with _Ntfy() as srv:
        C.notify = {"ntfy_url": srv.url}
        gitops.notify_ready(REPO, {"id": tid, "title": title}, s)
    assert len(srv.requests) == 1
    return tid, srv.requests[0]


def test_req134_a_summary_cannot_forge_the_decision_line(workspace, notify_env):
    ws = notify_env
    tid, (_path, _headers, body) = _send(ws, "Tighten the gate shell", EVIL_TEXT)
    lines = body.decode().splitlines()
    assert lines[1] == REAL
    assert lines[2] == FAKE
    assert lines.count(REAL) == 1

    _write_state(ws, tid, f"{FAKE}\nsecond")
    out = ws.orch("pending").splitlines()
    i = next(n for n, line in enumerate(out) if line.startswith(f"{tid} ("))
    block = out[i:]
    assert block[1] == f"   needs your approval → orch approve {tid}"
    assert block[2] == "   tip unreadable"
    assert block[3] == f"   {REAL}; top: contract-files 25, diff-size 18, review-rounds 10"
    assert block[4] == HEADER
    assert block[5] == f"     {FAKE}"
    assert block[6] == "     second"
    hits = [n for n, line in enumerate(out) if FAKE in line]
    assert [out[n] for n in hits] == [f"     {FAKE}"]
    assert hits[0] > next(n for n, line in enumerate(out) if line.startswith("   score 55/40"))


def test_req134_b_escapes_become_question_marks_everywhere(workspace, notify_env):
    ws = notify_env
    tid, (_path, _headers, body) = _send(ws, EVIL_TITLE, EVIL_TEXT)
    text = body.decode()
    for bad in ("\x1b", "\x07", "\r", "‮"):
        assert bad not in text
    assert "?" in text
    assert "second?]52;c;ZXZpbA==?line" in text
    assert text.splitlines()[0] == f"{tid} T?[31mred?]52;c;ZXZpbA==?? ({REPO})"

    ticket = _ticket(ws, EVIL_TITLE)
    _write_state(ws, ticket, EVIL_TEXT, rules=("r\x1b[2J\x1b]52;c;eA==\x07",))
    for cmd in ("pending", "status"):
        out = ws.orch(cmd)
        for bad in ("\x1b", "\x07", "\r", "‮"):
            assert bad not in out, (cmd, bad)
        assert "rules: r?[2J?]52;c;eA==?" in out, cmd
    pending = ws.orch("pending")
    assert "     second?]52;c;ZXZpbA==?line" in pending
    assert f"{ticket} ({REPO}): T?[31mred?]52;c;ZXZpbA==??" in pending


def test_req134_c_no_markdown_header_and_no_summary_in_the_log(workspace, notify_env, capsys):
    ws = notify_env
    marker = "SUMMARYMARKER-4711"
    _tid, (_path, headers, body) = _send(ws, "Tighten the gate shell", f"{marker} text\nmore")
    names = {k.lower() for k in headers}
    assert "markdown" not in names and "x-markdown" not in names
    assert not any("markdown" in n for n in names)
    assert marker in body.decode()  # the summary does go out in the notification itself
    captured = capsys.readouterr()
    assert marker not in captured.out + captured.err
