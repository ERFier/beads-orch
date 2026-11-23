"""GitHub and GitLab providers against the loopback fake host (ADR-0090, REQ-462, REQ-466)."""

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
TOKEN = "s3cr3t"  # noqa: S105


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
def host(request, monkeypatch):
    with ReviewHost(request.param) as h:
        h.ctx = configure(monkeypatch, request.param, h.url)
        h.provider = rr.hooks.REVIEW_PROVIDERS[request.param]()
        yield h


def test_find_open_update(host):
    p, ctx = host.provider, host.ctx
    assert p.find(ctx, "feature/x") is None
    req = p.open(ctx, "feature/x", "develop", "T", "B")
    assert (req.number, req.head) == (1, HEAD)
    assert p.find(ctx, "feature/x") == req
    assert p.find(ctx, "feature/other") is None
    assert p.update(ctx, req, "T2", "B2").number == 1
    assert host.items[1]["title"] == "T2"
    auth = {r["headers"].get("Authorization") for r in host.requests}
    assert auth == {f"Bearer {TOKEN}"}


def test_approval(host):
    p, ctx = host.provider, host.ctx
    req = p.open(ctx, "feature/x", "develop", "T", "B")
    assert p.approval(ctx, req) == reviewreq.Approval(HEAD, frozenset(), frozenset())
    if host.kind == "github":
        host.add_review(1, "alice", "APPROVED", HEAD)
        host.add_review(1, "bob", "APPROVED", "b" * 40)  # not the head
        host.add_review(1, "carol", "CHANGES_REQUESTED", HEAD)
        host.add_review(1, "dave", "APPROVED", HEAD)
        host.add_review(1, "dave", "CHANGES_REQUESTED", HEAD)  # latest per login wins
        want = reviewreq.Approval(HEAD, frozenset({"alice"}), frozenset({"carol", "dave"}))
    else:
        host.approve(1, "alice")
        want = reviewreq.Approval(HEAD, frozenset({"alice"}), frozenset())
    assert p.approval(ctx, req) == want
    host.set_head(1, "c" * 40)
    assert p.approval(ctx, req).head == "c" * 40
    if host.kind == "github":
        assert p.approval(ctx, req).approved_by == frozenset()


def test_access(host):
    assert host.provider.access(host.ctx) is None
    host.set_permission(False)
    assert host.provider.access(host.ctx) == "no push access"
    host.fail(500)
    assert host.provider.access(host.ctx) == reviewreq.REQUEST_FAILED


def test_gitlab_project_path_is_encoded_and_token_not_in_url(host):
    host.provider.open(host.ctx, "feature/x", "develop", "T", "B")
    assert all(
        TOKEN not in r["path"] and not r["query"].get("private_token") for r in host.requests
    )
    if host.kind == "gitlab":
        assert host.requests[0]["path"].startswith("/api/v4/projects/o%2Fr/")


def test_req466_url_on_another_host(host, capsys):
    host.foreign_url()
    req = host.provider.open(host.ctx, "feature/x", "develop", "T", "B")
    assert (req.number, req.url) == (1, None)
    assert "provider field url dropped" in capsys.readouterr().out


def test_url_on_the_api_host_is_kept(host):
    # the fake answers with github.com / gitlab.com URLs; accept them for those api hosts only
    host.provider.open(host.ctx, "feature/x", "develop", "T", "B")
    url = host.items[1]["html_url" if host.kind == "github" else "web_url"]
    api = "https://api.github.com" if host.kind == "github" else "https://gitlab.com/api/v4"
    req = reviewreq.validate_request({"number": 1, "url": url, "head": HEAD}, api)
    assert req is not None and req.url == url


def test_req466_oversized_answer(host):
    host.oversize()
    with pytest.raises(reviewreq.ReviewError) as e:
        host.provider.find(host.ctx, "feature/x")
    assert e.value.reason == reviewreq.NOT_UNDERSTOOD


def test_malformed_json_is_a_failed_request(host):
    host.malformed()
    with pytest.raises(reviewreq.ReviewError) as e:
        host.provider.find(host.ctx, "feature/x")
    assert e.value.reason == reviewreq.NOT_UNDERSTOOD


def test_req462_token_stays_out_of_the_log(host, capsys):
    host.fail(500)
    with pytest.raises(reviewreq.ReviewError) as e:
        host.provider.find(host.ctx, "feature/x")
    assert e.value.reason == reviewreq.REQUEST_FAILED
    out = capsys.readouterr().out
    assert TOKEN not in out and TOKEN not in str(e.value)
    assert f"app {host.kind} GET" in out and "500" in out
    assert host.requests[0]["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_unresolved_token_makes_no_request(host, monkeypatch):
    monkeypatch.delenv("ORCH_SECRET_REVIEW_TOKEN")
    monkeypatch.setattr(reviewreq.secrets, "_keyring", lambda: None)
    with pytest.raises(reviewreq.ReviewError) as e:
        host.provider.find(host.ctx, "feature/x")
    assert e.value.reason == reviewreq.TOKEN_UNRESOLVED
    assert host.requests == []


def test_redirect_to_another_host_is_not_followed(monkeypatch):
    hits: list[str] = []

    class Target(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.headers.get("Authorization", ""))
            self.send_error(200)

        def log_message(self, *a):
            pass

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{target.server_port}/x")
            self.end_headers()

        def log_message(self, *a):
            pass

    target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    source = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in (target, source)]
    for t in threads:
        t.start()
    try:
        ctx = configure(monkeypatch, "github", f"http://127.0.0.1:{source.server_port}")
        with pytest.raises(reviewreq.ReviewError) as e:
            ctx.call("GET", "/repos/o/r", None)
        assert e.value.reason == reviewreq.REQUEST_FAILED
        assert hits == []
    finally:
        for s in (target, source):
            s.shutdown()
            s.server_close()
        for t in threads:
            t.join()


def test_deeply_nested_answer_is_a_failed_request(monkeypatch):
    nested = b"[" * 100000 + b"]" * 100000

    class Deep(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(nested)))
            self.end_headers()
            self.wfile.write(nested)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Deep)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        ctx = configure(monkeypatch, "github", f"http://127.0.0.1:{server.server_port}")
        with pytest.raises(reviewreq.ReviewError) as e:
            reviewreq.GitHub().find(ctx, "feature/x")
    finally:
        server.shutdown()
        server.server_close()
    assert e.value.reason == reviewreq.NOT_UNDERSTOOD


def test_gitlab_find_ignores_a_merge_request_from_a_fork(monkeypatch):
    with ReviewHost("gitlab") as h:
        ctx = configure(monkeypatch, "gitlab", h.url)
        p = reviewreq.GitLab()
        req = p.open(ctx, "feature/x", "develop", "T", "B")
        h.items[1].update(source_project_id=7, target_project_id=7)
        h.items[2] = {**h.items[1], "iid": 2, "source_project_id": 99}
        h.items[1]["source_project_id"] = 99
        assert p.find(ctx, "feature/x") is None
        h.items[1]["source_project_id"] = 7
        assert p.find(ctx, "feature/x") == req


def test_github_approval_reads_every_review_page_and_fails_closed():
    pages: list[str] = []
    filler = [{"user": {"login": f"u{i}"}, "state": "COMMENTED"} for i in range(99)]
    approved = {"user": {"login": "alice"}, "state": "APPROVED", "commit_id": HEAD}
    changes = {"user": {"login": "alice"}, "state": "CHANGES_REQUESTED", "commit_id": HEAD}
    answers = {1: filler + [approved], 2: [changes]}

    def call(method, path, body=None):
        if path.endswith("/pulls/1"):
            return {"head": {"sha": HEAD}}
        pages.append(path)
        return answers[int(path.rsplit("page=", 1)[1])]

    req = reviewreq.Request(1, None, HEAD)
    result = reviewreq.GitHub().approval(reviewreq.Ctx("app", "o/r", "http://x", call), req)
    assert result.approved_by == frozenset() and result.changes_requested_by == {"alice"}
    assert len(pages) == 2

    def endless(method, path, body=None):
        return {"head": {"sha": HEAD}} if path.endswith("/pulls/1") else filler + [approved]

    with pytest.raises(reviewreq.ReviewError) as e:
        reviewreq.GitHub().approval(reviewreq.Ctx("app", "o/r", "http://x", endless), req)
    assert e.value.reason == reviewreq.NOT_UNDERSTOOD


def test_req462_redirect_to_another_origin_not_followed(monkeypatch, capsys):
    with ReviewHost("github") as a, ReviewHost("github") as b:
        ctx = configure(monkeypatch, "github", a.url)
        a.redirect(f"{b.url}/repos/o/other")
        with pytest.raises(reviewreq.ReviewError) as e:
            ctx.call("GET", "/repos/o/r?x=1")
        assert e.value.reason == reviewreq.REQUEST_FAILED
        assert b.requests == []
        out = capsys.readouterr().out
        assert "redirect to another origin refused" in out
        assert TOKEN not in out and str(b.url) not in out and "x=1" not in out


@pytest.mark.parametrize("scheme_host", ["https://127.0.0.1", "http://localhost"])
def test_req462_redirect_downgrade_not_followed(monkeypatch, scheme_host):
    with ReviewHost("github") as a:
        ctx = configure(monkeypatch, "github", a.url)
        a.redirect(f"{scheme_host}:{a._server.server_port}/x")
        with pytest.raises(reviewreq.ReviewError) as e:
            ctx.call("GET", "/repos/o/r")
        assert e.value.reason == reviewreq.REQUEST_FAILED
        assert len(a.requests) == 1


def test_same_origin_redirect_is_followed(monkeypatch):
    with ReviewHost("github") as a:
        ctx = configure(monkeypatch, "github", a.url)
        a.redirect("/repos/o/r2")
        assert ctx.call("GET", "/repos/o/r") == {"permissions": {"push": True}}
        assert [r["path"] for r in a.requests] == ["/repos/o/r", "/repos/o/r2"]
