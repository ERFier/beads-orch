"""The gate policy from given values (ADR-0163 Decision 2, REQ-691).

Imports only the standard library, core, ports and services (ADR-0119); reads no configuration
and starts no process. It decides the stage of a gate, the selected command with the composed
attempt check, the rule choice by changed paths, the failing-test readers of gate output and
findings, the gate fingerprint and whether a recorded pass is reused. The choices equal those
`gitops` made before (`gate_plan`, `run_gate`, `target_red`).
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

_ID_OK = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")  # same shape as gatebackends._ID_OK
_ID_LINE = re.compile(r"^(FAILED|ERROR) (\S+)", re.MULTILINE)
_COLLECTION_FAILURE = re.compile(
    r"Different tests were collected between|collection failure"
    r"|errors? during collection|ERROR collecting|worker 'gw\d+' crashed"
    r"|node down: Not properly terminated",
    re.IGNORECASE,
)

NOT_COMPUTED: tuple[str, ...] = ("<not computed>",)  # sentinel, compared by identity


def _one_line(text: object, n: int = 80) -> str:
    """Same rules as `core.text.one_line`; a unit test pins both to one output."""
    if text is None:
        return ""
    lines = str(text).splitlines()
    first = lines[0] if lines else ""
    return "".join(ch if ch.isprintable() else "?" for ch in first)[:n]


def glob_match(pattern: str, path: str) -> bool:
    """Match segment globs iteratively in O(pattern segments * path segments)."""
    patterns = pattern.split("/")
    segments = path.split("/")
    reachable = {0}
    for part in patterns:
        if not reachable:
            return False
        if part == "**":
            # Zero or more segments from any reachable index covers this entire suffix.
            reachable = set(range(min(reachable), len(segments) + 1))
        else:
            reachable = {
                index + 1
                for index in reachable
                if index < len(segments) and fnmatch.fnmatchcase(segments[index], part)
            }
    return len(segments) in reachable


class RuleChoice(NamedTuple):
    names: tuple[str, ...]
    command: str
    reason: str


def compose(commands: Sequence[str]) -> str:
    """Keep one command verbatim, or guard each of several commands in order."""
    if len(commands) == 1:
        return commands[0]
    return " && ".join("{ " + command + "\n}" for command in commands)


def choose_rules(
    rules: Sequence[Mapping],
    stage: str,
    paths: tuple[str, ...] | None,
) -> RuleChoice:
    """Choose validated rules only when they cover every changed path."""
    eligible = [
        rule for rule in rules if stage in rule.get("stages", ("attempt", "integration", "base"))
    ]
    if not eligible:
        return RuleChoice((), "", "")
    if paths is None:
        return RuleChoice((), "", "changed paths unknown")
    if not paths:
        return RuleChoice((), "", "no changed paths")

    matched = [False] * len(eligible)
    for path in paths:
        covered = False
        for index, rule in enumerate(eligible):
            if any(glob_match(pattern, path) for pattern in rule["paths"]):
                matched[index] = True
                covered = True
        if not covered:
            return RuleChoice((), "", f"{_one_line(path, 200)} matches no rule")

    chosen = [rule for rule, used in zip(eligible, matched, strict=True) if used]
    names = tuple(rule["name"] for rule in chosen)
    commands = list(dict.fromkeys(rule["command"] for rule in chosen))
    return RuleChoice(names, compose(commands), "")


@dataclass(frozen=True)
class GateInputs:
    """What `plan` reads: the merge flag, the scope, the selected command, the attempt check,
    the rules and whether the ticket has its own gate command."""

    merge: bool
    scope: str
    selected: str
    check: str  # the repo's attempt check; used for attempt gates only
    rules: Sequence[Mapping]
    own_command: bool


class GatePlan(NamedTuple):
    """What a gate stage runs: the command, its selection and the changed paths it used."""

    selected: str  # the selector: the command without the attempt check
    check: str
    cmd: str  # the composed text, `<check> && <selected>`
    stage: str  # the stage name of rules and backends: attempt, integration, base or release
    scope: str
    paths: tuple[str, ...] | None
    by_rules: bool
    names: tuple[str, ...] | None
    note: str


def plan(inputs: GateInputs, changed: Callable[[], tuple[str, ...] | None]) -> GatePlan:
    """Choose the command of a gate; `changed` is called only when a rule applies to the stage."""
    merge = inputs.merge
    if merge and inputs.scope not in ("integration", "standalone", "full"):
        raise ValueError(f"unknown gate scope: {inputs.scope!r}")
    scope = inputs.scope if merge else "attempt"
    selected = inputs.selected
    check = "" if merge or not selected else inputs.check
    cmd = f"{check} && {selected}" if check else selected
    rule_stage = "attempt" if not merge else ("integration" if scope == "integration" else "base")
    rules = inputs.rules
    paths: tuple[str, ...] | None = NOT_COMPUTED
    by_rules = False
    rule_names: tuple[str, ...] | None = None
    rule_note = ""
    if any(rule_stage in r.get("stages", ("attempt", "integration", "base")) for r in rules) and (
        merge or not inputs.own_command
    ):
        paths = changed()
        choice = choose_rules(rules, rule_stage, paths)
        if choice.command:
            by_rules = True
            rule_names = tuple(choice.names)
            selected = choice.command
            check = "" if merge else inputs.check
            cmd = f"{check} && {selected}" if check else selected
            rule_note = (
                f"gate rules {', '.join(choice.names)} chosen for {len(paths or ())} changed paths"
            )
        elif choice.reason:
            rule_note = f"gate rules not used: {choice.reason}"
    return GatePlan(selected, check, cmd, rule_stage, scope, paths, by_rules, rule_names, rule_note)


def gate_test_ids(out: str) -> list[str]:
    """Test ids from pytest summary lines; display only, never an argument (REQ-6)."""
    ids: list[str] = []
    for m in _ID_LINE.finditer(out):
        tid = m.group(2)
        if tid.startswith("-") or not _ID_OK.fullmatch(tid) or tid in ids:
            continue
        ids.append(tid)
        if len(ids) == 10:
            break
    return ids


def finding_test_ids(why: str) -> list[str]:
    """Read at most ten safe ids from the finding's first line, never its cut tail."""
    line = next(iter(why.splitlines()), "")
    head = "Failing tests: "
    start = line.find(head)
    end = line.find(". Reproduce with: ", start + len(head)) if start >= 0 else -1
    if end < 0:
        return []
    ids: list[str] = []
    for tid in line[start + len(head) : end].split(", "):
        if not tid.startswith("-") and _ID_OK.fullmatch(tid):
            ids.append(tid)
            if len(ids) == 10:
                break
    return ids


def collection_failure(out: str) -> str:
    """The marker of a gate failure that is no test failure (xdist collection mismatch, a
    collection error, a crashed worker), else "". A rerun cannot show it again (ny9l)."""
    m = _COLLECTION_FAILURE.search(out)
    return m.group(0) if m else ""


def fingerprint(
    gate_shell: Sequence[str],
    setup: str,
    command: str,
    scope: str = "full",
    parts: Sequence[str] | None = None,
) -> str:
    """SHA-256 hex of the JSON list [*gate_shell, setup, command] (REQ-46).

    The scope name is appended to the list for scope "integration" and "standalone" only, so
    such a pass is never reused by another scope and every full or attempt record stays valid.
    `parts` (name and fingerprint pairs of a stage that is not `["shell"]`, ADR-0079 Decision 5)
    adds the suffix `"backends", *parts`; without it the list is as before.
    """
    items = [*gate_shell, setup, command]
    if scope in ("integration", "standalone"):
        items.append(scope)
    if parts is not None:
        items += ["backends", *parts]
    return hashlib.sha256(json.dumps(items).encode()).hexdigest()


def reusable(
    record: object,
    *,
    tree: str | None,
    fingerprint: str | None,
    extra: str,
    plain: bool,
    remote: bool,
    head: str,
    enabled: bool,
) -> bool:
    """Whether a recorded pass lets the gate be skipped: same tree and fingerprint, the backend
    parts equal (or none recorded), and for a remote stage the same commit."""
    return bool(
        tree
        and fingerprint is not None
        and enabled
        and isinstance(record, dict)
        and record.get("tree") == tree
        and record.get("fingerprint") == fingerprint
        and (plain or not record.get("extra") or record.get("extra") == extra)
        and (not remote or record.get("commit") == head)
    )
