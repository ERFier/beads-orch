"""Exercise the offline review host over real loopback HTTP using only urllib."""

from __future__ import annotations

import json
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

import pytest

from tests.fakes.review_host import ReviewHost

pytestmark = pytest.mark.component("review-requests")


@pytest.fixture(params=["github", "gitlab"])
def host(request):
    with ReviewHost(request.param) as server:
        assert urlsplit(server.url).hostname == "127.0.0.1"
        assert server._server.server_address[0] == "127.0.0.1"
        yield server
    assert not server._thread.is_alive()
    assert server._server.socket.fileno() == -1


def endpoint(host):
    return "/repos/acme/app" if host.kind == "github" else "/projects/" + quote("acme/app", safe="")


def call(host, path, method="GET", body=None, timeout=5):
    request = Request(  # noqa: S310 — host.url is the loopback-only fake
        host.url + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer test-token", "Content-Type": "application/json"},
        method=method,
    )
    # Ignore the operator's proxy configuration: every request goes to this loopback server.
    return build_opener(ProxyHandler({})).open(request, timeout=timeout)


def api(host, path, method="GET", body=None):
    with call(host, path, method, body) as response:
        return json.load(response)


def open_request(host, branch="feature/topic"):
    github = host.kind == "github"
    path = endpoint(host) + ("/pulls" if github else "/merge_requests")
    body = (
        {"head": branch, "base": "develop", "body": "Initial body"}
        if github
        else {
            "source_branch": branch,
            "target_branch": "develop",
            "description": "Initial body",
        }
    )
    return path, api(host, path, "POST", dict(body, title="Initial title"))


def test_request_round_trip(host):
    github = host.kind == "github"
    path, opened = open_request(host)
    number = opened["number" if github else "iid"]
    assert number == 1
    assert opened["title"] == "Initial title"
    assert opened["body" if github else "description"] == "Initial body"
    assert (opened["base"]["ref"] if github else opened["target_branch"]) == "develop"
    assert (opened["head"]["ref"] if github else opened["source_branch"]) == "feature/topic"
    url_key = "html_url" if github else "web_url"
    suffix = "pull/1" if github else "-/merge_requests/1"
    assert opened[url_key] == f"https://{host.kind}.com/acme/app/{suffix}"
    head = opened["head"]["sha"] if github else opened["sha"]
    assert head == "a" * 40

    # A second source branch must not leak into the filtered result.
    _, other = open_request(host, "other")
    assert other["number" if github else "iid"] == 2
    query = (
        {"head": "acme:feature/topic", "state": "open"}
        if github
        else {
            "source_branch": "feature/topic",
            "state": "opened",
        }
    )
    assert api(host, path + "?" + urlencode(query)) == [opened]
    query["state"] = "closed"
    assert api(host, path + "?" + urlencode(query)) == []

    item_path = f"{path}/{number}"
    body_key = "body" if github else "description"
    updated = api(
        host,
        item_path,
        "PATCH" if github else "PUT",
        {"title": "Revised title", body_key: "Revised body"},
    )
    assert updated["title"] == "Revised title"
    assert updated[body_key] == "Revised body"
    assert api(host, item_path) == updated

    host.set_head(number, "b" * 40)
    current = api(host, item_path)
    assert (current["head"]["sha"] if github else current["sha"]) == "b" * 40
    if github:
        host.add_review(number, "alice", "APPROVED", head)
        host.add_review(number, "alice", "CHANGES_REQUESTED", "b" * 40)
        host.add_review(number, "bob", "APPROVED", "b" * 40)
        reviews = api(host, item_path + "/reviews")
        assert reviews == [
            {"id": 1, "user": {"login": "alice"}, "state": "APPROVED", "commit_id": head},
            {
                "id": 2,
                "user": {"login": "alice"},
                "state": "CHANGES_REQUESTED",
                "commit_id": "b" * 40,
            },
            {
                "id": 3,
                "user": {"login": "bob"},
                "state": "APPROVED",
                "commit_id": "b" * 40,
            },
        ]
    else:
        assert api(host, item_path + "/approvals") == {"approved_by": []}
        host.approve(number, "alice")
        host.approve(number, "bob")
        assert api(host, item_path + "/approvals") == {
            "approved_by": [{"user": {"username": "alice"}}, {"user": {"username": "bob"}}]
        }


def test_permission_switch(host):
    for allowed in (True, False, True):
        host.set_permission(allowed)
        permissions = api(host, endpoint(host))["permissions"]
        if host.kind == "github":
            assert permissions == {"push": allowed}
        else:
            assert (permissions["project_access"]["access_level"] >= 30) == allowed
            assert permissions["group_access"] is None


@pytest.mark.parametrize("failure", ["status", "timeout", "oversize", "malformed", "foreign_url"])
def test_failure_modes(host, failure):
    path, opened = open_request(host)
    path += "/1"
    if failure == "status":
        host.fail(503)
        with pytest.raises(HTTPError) as exc:
            api(host, path)
        assert exc.value.code == 503
        exc.value.close()
    elif failure == "timeout":
        host.fail("timeout", delay=0.2)
        with pytest.raises(TimeoutError):
            with call(host, path, timeout=0.01) as response:
                response.read()
    elif failure == "oversize":
        host.oversize()
        with call(host, path) as response:
            body = response.read()
        assert len(body) == 2 * 1024 * 1024
        assert isinstance(json.loads(body), str)
    elif failure == "malformed":
        host.malformed()
        with pytest.raises(json.JSONDecodeError):
            api(host, path)
    else:
        host.foreign_url()
        url_key = "html_url" if host.kind == "github" else "web_url"
        assert api(host, path)[url_key] == "https://evil.example/x"
    host.reset_failures()
    assert api(host, path) == opened


def test_request_log(host):
    path, _ = open_request(host)
    query = (
        {"head": "acme:feature/topic", "state": "open"}
        if host.kind == "github"
        else {
            "source_branch": "feature/topic",
            "state": "opened",
        }
    )
    api(host, path + "?" + urlencode(query))
    assert len(host.requests) == 2
    for entry, method, expected_query in zip(
        host.requests,
        ("POST", "GET"),
        ({}, {key: [value] for key, value in query.items()}),
        strict=True,
    ):
        assert entry["method"] == method
        assert entry["path"] == urlsplit(host.url).path + path
        assert entry["query"] == expected_query
        assert entry["headers"]["Authorization"] == "Bearer test-token"
