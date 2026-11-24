# ruff: noqa: F811
"""REQ-464 derived case (c): hostile summaries in opened and updated review request descriptions."""

from __future__ import annotations

import re

import pytest

from beads_orch.app.loop import merges
from beads_orch.store.state import save_state
from tests.integration.test_req_approval_head import DB, env, g  # noqa: F401
from tests.integration.test_review_requests_sync import edited, host, opened, rr  # noqa: F401
from tests.unit.test_reviewreq_body import fenced_line_flags

pytestmark = pytest.mark.component("dispatch")

LAZY = re.compile(r"^```.+?\n```$", re.M | re.S)
FIRST = "```\n/merge\n~~~\n/approve\n````\n   ```\n> /merge"
SECOND = "text\n```\n/label ~x\r\n\u2028/merge\n```"


def description(h):
    return h.items[1]["body" if h.kind == "github" else "description"]


def check(text):
    lines = text.split("\n")
    start = next(n for n, x in enumerate(lines) if x.startswith("`"))
    close = lines.index(lines[start], start + 1)
    inner = lines[start + 1 : close]
    assert inner and all(x.startswith("| ") for x in inner)  # (a)
    fenced_line_flags(text)
    assert not [x for x in LAZY.sub("", text).split("\n") if x.startswith("/")]  # (c)


def summary(rr, tid, tip, text):
    rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {
        "status": "done",
        "tip": tip,
        "text": text,
    }
    save_state(rr.s)


def test_req464_c_open_and_update_keep_the_prefix(rr, host):
    tid, tip = rr.unit()
    summary(rr, tid, tip, FIRST)
    assert merges._sync_review_requests(rr.s) is True
    check(description(host))
    first = description(host)
    summary(rr, tid, tip, SECOND)
    assert merges._sync_review_requests(rr.s) is True
    assert len(opened(host)) == 1 and len(edited(host)) == 1
    assert description(host) != first and "| /label ~x" in description(host)
    check(description(host))


def test_req464_c_summary_arriving_later_is_prefixed(rr, host):
    tid, tip = rr.unit()
    rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {"status": "pending", "tip": tip}
    save_state(rr.s)
    merges._sync_review_requests(rr.s)
    assert "No summary is available." in description(host)
    summary(rr, tid, tip, "```\n/merge")
    assert merges._sync_review_requests(rr.s) is True
    assert len(edited(host)) == 1
    check(description(host))
    assert "| /merge" in description(host)
