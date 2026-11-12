from __future__ import annotations

import importlib
import sys
from dataclasses import replace

import pytest

from beads_orch.app import (
    gitops,  # noqa: F401  (imported before the registry fixture runs)
    reviewreq,  # noqa: F401  (imported before the registry fixture runs)
)
from beads_orch.app.kinds import common as kinds  # noqa: F401  (imported before the registry fixture runs)
from beads_orch.platform import hooks  # noqa: F401  (imported before the registry fixture runs)


@pytest.fixture(autouse=True)
def registry():
    saved = list(hooks.FEATURES)
    saved_modules = dict(hooks._FEATURE_MODULES)
    hooks.FEATURES.clear()
    hooks._FEATURE_MODULES.clear()
    yield
    hooks.FEATURES[:] = saved
    hooks._FEATURE_MODULES.clear()
    hooks._FEATURE_MODULES.update(saved_modules)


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


def test_req686_fix_command_feature_registered(reload_restored):
    reload_restored(gitops)
    (f,) = [x for x in hooks.features() if x.name == "fix-command"]
    assert f.keys == ("repos.*.fix_command",)
    assert f.default_on is False
    assert f.docs.startswith("docs/guide/how/fix-command.md")


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"commands": ("Run",)}, "commands"),
        ({"commands": tuple(f"cmd{i}" for i in range(9))}, "commands"),
        ({"prompts": ("worker",)}, "prompts"),
        ({"tunes": ("general..wip_limit",)}, "tunes"),
        ({"tunes": tuple(f"general.k{i}" for i in range(17))}, "tunes"),
        ({"default_on": "yes"}, "default_on"),
    ],
)
def test_req338_malformed_new_field(changes, field):
    with pytest.raises(ValueError, match=rf"feature 'sample': {field}"):
        hooks.register_feature(feature(**changes))
    assert hooks.features() == []


def test_req338_default_on_without_keys():
    registered = hooks.register_feature(feature(default_on=True, keys=()))
    assert registered.keys == ()
    with pytest.raises(ValueError, match="feature 'other': keys"):
        hooks.register_feature(feature("other", keys=()))


def test_req338_plugin_feature_without_new_fields():
    f = hooks.register_feature(hooks.Feature("plug", "1.0", ("a.b",), "docs", "summary"))
    assert f.default_on is False
    assert f.tunes == f.commands == f.prompts == ()


def _snapshot_registries():
    """Copy every module-level dict and list of hooks, including the lists inside dicts."""
    saved = []
    for name, value in vars(hooks).items():
        if isinstance(value, dict):
            inner = {k: (v, list(v) if isinstance(v, list) else None) for k, v in value.items()}
            saved.append((name, value, inner))
        elif isinstance(value, list):
            saved.append((name, value, list(value)))
    return saved


def _restore_registries(saved):
    for _name, value, content in saved:
        if isinstance(value, dict):
            value.clear()
            for k, (v, inner) in content.items():
                value[k] = v
                if inner is not None:
                    v[:] = inner
        else:
            value[:] = content


def _restore_modules(names: list[str], saved: dict) -> None:
    """Put the saved modules back, in sys.modules and as their parent package's attribute.

    `from .platform import schedule` reads the attribute: a stale one hands later code a fresh
    copy with empty state (max_parallel 1), and a loop test then waits forever."""
    for n in names:
        sys.modules.pop(n, None)
    sys.modules.update(saved)
    for n, mod in saved.items():
        parent, _, leaf = n.rpartition(".")
        setattr(sys.modules[parent], leaf, mod)
    for n in saved:
        parent, _, leaf = n.rpartition(".")
        assert getattr(sys.modules[parent], leaf) is sys.modules[n], n


def test_req338_all_builtin_features(monkeypatch):
    names = [*hooks.BUILTIN_FEATURE_MODULES, "beads_orch.app.cli.common"]

    saved = {n: sys.modules.pop(n) for n in names if n in sys.modules}
    registries = _snapshot_registries()
    monkeypatch.setattr(
        hooks, "load_plugins", lambda *a, **k: pytest.fail("load_plugins must not run")
    )
    try:
        found = {f.name for f in hooks.builtin_features()}
    finally:
        _restore_modules(names, saved)
        _restore_registries(registries)
    assert {"team-config", "repo-config", "review-requests"} <= found


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("general.wip", ["a"]),
        ("repos.x.pipeline.steps", ["b"]),
        ("repos.x.pipeline", ["b"]),
        ("general.wip_limit", []),
        ("general", []),
        ("tune.me.deep", ["c"]),
    ],
)
def test_features_of_key(path, expected):
    feats = [
        feature("a", keys=("general.wip",)),
        feature("b", keys=("repos.*.pipeline",)),
        feature("c", keys=("zzz",), tunes=("tune.me",)),
    ]
    assert [f.name for f in hooks.features_of_key(path, feats)] == expected


def test_store_collection_not_configured(monkeypatch):
    names = [*hooks.BUILTIN_FEATURE_MODULES, "beads_orch.app.cli.common"]

    saved = {n: sys.modules.pop(n) for n in names if n in sys.modules}
    registries = _snapshot_registries()
    try:
        [feature] = [f for f in hooks.builtin_features() if f.name == "bd-maintenance"]
    finally:
        _restore_modules(names, saved)
        _restore_registries(registries)
    assert feature.default_on is False
    assert feature.docs.startswith("docs/guide/how/bd-maintenance.md")
    assert feature.keys == ("repos.*.bd_gc.every_h",)
