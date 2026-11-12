"""The `gate-definition` approval rule and its doctor warning against hostile paths (ADR-0079)."""

from __future__ import annotations

import pytest

from beads_orch.app import approval, doctor
from beads_orch.app.approval import Inputs, Policy, decide
from beads_orch.app.doctor import Context
from beads_orch.core import approval as core_approval
from beads_orch.core.approval import FileStat
from beads_orch.platform import hooks
from beads_orch.platform.config import Config

DIRS = (("adr-dir", "docs/adr"), ("security-dir", "docs/security"), ("schemas-dir", "schemas"))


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


def inp(paths=(), lines=1) -> Inputs:
    fs = tuple(FileStat(p, lines, False) for p in paths)
    return Inputs("t", "m", frozenset(), fs, 0, 0, False)


def _rules(paths, *globs):
    return decide(inp(paths), pol(gate_definitions=globs)).rules


@pytest.mark.req("REQ-397")
@pytest.mark.parametrize(
    "path", ["./Makefile", "sub/../Makefile", "makefile", "MAKEFILE", "Makefile ", "Makefile/x"]
)
def test_req397_dodging_paths_do_not_match_a_literal_glob(path):
    # fnmatchcase on the path as git emits it (always normalized): no folding of `.`, `..` or case
    assert _rules([path], "Makefile") == ()


@pytest.mark.req("REQ-397")
def test_req397_deleted_and_renamed_definition_files_match():
    # `--no-renames` reports a rename as a deletion of the old and an addition of the new path
    deleted = Inputs("t", "m", frozenset(), (FileStat("Makefile", 3, False),), 0, 0, False)
    assert decide(deleted, pol(gate_definitions=("Makefile",))).rules == (
        "gate-definition:Makefile",
    )
    renamed = inp(["Makefile", "build/Makefile.bak"])
    assert decide(renamed, pol(gate_definitions=("Makefile",))).rules == (
        "gate-definition:Makefile",
    )
    binary = Inputs("t", "m", frozenset(), (FileStat("Makefile", 0, True),), 0, 0, False)
    assert decide(binary, pol(gate_definitions=("Makefile",))).human


@pytest.mark.req("REQ-397")
def test_req397_numstat_deleted_definition_is_parsed_and_matches():
    stats = core_approval._numstat("0\t5\tMakefile\0")
    d = decide(
        Inputs("t", "m", frozenset(), stats, 0, 0, False), pol(gate_definitions=("Makefile",))
    )
    assert d.rules == ("gate-definition:Makefile",) and d.human


@pytest.mark.req("REQ-397")
def test_req397_one_rule_per_matching_glob():
    rules = _rules(["Makefile"], "Make*", "Makefile", "*file", "Task*")
    assert rules == ("gate-definition:Make*", "gate-definition:Makefile", "gate-definition:*file")
    assert _rules(["Makefile", "Makefile.in"], "Makefile*") == ("gate-definition:Makefile*",)


@pytest.mark.req("REQ-397")
def test_req397_rule_carries_no_diff_text():
    d = decide(inp(["Makefile; rm -rf /"]), pol(gate_definitions=("Makefile*",)))
    assert d.rules == ("gate-definition:Makefile*",)
    assert d.human
    assert "contract-files" in dict(d.contributions)


@pytest.mark.req("REQ-397")
def test_req397_no_definitions_add_no_rule_and_keep_fingerprint():
    assert _rules(["Makefile", "ci/gate.toml"]) == ()
    plain = pol()
    assert plain.gate_definitions == ()
    # same fingerprint as a policy that never knew the field: it is left out when empty
    assert approval.fingerprint("tip", plain) == approval.fingerprint(
        "tip", pol(gate_definitions=())
    )
    assert (
        approval.fingerprint("tip", pol(gate_definitions=("Makefile",)))["config"]
        != approval.fingerprint("tip", plain)["config"]
    )


def _policy(tmp_path, monkeypatch, mode, body):
    (tmp_path / "sys").mkdir(exist_ok=True)
    path = tmp_path / "orch.toml"
    path.write_text(
        '[workspace]\nroot = "."\nsystem_repo = "sys"\n'
        f'[repos.sys]\npath = "sys"\nrequire_approval = {mode}\n{body}[roles]\n',
        encoding="utf-8",
    )
    cfg = Config().load(path)
    monkeypatch.setattr("beads_orch.platform.config.C", cfg)
    monkeypatch.setattr(approval, "C", cfg)
    return approval.policy("sys")


@pytest.mark.req("REQ-397")
@pytest.mark.parametrize("mode", ["true", "false"])
def test_req397_fixed_modes_add_no_gate_definition_rule(tmp_path, monkeypatch, mode):
    # decide() is only consulted for "policy"; the true/false modes behave as before
    cfg = _policy(tmp_path, monkeypatch, mode, "")
    assert cfg.gate_definitions == ()
    assert decide(inp(["Makefile"]), cfg).rules == ()
    assert approval.mode("sys") is (mode == "true")


class _Def:
    definition = ("ci/b.toml", "ci/a.toml")

    def __init__(self, options):
        self.options = options

    def available(self):
        return None


def _doctor(tmp_path, monkeypatch, repos):
    parts = ['[workspace]\nroot = "."\nsystem_repo = "a"\n']
    for name, body in repos.items():
        (tmp_path / name).mkdir(exist_ok=True)
        level = 'level = "system"\n' if name == "a" else ""
        parts.append(f'[repos.{name}]\npath = "{name}"\n{level}{body}')
    path = tmp_path / "orch.toml"
    path.write_text("".join(parts) + "[roles]\n", encoding="utf-8")
    monkeypatch.setitem(hooks.GATE_BACKENDS, "fake-local", _Def)
    cfg = Config().load(path)
    monkeypatch.setattr("beads_orch.platform.config.C", cfg)
    monkeypatch.setattr(approval, "C", cfg)
    out = {}
    for name in repos:
        ctx = Context(cfg=cfg, config_error=None, repos=tuple(repos), tools=(), item=name)
        out[name] = [r for r in doctor._gate_backends(ctx) if r.status == "warn"]
    return out


@pytest.mark.req("REQ-398")
def test_req398_only_the_unguarded_repo_warns_with_sorted_unique_globs(tmp_path, monkeypatch):
    shell = '[repos.{n}.gate_backend_options.shell]\ndefinition = ["Makefile", "Makefile", "Z*"]\n'
    repos = {
        "a": "require_approval = false\n"
        + shell.format(n="a")
        + '[repos.a.gate_backends]\nattempt = "fake-local"\n'
        + '[repos.a.gate_backend_options.fake-local]\ndefinition = ["Makefile", "ci/a.toml"]\n',
        "b": 'require_approval = "policy"\n' + shell.format(n="b"),
        "c": "require_approval = true\n" + shell.format(n="c"),
        "d": "require_approval = false\n",
    }
    warns = _doctor(tmp_path, monkeypatch, repos)
    assert warns["b"] == [] and warns["c"] == [] and warns["d"] == []
    (w,) = warns["a"]
    assert "repo a" in w.message
    assert "(Makefile, Z*, ci/a.toml, ci/b.toml)" in w.message
    assert w.message.count("Makefile") == 1
    assert "policy" in w.hint
