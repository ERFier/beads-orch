"""`[repos.<db>.architecture_review]` settings and the feature registration (ADR-0164, REQ-696)."""

from __future__ import annotations

import pytest

from beads_orch.app import archreview
from beads_orch.platform import hooks
from beads_orch.platform.config import Config, ConfigError, architecture_review

TEXT = """[workspace]
system_repo = "app"
{general}
[repos.app]
path = "app"
{table}
[roles.arch]
kind = "work"
[roles.talk]
kind = "plan"
"""


def _load(tmp_path, table="", general=""):
    path = tmp_path / "orch.toml"
    path.write_text(TEXT.format(table=table, general=general), encoding="utf-8")
    return Config().load(path)


def _table(body):
    return f"[repos.app.architecture_review]\n{body}\n"


@pytest.mark.req("REQ-696")
def test_req696_off_without_table(tmp_path):
    cfg = _load(tmp_path)
    assert architecture_review(cfg.repos["app"]) is None
    assert architecture_review({"architecture_review": {"on": []}}) is None


@pytest.mark.req("REQ-696")
def test_req696_defaults_when_on(tmp_path):
    cfg = _load(tmp_path, _table("every = 5"))
    assert architecture_review(cfg.repos["app"]) == {
        "every": 5,
        "on": [],
        "role": "arch",
        "target": "docs/architecture-target.md",
        "approval": "human",
    }
    assert _load(tmp_path, _table('on = ["debt"]\napproval = "repo"')).repos["app"]


@pytest.mark.parametrize(
    ("body", "key"),
    [
        ("every = 0", "architecture_review.every"),
        ("every = true", "architecture_review.every"),
        ('on = ["weekly"]', "architecture_review.on"),
        ('every = 5\nrole = "nobody"', "architecture_review.role"),
        ('every = 5\nrole = "talk"', "architecture_review.role"),
        ('every = 5\ntarget = "../x.md"', "architecture_review.target"),
        ('every = 5\ntarget = "/etc/x.md"', "architecture_review.target"),
        ('every = 5\napproval = "bot"', "architecture_review.approval"),
        ("every = 5\nweekly = 1", "architecture_review.weekly"),
    ],
)
@pytest.mark.req("REQ-696")
def test_req696_wrong_value_fails_load(tmp_path, body, key):
    with pytest.raises(ConfigError, match="app") as caught:
        _load(tmp_path, _table(body))
    assert key in str(caught.value)


@pytest.mark.req("REQ-696")
def test_req696_role_unchecked_while_off(tmp_path):
    _load(tmp_path, _table('role = "nobody"'))


@pytest.mark.req("REQ-696")
def test_req696_feature_registered_off_by_default():
    found = [f for f in hooks.builtin_features() if f.name == "architecture-review"]
    assert len(found) == 1
    assert found[0].default_on is False
    assert found[0].docs == "docs/guide/how/architecture-review.md"


@pytest.mark.req("REQ-696")
def test_req696_doctor_warns_without_journal(tmp_path):
    cfg = _load(tmp_path, _table("every = 5"), general="[general]\njournal = false")
    assert archreview._check(cfg) == ["architecture review has no gate trend data"]
    assert archreview._check(_load(tmp_path, _table("every = 5"))) == []
    assert archreview._check(_load(tmp_path, general="[general]\njournal = false")) == []
