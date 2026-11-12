"""Edge cases of the guide fields of hooks.Feature and of hooks.builtin_features()."""

from __future__ import annotations

import pytest

from beads_orch.platform import hooks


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


def test_default_on_must_be_a_real_bool():
    for bad in (1, "yes"):
        with pytest.raises(ValueError, match="default_on"):
            hooks.register_feature(feature(default_on=bad))
    assert hooks.features() == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tunes", ["general.wip_limit"]),
        ("commands", ["run"]),
        ("prompts", ["worker.md"]),
    ],
)
def test_list_instead_of_tuple_is_refused(field, value):
    with pytest.raises(ValueError, match=rf"feature 'sample': {field}"):
        hooks.register_feature(feature(**{field: value}))
    assert hooks.features() == []


def test_limits_are_inclusive():
    registered = hooks.register_feature(
        feature(
            tunes=tuple(f"general.k{i}" for i in range(16)),
            commands=tuple(f"cmd{i}" for i in range(8)),
            prompts=tuple(f"p{i}.md" for i in range(8)),
        )
    )
    assert (len(registered.tunes), len(registered.commands), len(registered.prompts)) == (16, 8, 8)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"prompts": tuple(f"p{i}.md" for i in range(9))}, "prompts"),
        ({"prompts": ("../x.md",)}, "prompts"),
        ({"prompts": ("x.MD",)}, "prompts"),
        ({"prompts": ("x.md\n",)}, "prompts"),
        ({"commands": ("-x",)}, "commands"),
        ({"commands": ("run x",)}, "commands"),
    ],
)
def test_malformed_names_are_refused(changes, field):
    with pytest.raises(ValueError, match=rf"feature 'sample': {field}"):
        hooks.register_feature(feature(**changes))


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"commands": tuple(f"cmd{i}" for i in range(9))}, "commands"),
        ({"prompts": ("../x.md",)}, "prompts"),
    ],
)
def test_failed_registration_leaves_registry_unchanged(changes, field):
    hooks.register_feature(feature("kept"), module="beads_orch.app.kinds.common")
    before = (hooks.features(), dict(hooks._FEATURE_MODULES))
    with pytest.raises(ValueError, match=rf"feature 'bad': {field}"):
        hooks.register_feature(feature("bad", **changes), module="beads_orch.app.kinds.common")
    assert (hooks.features(), dict(hooks._FEATURE_MODULES)) == before


def test_builtin_features_only_lists_builtin_modules():
    hooks.register_feature(feature("plugin-style"))
    hooks.register_feature(feature("foreign"), module="my_plugin.module")
    mine = hooks.register_feature(feature("builtin"), module=hooks.BUILTIN_FEATURE_MODULES[0])
    names = [f.name for f in hooks.builtin_features()]
    assert "builtin" in names and mine.name in names
    assert "plugin-style" not in names and "foreign" not in names


def test_builtin_features_is_idempotent():
    hooks.register_feature(feature("builtin"), module=hooks.BUILTIN_FEATURE_MODULES[0])
    first = hooks.builtin_features()
    count = len(hooks.features())
    assert hooks.builtin_features() == first
    assert len(hooks.features()) == count
