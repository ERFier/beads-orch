"""Bounds on provider data before orch uses it (ADR-0090 Decision 6, REQ-466)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import reviewreq

HEAD = "a" * 40
API = "https://api.github.com"


def raw(**kw):
    return {"number": 7, "url": "https://github.com/o/r/pull/7", "head": HEAD, **kw}


def test_valid_request_keeps_every_field():
    assert reviewreq.validate_request(raw(), API) == reviewreq.Request(
        7, "https://github.com/o/r/pull/7", HEAD
    )


@pytest.mark.parametrize("bad", [0, 10**9 + 1, "7", 7.0, True, None, -1], ids=repr)
def test_req466_number_out_of_bounds(bad):
    assert reviewreq.validate_request(raw(number=bad), API) is None


def test_number_bounds_are_inclusive():
    assert reviewreq.validate_request(raw(number=1), API) is not None
    assert reviewreq.validate_request(raw(number=10**9), API) is not None


@pytest.mark.parametrize("bad", ["abc123", "A" * 40, "a" * 39, "a" * 41, "", None, 5], ids=repr)
def test_req466_head_must_be_a_full_object_id(bad):
    assert reviewreq.validate_request(raw(head=bad), API) is None
    assert reviewreq.validate_approval({"head": bad}) is None


def test_sha256_head_is_accepted():
    assert reviewreq.validate_request(raw(head="b" * 64), API) is not None


def test_not_a_dict_is_none():
    assert reviewreq.validate_request([1], API) is None
    assert reviewreq.validate_approval("x") is None


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/o/r/pull/7",
        "https://evil.example/x",
        "https://github.com/" + "x" * 300,
        "https://github.com/a\x07b",
        "https://github.com/a b",
        "https://user:pw@github.com/o/r",
        "https://github.com:8443/o/r",
        "https://github.com.evil.example/o",
        "ftp://github.com/o",
        "",
        5,
    ],
    ids=repr,
)
def test_req466_url_dropped_but_request_kept(url, capsys):
    req = reviewreq.validate_request(raw(url=url), API)
    assert req == reviewreq.Request(7, None, HEAD)
    assert "provider field url dropped" in capsys.readouterr().out


def test_url_length_limit_is_300():
    ok = "https://github.com/" + "x" * (300 - len("https://github.com/"))
    assert reviewreq.validate_request(raw(url=ok), API).url == ok


@pytest.mark.parametrize(
    ("api", "url", "kept"),
    [
        ("https://api.github.com", "https://github.com/o/r/pull/1", True),
        ("https://api.github.com", "https://api.github.com/x", True),
        ("https://gitlab.com/api/v4", "https://gitlab.com/o/r/-/merge_requests/1", True),
        ("https://gitlab.example/api/v4", "https://api.gitlab.example/x", False),
        ("https://gitlab.example/api/v4", "https://gitlab.example/o", True),
        ("https://git.example", "https://github.com/o", False),
    ],
)
def test_url_host_is_the_api_host_or_without_api_prefix(api, url, kept):
    assert (reviewreq.validate_request(raw(url=url), api).url == url) is kept


def test_missing_url_is_not_logged(capsys):
    assert reviewreq.validate_request(raw(url=None), API) == reviewreq.Request(7, None, HEAD)
    assert "dropped" not in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["", "-x", ".x", "a b", "a/b", "é", "a" * 101, 5, None])
def test_req466_bad_login_is_dropped(bad, capsys):
    got = reviewreq.validate_approval({"head": HEAD, "approved_by": ["alice", bad]})
    assert got == reviewreq.Approval(HEAD, frozenset({"alice"}), frozenset())
    assert "approved_by" in capsys.readouterr().out


def test_good_logins_are_kept():
    names = ["a", "Bob_x.y-z", "a" * 100]
    got = reviewreq.validate_approval(
        {"head": HEAD, "approved_by": names, "changes_requested_by": ["carol"]}
    )
    assert got == reviewreq.Approval(HEAD, frozenset(names), frozenset({"carol"}))


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("https://h", "https://h:443", True),
        ("HTTPS://H/x", "https://h/y", True),
        ("https://h", "http://h", False),
        ("https://h", "https://h:8443", False),
        ("http://127.0.0.1:5", "http://127.0.0.1:6", False),
    ],
)
def test_req462_origin_comparison(a, b, same):
    assert (reviewreq._origin(a) == reviewreq._origin(b)) is same


@pytest.mark.parametrize("url", ["https://u:p@h/x", "ftp://h", "https:///x", "https://h:99999"])
def test_req462_origin_rejects(url):
    with pytest.raises(reviewreq.ReviewError) as e:
        reviewreq._origin(url)
    assert e.value.reason == reviewreq.REQUEST_FAILED


@pytest.mark.parametrize("path", ["//evil.example/x", "https://evil.example/x", "x"])
def test_req462_path_cannot_change_the_target(path, monkeypatch):
    from beads_orch.platform.config import C
    from tests.fakes.review_host import ReviewHost

    monkeypatch.setenv("ORCH_SECRET_REVIEW_TOKEN", "t")
    with ReviewHost("github") as h:
        table = {"provider": "github", "api_url": h.url, "token": {"secret": "review-token"}}
        monkeypatch.setattr(C, "repos", {"app": {"review_requests": table}}, raising=False)
        with pytest.raises(reviewreq.ReviewError) as e:
            reviewreq.make_ctx("app", "o/r", h.url).call("GET", path)
        assert e.value.reason == reviewreq.REQUEST_FAILED
        assert h.requests == []
