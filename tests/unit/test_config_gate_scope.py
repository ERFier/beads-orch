"""Config.load validation of the gate-scope and gate-target repo keys (ADR-0028)."""

from __future__ import annotations

import contextlib
import os
from types import SimpleNamespace

import pytest

from beads_orch.app import doctor
from beads_orch.platform.config import (
    Config,
    ConfigError,
    _check_gate_keys,
    _check_gate_target,
    _check_test_budget,
)
from tests.unit.test_config import write

WORK = "[roles.test]\nkind = 'work'\n"


def load(tmp_path, repo="", roles=WORK):
    p = write(tmp_path, repo=repo)
    p.write_text(p.read_text(encoding="utf-8") + roles, encoding="utf-8")
    return Config().load(p)


def fails(tmp_path, message, **kw):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, **kw)
    assert str(e.value) == message


def test_without_new_keys_loads(tmp_path):
    assert "gate_target_s" not in load(tmp_path, roles="").repos["sys"]


def test_valid_keys_load(tmp_path):
    repo = "integration_test_command = 'pytest -q'\ngate_target_s = 300\ngate_target_window = 5\n"
    assert load(tmp_path, repo=repo).repos["sys"]["gate_target_s"] == 300


@pytest.mark.req("REQ-176")
def test_req176_a_integration_test_command_not_a_string(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [repos.sys] integration_test_command must be a string, got ['pytest']",
        repo="integration_test_command = ['pytest']\n",
    )


@pytest.mark.req("REQ-176")
@pytest.mark.parametrize("value", ["0", "true", "'300'", "1.5"])
def test_req176_a_gate_target_s_invalid(tmp_path, value):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, repo=f"gate_target_s = {value}\n")
    assert str(e.value).startswith("orch.toml: [repos.sys] gate_target_s must be an integer >= 1")


@pytest.mark.req("REQ-176")
@pytest.mark.parametrize("target", ["", "gate_target_s = 300\n"])
def test_req176_a_gate_target_window_invalid(tmp_path, target):
    fails(
        tmp_path,
        "orch.toml: [repos.sys] gate_target_window must be an integer >= 1, got 0",
        repo=target + "gate_target_window = 0\n",
    )


@pytest.mark.req("REQ-176")
@pytest.mark.parametrize(
    ("repo", "roles", "got"),
    [
        ("gate_debt_role = 'nope'\n", WORK, "'nope'"),
        ("gate_debt_role = 3\n", WORK, "3"),
        ("gate_debt_role = 'rv'\n", "[roles.rv]\nkind = 'review'\n", "'rv'"),
        ("", "", "'test'"),
    ],
)
def test_req176_a_gate_debt_role_invalid(tmp_path, repo, roles, got):
    fails(
        tmp_path,
        'orch.toml: [repos.sys] gate_debt_role must name a role of kind "work" in [roles], '
        f"got {got}",
        repo="gate_target_s = 300\n" + repo,
        roles=roles,
    )


@pytest.mark.parametrize(("repo", "warned"), [("gate_debt_role = 'test'\n", True), ("", False)])
def test_gate_debt_role_set_loads_and_doctor_warns_it_is_ignored(tmp_path, repo, warned):
    cfg = load(tmp_path, repo="gate_target_s = 300\n" + repo)
    ctx = doctor.Context(cfg=cfg, config_error=None, repos=("sys",), tools=(), item="sys")
    messages = [r.message for r in doctor._gate_target(ctx)]
    assert ("gate_debt_role is ignored since the debt framework" in messages) is warned


@pytest.mark.req("REQ-176")
def test_req176_c_gate_debt_role_unchecked_without_target(tmp_path):
    assert load(tmp_path, repo="gate_debt_role = 'nope'\n").repos["sys"]["gate_debt_role"]


@pytest.mark.req("REQ-176")
def test_req176_a_gate_target_window_true_names_repo_and_key(tmp_path):
    fails(
        tmp_path,
        "orch.toml: [repos.sys] gate_target_window must be an integer >= 1, got True",
        repo="gate_target_window = true\n",
    )


@pytest.mark.req("REQ-176")
def test_req176_a_non_dict_repo_entries_are_skipped():
    repos = {"bad": 5, "worse": "x", "ok": {"gate_target_s": 300, "gate_debt_role": "test"}}
    _check_gate_keys({}, repos)
    _check_gate_target(repos, {"test": {"kind": "work"}})
    _check_test_budget({"bad": 5, "ok": {"test_budget_s": 1}})


@pytest.mark.req("REQ-182")
@pytest.mark.parametrize(
    ("repo", "message"),
    [
        ("", None),
        (
            'test_budget_s = 30\ntest_budget_e2e = 0\ntest_budget_e2e_group = "tests/e2e"\n',
            None,
        ),
        (
            "test_budget_s = 0\n",
            "orch.toml: [repos.sys] test_budget_s must be an integer >= 1, got 0",
        ),
        (
            "test_budget_s = true\n",
            "orch.toml: [repos.sys] test_budget_s must be an integer >= 1, got True",
        ),
        (
            'test_budget_s = "30"\n',
            "orch.toml: [repos.sys] test_budget_s must be an integer >= 1, got '30'",
        ),
        (
            "test_budget_e2e = -1\n",
            "orch.toml: [repos.sys] test_budget_e2e must be an integer >= 0, got -1",
        ),
        (
            "test_budget_e2e = true\n",
            "orch.toml: [repos.sys] test_budget_e2e must be an integer >= 0, got True",
        ),
        (
            'test_budget_e2e_group = ""\n',
            "orch.toml: [repos.sys] test_budget_e2e_group must be a non-empty string, got ''",
        ),
        (
            'test_budget_e2e_group = "  "\n',
            "orch.toml: [repos.sys] test_budget_e2e_group must be a non-empty string, got '  '",
        ),
        (
            'test_budget_e2e_group = ["tests/e2e"]\n',
            "orch.toml: [repos.sys] test_budget_e2e_group must be a non-empty string, got "
            "['tests/e2e']",
        ),
    ],
)
def test_req182_a_test_budget_keys(tmp_path, repo, message):
    if message is None:
        cfg = load(tmp_path, repo=repo)
        if not repo:
            assert not any(key.startswith("test_budget_") for key in cfg.repos["sys"])
        return
    fails(tmp_path, message, repo=repo)


@pytest.mark.req("REQ-751")
@pytest.mark.parametrize(
    ("repo", "key"),
    [
        ("base_gate_every = true\n", "base_gate_every"),
        ("base_gate_every = 0\n", "base_gate_every"),
        ("base_gate_every = '3'\n", "base_gate_every"),
        ("standalone_test_command = 5\n", "standalone_test_command"),
    ],
)
def test_req751_wrong_type_names_repo_and_key_and_reload_keeps_config(tmp_path, repo, key):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, repo=repo)
    assert f"[repos.sys] {key} must be" in str(e.value)
    good = write(tmp_path, repo="base_gate_every = 4\n")
    cfg = Config().load(good)
    old = os.stat(good).st_mtime_ns
    write(tmp_path, repo=repo)
    os.utime(good, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.repos["sys"]["base_gate_every"] == 4


@pytest.mark.req("REQ-751")
def test_req751_valid_values_load_and_unset_keys_stay_unset(tmp_path):
    repos = load(
        tmp_path, repo="standalone_test_command = 'pytest -q'\nbase_gate_every = 1\n"
    ).repos
    assert (repos["sys"]["standalone_test_command"], repos["sys"]["base_gate_every"]) == (
        "pytest -q",
        1,
    )
    plain = load(tmp_path, roles="").repos["sys"]
    assert "standalone_test_command" not in plain and "base_gate_every" not in plain


@pytest.mark.req("REQ-751")
def test_req751_doctor_gate_probes_standalone_test_command(monkeypatch):
    probed: list[str] = []

    def probe(db, tmp, script, timeout, out):
        probed.append(script)
        return 1, False

    class _Vcs:
        @contextlib.contextmanager
        def detached(self, base, unique=False):
            yield "/tmp/detached"

    monkeypatch.setattr(doctor.gate_adapter, "probe_gate", probe)
    monkeypatch.setattr(doctor, "base_of", lambda db: "main")
    monkeypatch.setattr(doctor, "vcs", lambda db: _Vcs())
    cfg = SimpleNamespace(
        repos={"sys": {"standalone_test_command": "no-such-prog-x -q"}},
        general={},
    )
    ctx = doctor.Context(cfg=cfg, config_error=None, repos=("sys",), tools=(), item="sys")
    (line,) = doctor._gate(ctx)
    assert (line.status, line.message) == (
        "fail",
        "no-such-prog-x not found after gate_setup (standalone_test_command)",
    )
    assert "no-such-prog-x" in probed[0]
