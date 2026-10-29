"""The opt-in feature configuration coverage doctor check (ADR-0065)."""

from __future__ import annotations

import pytest

from beads_orch import doctor, hooks
from beads_orch.config import Config
from beads_orch.doctor import Context, run


@pytest.fixture
def feature_context(tmp_path):
    saved = list(hooks.FEATURES)
    hooks.FEATURES.clear()
    config_path = tmp_path / "orch.toml"
    config_path.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\nlevel = "system"\n[roles]\n',
        encoding="utf-8",
    )
    cfg = Config().load(config_path)
    yield Context(cfg=cfg, config_error=None, repos=(), tools=())
    hooks.FEATURES[:] = saved


def add_feature(name="sample", **changes):
    fields = {
        "name": name,
        "since": "1.2",
        "keys": ("tools.cache",),
        "docs": "docs/cache.md",
        "summary": "cache support",
    }
    hooks.FEATURES.append(hooks.Feature(**{**fields, **changes}))


def test_req339_missing(feature_context):
    add_feature()
    [line] = run(feature_context, only=["config-coverage"])
    assert line.status == "warn"
    assert "sample (since 1.2)" in line.message and "cache support" in line.message
    assert "tools.cache" in line.hint and "docs/cache.md" in line.hint


def test_req339_not_applicable(feature_context):
    add_feature(applies=lambda cfg: False)
    [line] = run(feature_context, only=["config-coverage"])
    assert line.status == "ok"
    assert line.message == "0 features set up, 1 not applicable"


def test_req339_ok_counts(feature_context):
    add_feature("ready", configured=lambda cfg: True)
    add_feature("skip", applies=lambda cfg: False)
    [line] = run(feature_context, only=["config-coverage"])
    assert line.message == "1 features set up, 1 not applicable"


def test_req339_never_fail(feature_context):
    add_feature("missing")
    add_feature(
        "inconsistent", keys=("roles",), configured=lambda cfg: True, check=lambda cfg: ["bad"]
    )
    add_feature("raising", configured=lambda cfg: (_ for _ in ()).throw(RuntimeError("boom")))
    got = run(feature_context, only=["config-coverage"])
    assert all(line.status in {"ok", "warn"} for line in got)
    assert all(
        line.status in {"ok", "warn"}
        for line in doctor.run(feature_context, only=["config-coverage"])
    )


def test_req340_check_problems(feature_context):
    checked = []
    add_feature(
        "configured",
        configured=lambda cfg: True,
        check=lambda cfg: checked.append(True) or ["one", "two"],
    )
    add_feature(
        "not-configured", configured=lambda cfg: False, check=lambda cfg: pytest.fail("called")
    )
    got = run(feature_context, only=["config-coverage"])
    assert [line.message for line in got] == [
        "configured: one",
        "configured: two",
        "not-configured (since 1.2) is not set up: cache support",
    ]
    assert checked == [True]


@pytest.mark.parametrize(
    "broken",
    [
        {"configured": lambda cfg: (_ for _ in ()).throw(KeyError("oops"))},
        {"applies": lambda cfg: "yes"},
        {"configured": lambda cfg: True, "check": lambda cfg: [1]},
    ],
)
def test_req340_contained(feature_context, broken):
    add_feature("broken", **{"configured": lambda cfg: True, **broken})
    add_feature("valid", configured=lambda cfg: True, check=lambda cfg: ["still runs"])
    got = run(feature_context, only=["config-coverage"])
    assert got[0].status == "warn" and "broken" in got[0].message
    if "configured" in broken and "check" not in broken:
        assert "KeyError" in got[0].message
    assert got[1].message == "valid: still runs"


def test_req339_cleaned(feature_context):
    add_feature(summary="cache\x1b support")
    [line] = run(feature_context, only=["config-coverage"])
    assert "cache? support" in line.message


def test_registered_after_role_catalog():
    names = [check.name for check in doctor._BUILTINS]
    assert names.index("config-coverage") == names.index("role-catalog") + 1
    assert next(check for check in doctor._BUILTINS if check.name == "config-coverage").doc
