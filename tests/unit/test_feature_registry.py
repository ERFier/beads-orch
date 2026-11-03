from __future__ import annotations

import importlib
from dataclasses import replace

import pytest

from beads_orch import hooks, kinds, reviewreq  # noqa: F401  (imported before the registry fixture runs)


@pytest.fixture(autouse=True)
def registry():
    saved = list(hooks.FEATURES)
    hooks.FEATURES.clear()
    yield
    hooks.FEATURES[:] = saved


@pytest.fixture
def reload_restored():
    """Reload a module and put the old module objects and hook registries back afterwards.

    A reload rebinds every class and function of the module; later tests in the same worker
    that imported the old ones would otherwise meet different objects (isinstance fails).
    """
    modules = {}
    registries = {
        n: (v, dict(v) if isinstance(v, dict) else list(v))
        for n in ("KINDS", "REVIEW_PROVIDERS", "STRATEGIES", "HOOKS", "CHANNELS")
        if isinstance(v := getattr(hooks, n, None), (dict, list))
    }

    def reload(mod):
        modules.setdefault(mod, dict(vars(mod)))
        importlib.reload(mod)

    yield reload
    for mod, ns in modules.items():
        vars(mod).clear()
        vars(mod).update(ns)
    for live, saved in registries.values():
        live.clear()
        live.update(saved) if isinstance(live, dict) else live.extend(saved)


def feature(name: str = "sample", **kw) -> hooks.Feature:
    values = {
        "name": name,
        "since": "1.2",
        "keys": ("roles.rank",),
        "docs": "docs",
        "summary": "summary",
    }
    values.update(kw)
    return hooks.Feature(**values)


def test_req338_register_keeps_order_and_copy():
    first = hooks.register_feature(feature("first"))
    second = hooks.register_feature(feature("second"))
    result = hooks.features()
    assert result == [first, second]
    result.clear()
    assert hooks.features() == [first, second]


def test_req338_duplicate():
    first = hooks.register_feature(feature())
    with pytest.raises(ValueError, match="feature 'sample'.*already registered"):
        hooks.register_feature(feature())
    assert hooks.features() == [first]


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"name": "Bad Name"}, "name"),
        ({"since": "soon"}, "since"),
        ({"since": ""}, "since"),
        ({"keys": ("roles..rank",)}, "keys"),
        ({"keys": ()}, "keys"),
        ({"keys": tuple(f"key{i}" for i in range(9))}, "keys"),
        ({"docs": ""}, "docs"),
        ({"docs": "line\nbreak"}, "docs"),
        ({"summary": ""}, "summary"),
        ({"check": 3}, "check"),
    ],
)
def test_req338_malformed(changes, field):
    with pytest.raises(ValueError, match=rf"feature .*: {field}"):
        hooks.register_feature(replace(feature(), **changes))
    assert hooks.features() == []


@pytest.mark.parametrize(
    ("raw", "path", "expected"),
    [
        ({"roles": {"rank": "x"}}, "roles.rank", True),
        ({}, "roles.rank", False),
        ({"repos": {"a": {"pipeline": {}}, "b": {}}}, "repos.*.pipeline", True),
        ({"repos": {"a": {"pipeline": {"steps": []}}}}, "repos.*.pipeline.steps", True),
        ({"notify": {"ntfy_url": "url"}}, "notify.ntfy_url.x", False),
        ({}, "*", False),
        ({"roles": {"enabled": False}}, "roles.enabled", True),
    ],
)
def test_req338_has_key(raw, path, expected):
    assert hooks.has_key(raw, path) is expected


def test_model_tiers_registered_with_its_keys(reload_restored):
    reload_restored(kinds)
    (f,) = [x for x in hooks.features() if x.name == "model-tiers"]
    assert f.keys == ("tools.*.tier", "roles.*.tier")


def test_review_requests_registered_with_its_keys(reload_restored):
    reload_restored(reviewreq)
    (f,) = [x for x in hooks.features() if x.name == "review-requests"]
    assert f.since == "0.47.0" and f.keys == ("repos.*.review_requests",)
