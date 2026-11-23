"""Redirect and origin-binding edge cases of the review providers (REQ-462 derived case b, R-196)."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from beads_orch.adapters import reviewreq
from beads_orch.app import reviewreq as rr
from beads_orch.platform.config import C
from tests.fakes.review_host import ReviewHost

pytestmark = pytest.mark.component("review-requests")

HEAD = "a" * 40
TOKEN = "s3cr3t-redirect-token"  # noqa: S105
REQ = reviewreq.Request(1, None, HEAD)
CALLS = {
    "find": lambda p, c: p.find(c, "feature/x"),
    "open": lambda p, c: p.open(c, "feature/x", "develop", "T", "B"),
    "update": lambda p, c: p.update(c, REQ, "T", "B"),
    "approval": lambda p, c: p.approval(c, REQ),
}


@pytest.fixture(autouse=True)
def token_env(monkeypatch):
    monkeypatch.setenv("ORCH_SECRET_REVIEW_TOKEN", TOKEN)


def configure(monkeypatch, provider: str, url: str) -> reviewreq.Ctx:
    table = {
        "provider": provider,
        "project": "o/r",
        "api_url": url,
        "token": {"secret": "review-token"},
    }
    monkeypatch.setattr(C, "repos", {"app": {"review_requests": table}}, raising=False)
    return reviewreq.make_ctx("app", "o/r", url)


@pytest.fixture(params=["github", "gitlab"])
def pair(request, monkeypatch):
    with ReviewHost(request.param) as a, ReviewHost(request.param) as b:
        a.ctx = configure(monkeypatch, request.param, a.url)
        a.provider = rr.hooks.REVIEW_PROVIDERS[request.param]()
        a.port = a._server.server_port
        b.port = b._server.server_port
        yield a, b


def no_token(text: str) -> bool:
    return TOKEN not in text


# every redirect status through one call, every call through one status (the handler does not
# look at the pair; the full cross product only repeated the same refusal)
@pytest.mark.parametrize(
    ("call", "status"),
    [("find", s) for s in (301, 302, 303, 307, 308)]
    + [(c, 302) for c in sorted(CALLS) if c != "find"],
)
def test_req462_every_redirect_status_to_another_origin_is_refused(pair, capsys, status, call):
    a, b = pair
    a.redirect(f"{b.url}/x", status)
    with pytest.raises(reviewreq.ReviewError) as e:
        CALLS[call](a.provider, a.ctx)
    assert e.value.reason == reviewreq.REQUEST_FAILED
    assert b.requests == []
    assert a.items == {}
    out = capsys.readouterr()
    assert no_token(out.out + out.err + str(e.value) + repr(e.value))


@pytest.mark.parametrize("status", [302, 308])
def test_req462_access_reports_failed_on_redirect_to_another_origin(pair, status):
    a, b = pair
    a.redirect(f"{b.url}/x", status)
    assert a.provider.access(a.ctx) == reviewreq.REQUEST_FAILED
    assert b.requests == []


def test_req462_chain_same_origin_then_other_origin_is_refused_at_second_hop(monkeypatch, capsys):
    with ReviewHost("github") as b:
        hits: list[str] = []

        class A(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                loc = "/hop" if self.path != "/hop" else f"{b.url}/x"
                self.send_response(302)
                self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), A)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            ctx = configure(monkeypatch, "github", f"http://127.0.0.1:{server.server_port}")
            with pytest.raises(reviewreq.ReviewError) as e:
                ctx.call("GET", "/repos/o/r", None)
        finally:
            server.shutdown()
        assert e.value.reason == reviewreq.REQUEST_FAILED
        assert hits == ["/repos/o/r", "/hop"]
        assert b.requests == []
        out = capsys.readouterr()
        assert no_token(out.out + out.err)


def test_req462_relative_location_is_followed(pair):
    a, _ = pair
    a.redirect("/other")
    with pytest.raises(reviewreq.ReviewError):  # /other is unknown to the fake: 404
        a.ctx.call("GET", "/x", None)
    assert [r["path"] for r in a.requests][1:] == ["/other"]
    assert len(a.requests) == 2
    assert {r["headers"].get("Authorization") for r in a.requests} == {f"Bearer {TOKEN}"}


def test_req462_protocol_relative_location_is_refused(pair):
    a, b = pair
    a.redirect(f"//127.0.0.1:{b.port}/x")
    with pytest.raises(reviewreq.ReviewError) as e:
        a.ctx.call("GET", "/x", None)
    assert e.value.reason == reviewreq.REQUEST_FAILED
    assert b.requests == []
    assert len(a.requests) == 1


@pytest.mark.parametrize(
    "location",
    [
        "http://user:pw@127.0.0.1:{a}/x",
        "http://:pw@127.0.0.1:{a}/x",
        "file:///etc/passwd",
        "ftp://127.0.0.1:{b}/x",
        "gopher://127.0.0.1:{b}/x",
    ],
)
@pytest.mark.parametrize("call", ["open"])
def test_req462_userinfo_or_non_http_location_is_refused_and_opens_nothing(
    pair, capsys, location, call
):
    a, b = pair
    a.redirect(location.format(a=a.port, b=b.port))
    with pytest.raises(reviewreq.ReviewError) as e:
        CALLS[call](a.provider, a.ctx)
    assert e.value.reason == reviewreq.REQUEST_FAILED
    assert a.items == {}
    assert b.requests == []
    assert len(a.requests) == 1
    out = capsys.readouterr()
    assert no_token(out.out + out.err + str(e.value) + repr(e.value) + repr(e.value.args))


def test_req462_token_stays_out_of_logs_and_other_origin_log(pair, capsys):
    a, b = pair
    a.redirect(f"{b.url}/x")
    with pytest.raises(reviewreq.ReviewError) as e:
        a.provider.find(a.ctx, "feature/x")
    assert a.requests[0]["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert "Authorization" not in repr(b.requests) and b.requests == []
    out = capsys.readouterr()
    assert "redirect to another origin refused" in out.out + out.err
    assert no_token(out.out + out.err + str(e.value) + repr(e.value))


def test_req462_trailing_slash_api_url_matches_its_own_origin(pair):
    a, _ = pair
    ctx = configure_slash(a)
    assert a.provider.find(ctx, "feature/x") is None
    assert len(a.requests) == 1


def configure_slash(host: ReviewHost) -> reviewreq.Ctx:
    return reviewreq.make_ctx("app", "o/r", host.url + "/")


@pytest.mark.parametrize(
    "a, b",
    [
        ("https://h.example/api", "https://h.example:443/x"),
        ("http://h.example/", "http://H.example:80/x"),
        ("HTTPS://h.example:8443", "https://h.example:8443/y"),
    ],
)
def test_req462_explicit_default_port_and_case_match_their_origin(a, b):
    assert reviewreq._origin(a) == reviewreq._origin(b)
    assert reviewreq._origin("https://h.example") != reviewreq._origin("http://h.example")
    assert reviewreq._origin("https://h.example") != reviewreq._origin("https://h.example:8443")
