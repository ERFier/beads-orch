from __future__ import annotations

import builtins
import hashlib
import json
import os
import subprocess
import time
from dataclasses import asdict

import pytest

from beads_orch.app import approval
from beads_orch.app.approval import Inputs, Policy, decide
from beads_orch.core import approval as core_approval
from beads_orch.core.approval import FACTORS, Decision, FileStat


def test_in_dir():
    assert core_approval._in_dir("docs/adr/0001.md", "docs/adr/")
    assert not core_approval._in_dir("docs/adrx/a.md", "docs/adr")
    assert core_approval._in_dir("docs/adr", "./docs/adr")
    assert not core_approval._in_dir("docs/adr/a.md", "")
    assert not core_approval._in_dir("a.md", "./")


def test_is_manifest():
    assert core_approval._is_manifest("a/b/requirements-dev.txt")
    assert core_approval._is_manifest("go.mod")
    assert not core_approval._is_manifest("pyproject.toml.bak")


def test_is_test_and_code():
    assert core_approval._is_test("tests/unit/x.py")
    assert core_approval._is_test("src/foo_test.go")
    assert core_approval._is_test("conftest.py")
    assert not core_approval._is_test("src/foo.py")
    assert not core_approval._is_code("tests/x.py")
    assert core_approval._is_code("src/A.PY")
    assert not core_approval._is_code("README.md")


def test_req132_c_clean():
    assert core_approval.clean("a\x1b[2Jb\r\n\tc‮​\x00") == "a?[2Jb\n c???"


ENTRY = {
    "v": 1,
    "human": True,
    "score": 55,
    "threshold": 40,
    "rules": ["adr-dir:docs/adr"],
    "contributions": [["contract-files", 25], ["diff-size", 18], ["review-rounds", 10]],
    "error": None,
}


def test_decision_text_example():
    assert core_approval.decision_text(ENTRY) == (
        "score 55/40; rules: adr-dir:docs/adr; "
        "top: contract-files 25, diff-size 18, review-rounds 10"
    )


def test_decision_text_no_rule_no_top():
    e = dict(ENTRY, rules=[], contributions=[])
    assert core_approval.decision_text(e) == "score 55/40; rules: none"


def test_decision_text_top_three_and_multiple_rules():
    e = dict(
        ENTRY, rules=["label:a", "path:b"], contributions=[["a", 4], ["b", 3], ["c", 2], ["d", 1]]
    )
    assert (
        core_approval.decision_text(e) == "score 55/40; rules: label:a, path:b; top: a 4, b 3, c 2"
    )


def test_decision_text_error():
    e = dict(ENTRY, score=None, error="git failed")
    assert core_approval.decision_text(e) == (
        "score unavailable (git failed); rules: inputs-unavailable:git failed"
    )


def test_req134_b_decision_text_cleans_rules():
    e = dict(ENTRY, rules=["path:\x1b[2J"])
    assert "\x1b" not in core_approval.decision_text(e)
    assert "path:?[2J" in core_approval.decision_text(e)


DIRS = (("adr-dir", "docs/adr"), ("security-dir", "docs/security"), ("schemas-dir", "schemas"))


OLD_RULES = (
    "label",
    "path",
    "diff-size",
    "adr-dir",
    "security-dir",
    "schemas-dir",
    "orch-toml",
    "loaded-file",
    "gate-definition",
    "inputs-unavailable",
)
OLD_FACTORS = (
    "labels",
    "paths",
    "contract-files",
    "dependency-manifest",
    "diff-size",
    "review-rounds",
    "send-backs",
    "flaky-gate",
    "untested-code",
)


def pol(**kw) -> Policy:
    base = dict(
        threshold=40,
        labels=("security-sensitive",),
        paths=(),
        max_diff_lines=400,
        contract_dirs=DIRS,
        config_files=("orch.toml",),
    )
    base.update(kw)
    return Policy(**base)


def inp(files=(), labels=(), rounds=0, sendbacks=0, flaky=False, seen_only=()) -> Inputs:
    fs = tuple(FileStat(p, n, n == 0) if isinstance(p, str) else p for p, n in files)
    return Inputs(
        "t", "m", frozenset(labels), fs, rounds, sendbacks, flaky, seen_only=frozenset(seen_only)
    )


def points(d: Decision) -> dict[str, int]:
    return dict(d.contributions)


def test_nothing_matches():
    d = decide(inp([("README.md", 12)]), pol())
    assert d == Decision(False, 0, 40, (), ())
    assert d.error is None


def test_label_rule_sorted_and_factor():
    cfg = pol(labels=("b", "a", "z"))
    d = decide(inp(labels={"a", "b", "other"}), cfg)
    assert d.rules == ("label:a", "label:b")
    assert d.human and points(d) == {"labels": 40}


def test_seen_only_label_is_printed_with_seen_and_scores_once():
    name = "security-sensitive"
    d = decide(inp(labels={name}, seen_only={name}), pol())
    assert d.rules == ("label:security-sensitive (seen)",)
    assert d.human and points(d) == {"labels": 40}
    d = decide(inp(labels={name}), pol())
    assert d.rules == ("label:security-sensitive",)


def test_seen_and_current_labels_mixed_sorted_with_40_points_once():
    d = decide(inp(labels={"a", "b"}, seen_only={"b"}), pol(labels=("b", "a")))
    assert d.rules == ("label:a", "label:b (seen)")
    assert points(d) == {"labels": 40}


def test_seen_only_name_not_configured_gives_no_rule():
    d = decide(inp(labels={"other"}, seen_only={"other"}), pol())
    assert d.rules == () and not d.human


def test_rules_and_factors_are_unchanged():
    assert core_approval.RULES == OLD_RULES
    assert FACTORS == OLD_FACTORS


@pytest.mark.req("REQ-275")
@pytest.mark.parametrize(
    ("loaded", "path", "rule"),
    [
        (
            ("file", "plugins/notify_team.py"),
            "plugins/notify_team.py",
            "loaded-file:plugins/notify_team.py",
        ),
        (("dir", "prompts"), "prompts/worker.md", "loaded-file:prompts"),
    ],
    ids=("Plugin file changed", "Prompt override changed"),
)
def test_req275_loaded_file_rule(loaded, path, rule):
    d = decide(inp([(path, 3)]), pol(loaded=(loaded,)))
    assert d.human
    assert d.rules == (rule,)
    assert "contract-files" in dict(d.contributions)


def test_req275_loaded_file_matches_exact_files_and_directories():
    file_cfg = pol(loaded=(("file", "plugins/notify_team.py"),))
    dir_cfg = pol(loaded=(("dir", "prompts"),))
    baseline = decide(inp([("src/x.py", 1)]), pol())
    assert decide(inp([("src/x.py", 1)]), file_cfg) == baseline
    assert decide(inp([("plugins/notify_team.py.bak", 1)]), file_cfg).rules == ()
    assert decide(inp([("prompts2/x.md", 1)]), dir_cfg).rules == ()
    two = decide(inp([("prompts/a.md", 1), ("prompts/b.md", 1)]), dir_cfg)
    assert two.rules == ("loaded-file:prompts",)
    ordered = decide(
        inp([("orch.toml", 1), ("plugins/notify_team.py", 1)]),
        pol(loaded=(("file", "plugins/notify_team.py"),)),
    )
    assert ordered.rules == ("orch-toml:orch.toml", "loaded-file:plugins/notify_team.py")


def test_path_rule_config_order_and_star_crosses_slash():
    cfg = pol(paths=("zzz/*", "src/beads_orch/*", "*.py", "src/*"))
    d = decide(inp([("src/beads_orch/sub/x.py", 1)]), cfg)
    assert d.rules == ("path:src/beads_orch/*", "path:*.py", "path:src/*")
    assert points(d)["paths"] == 30


def test_diff_size_rule():
    d = decide(inp([("a.md", 300), ("b.md", 101)]), pol())
    assert d.rules == ("diff-size:401>400",) and d.human
    assert decide(inp([("a.md", 400)]), pol()).rules == ()


@pytest.mark.parametrize(
    "path,rule",
    [
        ("docs/adr/0001.md", "adr-dir:docs/adr"),
        ("docs/security/x.md", "security-dir:docs/security"),
        ("schemas/a.json", "schemas-dir:schemas"),
    ],
)
def test_contract_dir_rules(path, rule):
    d = decide(inp([(path, 1)]), pol())
    assert d.rules == (rule,) and d.human
    assert points(d) == {"contract-files": 25}


def test_contract_dir_normalised_and_config_order():
    cfg = pol(contract_dirs=(("schemas-dir", "./schemas/"), ("adr-dir", "docs/adr/")))
    d = decide(inp([("docs/adr/a.md", 1), ("schemas/b.json", 1)]), cfg)
    assert d.rules == ("schemas-dir:schemas", "adr-dir:docs/adr")


def test_orch_toml_rule():
    cfg = pol(config_files=("orch.toml", "ops/orch.toml"))
    d = decide(inp([("ops/orch.toml", 1)]), cfg)
    assert d.rules == ("orch-toml:ops/orch.toml",)
    assert points(d) == {"contract-files": 25}
    assert decide(inp([("sub/orch.toml", 1)]), cfg).rules == ()


def test_contract_files_counted_once():
    d = decide(inp([("docs/adr/a.md", 1), ("orch.toml", 1)]), pol())
    assert points(d) == {"contract-files": 25}
    assert len(d.rules) == 2


def test_dependency_manifest_factor():
    d = decide(inp([("pyproject.toml", 1), ("requirements-dev.txt", 1)]), pol())
    assert d.rules == () and points(d) == {"dependency-manifest": 20}
    assert not d.human


@pytest.mark.parametrize("lines,expected", [(24, 0), (25, 1), (750, 30), (10000, 30)])
def test_diff_size_factor(lines, expected):
    d = decide(inp([("a.md", lines)]), pol(max_diff_lines=10**6))
    assert points(d).get("diff-size", 0) == expected


def test_review_rounds_factor_and_cap():
    assert points(decide(inp(rounds=1), pol())) == {"review-rounds": 5}
    assert points(decide(inp(rounds=4), pol())) == {"review-rounds": 15}


def test_sendbacks_factor_and_cap():
    assert points(decide(inp(sendbacks=1), pol())) == {"send-backs": 10}
    assert points(decide(inp(sendbacks=3), pol())) == {"send-backs": 20}


def test_flaky_factor():
    assert points(decide(inp(flaky=True), pol())) == {"flaky-gate": 10}


def test_untested_code_factor():
    assert points(decide(inp([("src/a.py", 1)]), pol())) == {"untested-code": 10}
    d = decide(inp([("src/a.py", 1), ("tests/test_a.py", 1)]), pol())
    assert "untested-code" not in points(d)
    assert "untested-code" not in points(decide(inp([("tests/test_a.py", 1)]), pol()))


def test_binary_file_counts_for_path_rules():
    d = decide(inp([("docs/security/logo.png", 0)]), pol(paths=("docs/*",)))
    assert d.rules == ("path:docs/*", "security-dir:docs/security")


def test_contributions_order_ties_by_factors():
    d = decide(
        inp(
            [("docs/adr/a.md", 1), ("pyproject.toml", 1)], labels={"security-sensitive"}, flaky=True
        ),
        pol(),
    )
    assert d.contributions == (
        ("labels", 40),
        ("contract-files", 25),
        ("dependency-manifest", 20),
        ("flaky-gate", 10),
    )
    tie = decide(inp(sendbacks=1, flaky=True), pol())
    assert tie.contributions == (("send-backs", 10), ("flaky-gate", 10))
    assert [n for n, _ in tie.contributions] == sorted(
        (n for n, _ in tie.contributions), key=FACTORS.index
    )


def test_scenario_small_docs_change():
    d = decide(inp([("README.md", 12)]), pol())
    assert (d.human, d.score, d.rules, d.contributions) == (False, 0, (), ())


def test_scenario_security_sensitive_ticket():
    d = decide(inp([("README.md", 1)], labels={"security-sensitive"}), pol(threshold=1000))
    assert d.rules == ("label:security-sensitive",)
    assert points(d) == {"labels": 40} and d.human


def test_scenario_rework_raises_the_score():
    d = decide(inp([("src/a.py", 400)], rounds=2, sendbacks=1), pol())
    assert d.rules == ()
    assert points(d) == {
        "diff-size": 16,
        "review-rounds": 10,
        "send-backs": 10,
        "untested-code": 10,
    }
    assert d.score == 46 and d.human
    # "at or above": a score equal to the threshold waits, one below it does not
    assert decide(inp([("src/a.py", 400)], rounds=2, sendbacks=1), pol(threshold=46)).human
    assert not decide(inp([("src/a.py", 400)], rounds=2, sendbacks=1), pol(threshold=47)).human


def test_req127_a_decide_is_pure(monkeypatch):
    i = inp([("src/a.py", 500), ("docs/adr/a.md", 3)], labels={"security-sensitive"}, rounds=1)
    cfg = pol()
    first = decide(i, cfg)

    def boom(*a, **k):
        raise AssertionError("I/O in decide")

    monkeypatch.setattr(builtins, "open", boom)
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(os.environ.__class__, "__getitem__", boom)
    monkeypatch.setattr(time, "time", boom)
    assert decide(i, cfg) == first == decide(i, cfg)


def test_req127_d_rule_strings_from_config():
    evil = "docs/adr/$(rm -rf).md"
    d = decide(inp([(evil, 1)]), pol())
    assert d.rules == ("adr-dir:docs/adr",)
    assert all("rm -rf" not in r for r in d.rules)
    assert approval.decide is decide


@pytest.mark.req("REQ-275")
@pytest.mark.parametrize("path", ["prompts/\x1b[2J.md", "prompts/../etc/x", "prompts/a/../b.md"])
def test_req275_rule_carries_no_diff_text(path):
    d = decide(inp([(path, 1)]), pol(loaded=(("dir", "prompts"),)))
    assert d.rules == ("loaded-file:prompts",)
    assert d.human
    assert "contract-files" in dict(d.contributions)


@pytest.mark.req("REQ-275")
def test_req275_fingerprint_changes_with_loaded():
    plain = approval.fingerprint("tip", pol(loaded=()))
    loaded = approval.fingerprint("tip", pol(loaded=(("file", "plugins/a.py"),)))
    assert plain["tip"] == loaded["tip"]
    assert plain["config"] != loaded["config"]


@pytest.mark.req("REQ-275")
def test_req275_path_and_loaded_file_follow_rules_order():
    cfg = pol(paths=("plugins/*",), loaded=(("file", "plugins/a.py"),))
    d = decide(inp([("plugins/a.py", 1)]), cfg)
    assert d.rules == ("path:plugins/*", "loaded-file:plugins/a.py")


class _FakeLocal:
    definition = ("ci/gate.toml",)

    def __init__(self, options):
        self.options = options


def _gate_policy(tmp_path, monkeypatch, body):
    from beads_orch.platform import hooks
    from beads_orch.platform.config import Config

    (tmp_path / "sys").mkdir(exist_ok=True)
    path = tmp_path / "orch.toml"
    path.write_text(
        '[workspace]\nroot = "."\nsystem_repo = "sys"\n'
        f'[repos.sys]\npath = "sys"\nrequire_approval = "policy"\n{body}[roles]\n',
        encoding="utf-8",
    )
    cfg = Config().load(path)
    monkeypatch.setattr("beads_orch.platform.config.C", cfg)
    monkeypatch.setattr(approval, "C", cfg)
    monkeypatch.setitem(hooks.GATE_BACKENDS, "fake-local", _FakeLocal)
    return approval.policy("sys")


@pytest.mark.req("REQ-397")
def test_req397_definition_changed(tmp_path, monkeypatch):
    cfg = _gate_policy(tmp_path, monkeypatch, '[repos.sys.gate_backends]\nattempt = "fake-local"\n')
    assert cfg.gate_definitions == ("ci/gate.toml",)
    d = decide(inp([("ci/gate.toml", 1)]), cfg)
    assert d.human
    assert d.rules == ("gate-definition:ci/gate.toml",)
    assert "contract-files" in dict(d.contributions)
    assert not decide(inp([("src/x.py", 1)]), cfg).rules


@pytest.mark.req("REQ-397")
def test_req397_shell_definition(tmp_path, monkeypatch):
    cfg = _gate_policy(
        tmp_path, monkeypatch, '[repos.sys.gate_backend_options.shell]\ndefinition = ["Makefile"]\n'
    )
    assert decide(inp([("Makefile", 1)]), cfg).rules == ("gate-definition:Makefile",)


@pytest.mark.req("REQ-397")
def test_req397_unused_backend(tmp_path, monkeypatch):
    cfg = _gate_policy(
        tmp_path,
        monkeypatch,
        '[repos.sys.gate_backend_options.fake-local]\ndefinition = ["other.toml"]\n',
    )
    assert cfg.gate_definitions == ()
    assert decide(inp([("other.toml", 1), ("ci/gate.toml", 1)]), cfg).rules == ()


@pytest.mark.req("REQ-397")
def test_req397_fingerprint_stable():
    plain = pol()
    blob = json.dumps(
        {k: v for k, v in asdict(plain).items() if k != "gate_definitions"}, sort_keys=True
    ).encode()
    assert approval.fingerprint("t", plain)["config"] == hashlib.sha256(blob).hexdigest()[:16]
    assert (
        approval.fingerprint("t", pol(gate_definitions=("a",)))["config"]
        != approval.fingerprint("t", plain)["config"]
    )
