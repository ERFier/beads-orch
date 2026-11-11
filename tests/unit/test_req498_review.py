"""The review, approval, question and threat-model mechanisms are registered (REQ-498)."""

from __future__ import annotations

from beads_orch.platform import hooks

PAGES = {
    "review": "docs/guide/how/review.md",
    "merge-approval": "docs/guide/how/merge-approval.md",
    "questions": "docs/guide/how/questions-and-answers.md",
    "threat-modelling": "docs/guide/how/threat-modelling.md",
}


def test_req498_review_registered() -> None:
    found = {f.name: f for f in hooks.builtin_features()}
    for name, page in PAGES.items():
        feature = found[name]
        assert feature.default_on is True
        assert feature.docs.startswith(page)
        assert feature.since == "0.49.0"
    requests = found["review-requests"]
    assert requests.docs.startswith("docs/guide/how/review-requests.md")
    assert requests.since == "0.47.0"
    assert requests.keys == ("repos.*.review_requests",)
