from __future__ import annotations

import pytest

from beads_orch.app.pipeline import run as pipeline

from .entry_ctx import EntryContext

pytestmark = pytest.mark.req("REQ-150")

GOOD = {"version": "0.17.0", "tag": "v0.17.0", "change": "change-pipeline", "repo": "/work/repo"}


def _vals(**kw):
    return {**GOOD, **kw}


def test_render_plain_and_escaped_braces():
    assert pipeline.render("echo {change} {tag}", GOOD) == "echo change-pipeline v0.17.0"
    assert pipeline.render("{{x}} {repo} {version}", GOOD) == "{x} /work/repo 0.17.0"


def test_render_null_value_has_no_value():
    with pytest.raises(ValueError, match=r"\{tag\} has no value in this run"):
        pipeline.render("{tag}", _vals(tag=None))
    assert pipeline.render("no fields", _vals(tag=None)) == "no fields"


@pytest.mark.parametrize(
    "bad",
    [
        {"version": "1.0.0; touch pwned"},
        {"tag": "v9.9.9"},
        {"tag": "0.17.0"},
        {"change": "a b"},
        {"version": 5},
    ],
)
def test_render_unsafe_value(bad):
    name = next(iter(bad))
    with pytest.raises(ValueError, match=rf"\{{{name}\}} value is unsafe in a command"):
        pipeline.render("{" + name + "}", _vals(**bad))


def test_render_unsafe_repo():
    with pytest.raises(ValueError, match="repo path contains characters that are unsafe"):
        pipeline.render("{repo}", _vals(repo="/a b"))


@pytest.mark.parametrize(
    "tpl", ["{repo.__class__}", "{0}", "{}", "{change[0]}", "{change!r}", "{change:>9}"]
)
def test_render_rejects_lookups(tpl):
    with pytest.raises(ValueError, match="must be a plain name|unknown placeholder"):
        pipeline.render(tpl, GOOD)


def test_render_unknown_placeholder():
    with pytest.raises(ValueError, match="unknown placeholder"):
        pipeline.render("{other}", GOOD)


def test_values_exact_keys(tmp_path, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: tmp_path)
    ctx = EntryContext(
        "db", "command:x", "x", 0,
        {"version": "0.17.0", "tag": "v0.17.0", "name": "c", "title": "$(x)"},
        {}, {}, {}, None,
    )  # fmt: skip
    assert pipeline.values(ctx) == {
        "version": "0.17.0",
        "tag": "v0.17.0",
        "change": "c",
        "repo": str(tmp_path),
    }
    ctx.entry.clear()
    v = pipeline.values(ctx)
    assert v["version"] is None and v["tag"] is None and v["change"] is None
