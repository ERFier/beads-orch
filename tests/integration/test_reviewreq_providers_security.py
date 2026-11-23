"""Security edge cases of provider answers and the token (ADR-0090, REQ-462, REQ-466).

Loopback only: the fake review host or a one-off server on 127.0.0.1; nothing leaves the machine.
"""

from __future__ import annotations

import json
import signal
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from beads_orch.adapters import reviewreq
from beads_orch.app import reviewreq as rr
from beads_orch.platform.config import C
from tests.fakes.review_host import ReviewHost

pytestmark = pytest.mark.component("review-requests")

HEAD = "a" * 40
TOKEN = "s3cr3t-tok3n"  # noqa: S105


@pytest.fixture(autouse=True)
def token_env(monkeypatch):
    monkeypatch.setenv("ORCH_SECRET_REVIEW_TOKEN", TOKEN)


def configure(monkeypatch, provider: str, url: str, project: str = "o/r") -> reviewreq.Ctx:
    table = {
        "provider": provider,
        "project": project,
        "api_url": url,
        "token": {"secret": "review-token"},
    }
    monkeypatch.setattr(C, "repos", {"app": {"review_requests": table}}, raising=False)
    return reviewreq.make_ctx("app", project, url)


@pytest.fixture(params=["github", "gitlab"])
def host(request, monkeypatch):
    with ReviewHost(request.param) as h:
        h.ctx = configure(monkeypatch, request.param, h.url)
        h.provider = rr.hooks.REVIEW_PROVIDERS[request.param]()
        yield h


@contextmanager
def raw_server(handler_fn):
    """A loopback server whose GET handler is handler_fn(handler); yields (server, hits)."""
    hits: list[dict] = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append({"path": self.path, "auth": self.headers.get("Authorization")})
            handler_fn(self)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, hits
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def answer(body: bytes):
    def send(h):
        h.send_response(200)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)

    return send


def call_raw(monkeypatch, body: bytes):
    with raw_server(answer(body)) as (server, _):
        ctx = configure(monkeypatch, "github", f"http://127.0.0.1:{server.server_port}")
        return ctx.call("GET", "/repos/o/r", None)


def pad_to(size: int) -> bytes:
    """A JSON list whose encoding is exactly size bytes."""
    head, tail = b'["', b'"]'
    return head + b"x" * (size - len(head) - len(tail)) + tail


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1:{other}/x",  # same host, another port
        "https://127.0.0.1:{port}/x",  # same host and port, another scheme
        "http://127.0.0.1/x",  # same host, default port
    ],
)
def test_req462_redirect_to_another_port_or_scheme_is_not_followed(monkeypatch, location):
    ports: dict[str, int] = {}

    def redirect(h):
        h.send_response(302)
        h.send_header("Location", location.format(**ports))
        h.end_headers()

    with raw_server(answer(b"[]")) as (other, other_hits), raw_server(redirect) as (source, _):
        ports.update(other=other.server_port, port=source.server_port)
        ctx = configure(monkeypatch, "github", f"http://127.0.0.1:{source.server_port}")
        with pytest.raises(reviewreq.ReviewError) as e:
            ctx.call("GET", "/repos/o/r", None)
    assert e.value.reason == reviewreq.REQUEST_FAILED
    assert other_hits == []


def test_req466_answer_of_exactly_1_mib_is_accepted(monkeypatch):
    assert len(pad_to(reviewreq.MAX_BYTES)) == reviewreq.MAX_BYTES
    assert isinstance(call_raw(monkeypatch, pad_to(reviewreq.MAX_BYTES)), list)


def test_req466_answer_of_1_mib_plus_one_is_refused(monkeypatch):
    with pytest.raises(reviewreq.ReviewError) as e:
        call_raw(monkeypatch, pad_to(reviewreq.MAX_BYTES + 1))
    assert e.value.reason == reviewreq.NOT_UNDERSTOOD


@pytest.mark.parametrize("body", [b"null", b"42", b'"text"', b"true", b"1.5"])
def test_req466_json_scalar_answer_is_refused(monkeypatch, body):
    with pytest.raises(reviewreq.ReviewError) as e:
        call_raw(monkeypatch, body)
    assert e.value.reason == reviewreq.NOT_UNDERSTOOD


@pytest.mark.parametrize("body", [b'["\xff\xfe"]', b"\xff\xfe[]", b'{"a": "\xc3("}'])
def test_req466_non_utf8_answer_is_refused(monkeypatch, body):
    with pytest.raises(reviewreq.ReviewError) as e:
        call_raw(monkeypatch, body)
    assert e.value.reason == reviewreq.NOT_UNDERSTOOD


def test_req466_logins_with_slash_or_dashes_are_dropped(host, capsys):
    req = host.provider.open(host.ctx, "feature/x", "develop", "T", "B")
    bad = ["a/b", "--evil", "-x", "../x", "ok name", "a" * 101, ""]
    for login in bad:
        if host.kind == "github":
            host.add_review(1, login, "APPROVED", HEAD)
            host.add_review(1, login, "CHANGES_REQUESTED", HEAD)
        else:
            host.approve(1, login)
    if host.kind == "github":
        host.add_review(1, "alice", "APPROVED", HEAD)
    else:
        host.approve(1, "alice")
    result = host.provider.approval(host.ctx, req)
    assert result.approved_by == frozenset({"alice"})
    assert result.changes_requested_by == frozenset()
    assert "invalid logins dropped" in capsys.readouterr().out


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com.evil.example/x",
        "https://user@github.com/x",
        "https://user:pw@github.com/x",
        "https://github.com:8443/x",
        "http://github.com/x",
        "https://github.com@evil.example/x",
        "https://evil.example/github.com",
    ],
)
def test_req466_lookalike_url_is_dropped(url, capsys):
    req = reviewreq.validate_request(
        {"number": 1, "url": url, "head": HEAD}, "https://api.github.com"
    )
    assert req is not None and req.url is None
    assert "provider field url dropped" in capsys.readouterr().out


def test_req466_lookalike_url_from_the_host_keeps_the_request(host):
    host.provider.open(host.ctx, "feature/x", "develop", "T", "B")
    key = "html_url" if host.kind == "github" else "web_url"
    host.items[1][key] = "https://github.com.evil.example/x"
    req = host.provider.find(host.ctx, "feature/x")
    assert req is not None and req.url is None


def test_req466_401_gives_the_fixed_reason(host, capsys):
    host.fail(401)
    with pytest.raises(reviewreq.ReviewError) as e:
        host.provider.find(host.ctx, "feature/x")
    assert e.value.reason == reviewreq.REQUEST_FAILED and str(e.value) == reviewreq.REQUEST_FAILED
    assert "401" in capsys.readouterr().out
    assert host.provider.access(host.ctx) == reviewreq.REQUEST_FAILED


def test_req466_timeout_gives_the_fixed_reason(host, monkeypatch, capsys):
    monkeypatch.setattr("beads_orch.adapters.reviewreq.TIMEOUT", 2.0)
    host.fail("timeout", delay=10.0)
    with pytest.raises(reviewreq.ReviewError) as e:
        host.provider.find(host.ctx, "feature/x")
    assert e.value.reason == reviewreq.REQUEST_FAILED and str(e.value) == reviewreq.REQUEST_FAILED
    assert host.provider.access(host.ctx) == reviewreq.REQUEST_FAILED
    out = capsys.readouterr().out
    assert "failed:" in out and TOKEN not in out


@pytest.mark.skipif(not hasattr(signal, "SIGPIPE"), reason="POSIX signal")
def test_req466_fake_host_shields_the_worker_from_a_leaked_default_sigpipe():
    """cli.main() leaves SIGPIPE at SIG_DFL; a write to a timed-out client then kills the worker."""
    before = signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    try:
        with ReviewHost("github"):
            assert signal.getsignal(signal.SIGPIPE) == signal.SIG_IGN
        assert signal.getsignal(signal.SIGPIPE) == signal.SIG_DFL
    finally:
        signal.signal(signal.SIGPIPE, before)


@pytest.mark.parametrize("failure", [401, 403, 500, "timeout"])
def test_req462_token_is_in_no_log_message_or_repr(host, monkeypatch, capsys, failure):
    monkeypatch.setattr("beads_orch.adapters.reviewreq.TIMEOUT", 2.0)
    host.fail(failure, delay=10.0)
    with pytest.raises(reviewreq.ReviewError) as e:
        host.provider.find(host.ctx, "feature/x")
    host.reset_failures()
    host.provider.open(host.ctx, "feature/x", "develop", "T", "B")
    host.malformed()
    with pytest.raises(reviewreq.ReviewError) as e2:
        host.provider.find(host.ctx, "feature/x")
    host.reset_failures()
    host.oversize()
    with pytest.raises(reviewreq.ReviewError) as e3:
        host.provider.find(host.ctx, "feature/x")
    captured = capsys.readouterr()
    for text in (captured.out, captured.err, repr(host.ctx), str(host.ctx)):
        assert TOKEN not in text
    for exc in (e.value, e2.value, e3.value):
        assert TOKEN not in str(exc) and TOKEN not in repr(exc) and TOKEN not in repr(exc.args)
    for r in host.requests:
        assert TOKEN not in r["path"] and TOKEN not in json.dumps(r["query"])
        assert not {"private_token", "access_token", "token"} & set(r["query"])


def test_req462_unresolved_token_leaks_nothing(host, monkeypatch, capsys):
    monkeypatch.delenv("ORCH_SECRET_REVIEW_TOKEN")
    monkeypatch.setattr(reviewreq.secrets, "_keyring", lambda: None)
    with pytest.raises(reviewreq.ReviewError) as e:
        host.provider.open(host.ctx, "feature/x", "develop", "T", "B")
    assert str(e.value) == reviewreq.TOKEN_UNRESOLVED
    out = capsys.readouterr().out
    assert "ORCH_SECRET" not in str(e.value) and TOKEN not in out


def test_req462_token_sent_only_in_the_authorization_header(host):
    host.provider.open(host.ctx, "feature/x", "develop", "T", "B")
    host.provider.find(host.ctx, "feature/x")
    assert {r["headers"].get("Authorization") for r in host.requests} == {f"Bearer {TOKEN}"}
    others = [
        v for r in host.requests for k, v in r["headers"].items() if k.lower() != "authorization"
    ]
    assert all(TOKEN not in v for v in others)


def test_gitlab_project_path_with_slashes_is_encoded_and_not_in_the_query(monkeypatch):
    with ReviewHost("gitlab") as h:
        project = "group/sub/proj"
        ctx = configure(monkeypatch, "gitlab", h.url, project)
        p = reviewreq.GitLab()
        req = p.open(ctx, "feature/x", "develop", "T", "B")
        p.find(ctx, "feature/x")
        p.update(ctx, req, "T2", "B2")
        p.approval(ctx, req)
        assert p.access(ctx) is None
        assert h.requests
        for r in h.requests:
            assert r["path"].startswith("/api/v4/projects/group%2Fsub%2Fproj")
            assert "group" not in json.dumps(r["query"]) and "/" not in "".join(r["query"])
        assert all(r["path"].count("/projects/") == 1 for r in h.requests)
