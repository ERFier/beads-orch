"""Stage backend selection and shared option validation (REQ-387)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import gatebackends
from beads_orch.platform import hooks
from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write


def test_req387_unknown_stage(tmp_path):
    with pytest.raises(ConfigError) as exc:
        Config().load(write(tmp_path, repo='gate_backends = {merge = "shell"}'))
    message = str(exc.value)
    for text in ("repos.sys", "merge", "attempt", "integration", "base", "release"):
        assert text in message


def test_req387_duplicate_name(tmp_path):
    with pytest.raises(ConfigError, match=r"repos\.sys.*duplicate.*shell"):
        Config().load(write(tmp_path, repo='gate_backends = {base = ["shell", "shell"]}'))


@pytest.mark.parametrize(
    ("repo", "bad_key"),
    [
        ("gate_backends = {base = []}", "base"),
        ('gate_backends = {base = ["shell", 1]}', "base"),
        ('gate_backends = {base = "Dagger!"}', "Dagger!"),
        ("gate_backends = {base = 1}", "base"),
        *[
            (f"gate_backend_options = {{dagger = {{{option} = {value}}}}}", option)
            for option, value in (
                ("definition", '"Makefile"'),
                ("definition", '[""]'),
                ("poll_s", "4"),
                ("poll_s", "3601"),
                ("poll_s", "true"),
                ("queue_timeout_s", "0"),
                ("max_runs_per_day", "-1"),
                ("fallback", '"pass"'),
                ("rerun", '"yes"'),
            )
        ],
    ],
)
def test_req387_rejected_shapes(tmp_path, repo, bad_key):
    with pytest.raises(ConfigError) as exc:
        Config().load(write(tmp_path, repo=repo))
    assert "repos.sys" in str(exc.value)
    assert bad_key in str(exc.value)


def test_req387_valid_table(tmp_path):
    cfg = Config().load(
        write(
            tmp_path,
            repo="""
[repos.sys.gate_backends]
attempt = "shell"
base = ["shell", "dagger"]
release = "dagger"
[repos.sys.gate_backend_options.dagger]
definition = ["dagger.json", ".dagger/**"]
poll_s = 30
queue_timeout_s = 3600
max_runs_per_day = 20
fallback = "ask"
rerun = true
""",
        )
    )
    assert cfg.stage_backends("sys", "attempt") == ["shell"]
    assert cfg.stage_backends("sys", "base") == ["shell", "dagger"]
    assert cfg.stage_backends("sys", "release") == ["dagger"]
    assert cfg.stage_backends("sys", "integration") == ["shell"]
    assert cfg.backend_options("sys", "dagger") == {
        "definition": ["dagger.json", ".dagger/**"],
        "poll_s": 30,
        "queue_timeout_s": 3600,
        "max_runs_per_day": 20,
        "fallback": "ask",
        "rerun": True,
    }
    assert cfg.backend_options("sys", "shell") == {}


def test_req387_no_table(tmp_path):
    cfg = Config().load(write(tmp_path))
    for stage in ("attempt", "integration", "base", "release"):
        assert cfg.stage_backends("sys", stage) == ["shell"]
    assert cfg.backend_options("sys", "shell") == {}


def test_req387_feature_registration(tmp_path, monkeypatch):
    assert gatebackends.hooks is hooks
    features = [feature for feature in hooks.features() if feature.name == "gate-backends"]
    assert len(features) == 1
    feature = features[0]
    assert feature.since == "0.46"
    assert hooks.FEATURE_SINCE_RE.fullmatch(feature.since)
    assert feature.keys == ("repos.*.gate_backends", "repos.*.gate_backend_options")
    assert feature.configured is not None
    assert feature.applies is not None
    cfg = Config().load(write(tmp_path))
    assert feature.configured(cfg) is False
    cfg = Config().load(write(tmp_path, repo='gate_backends = {base = "shell"}'))
    assert feature.configured(cfg) is True
    monkeypatch.setattr(hooks, "GATE_BACKENDS", {"shell": object})
    assert feature.applies(cfg) is False
    monkeypatch.setitem(hooks.GATE_BACKENDS, "dagger", object)
    assert feature.applies(cfg) is True
