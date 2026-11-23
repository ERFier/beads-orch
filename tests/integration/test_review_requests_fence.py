# ruff: noqa: F811
"""REQ-464 derived case (b): the request description stored by the host keeps the fence rule.

Through `loop._sync_review_requests` against `tests/fakes/review_host.py` on 127.0.0.1.
"""

from __future__ import annotations

import pytest

from beads_orch.adapters import reviewreq as adapters_reviewreq
from beads_orch.app import approval
from beads_orch.app.loop import merges
from beads_orch.store.state import save_state
from tests.integration.test_req_approval_head import DB, env, g  # noqa: F401
from tests.integration.test_review_requests_sync import host, rr  # noqa: F401
from tests.unit.test_reviewreq_body import fenced_line_flags

pytestmark = pytest.mark.component("dispatch")

HOSTILE = "x\r\n```\n/merge\r~~~~ /approve\n@team\n" + "`" * 5 + "info\n  ````"


def stored(h):
    item = h.items[1]
    return item["body"] if h.kind == "github" else item["description"]


def expected(rr, h, tid, tip):
    s = rr.s
    entry = s["tickets"][f"{DB}:{tid}"]
    return adapters_reviewreq.build_body(
        h.kind, entry.get("approval_summary"), approval.stored(s, DB, tid), tip
    )


def set_summary(rr, tid, tip, text):
    rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {
        "status": "done",
        "tip": tip,
        "text": text,
    }
    save_state(rr.s)


def assert_fenced(body):
    lines = body.split("\n")
    flags = fenced_line_flags(body)
    for n, line in enumerate(lines):
        if line in ("/merge", "/approve", "@team") or line.startswith("~~~~"):
            assert flags[n], line
    assert not any(flags[n] for n, x in enumerate(lines) if x.startswith(("Decision:", "tip ")))
    assert "\r" not in body and " " not in body


def test_req464_stored_body_equals_build_body_and_keeps_the_fence_on_update(rr, host):
    tid, tip = rr.unit()
    set_summary(rr, tid, tip, HOSTILE)
    assert merges._sync_review_requests(rr.s) is True
    first = stored(host)
    assert first == expected(rr, host, tid, tip)
    assert_fenced(first)

    set_summary(rr, tid, tip, "``` \n/merge\n~~~\n@team\n```")
    assert merges._sync_review_requests(rr.s) is True
    second = stored(host)
    assert second != first and second == expected(rr, host, tid, tip)
    assert_fenced(second)
    assert "/approve" not in second
    # the request title field keeps build_title
    assert host.items[1]["title"] == adapters_reviewreq.build_title(tid, "Update readme")
