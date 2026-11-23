"""Workspace configuration: discovery of orch.toml, derived paths, prompt lookup.

The configuration file lives in the system repo of a workspace. Its directory is
the dispatcher's home: runtime data goes to <home>/.orchestra/.
"""

from __future__ import annotations

import os
import re
import string
import sys
import tempfile
import time
import unicodedata
from collections.abc import Callable
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from . import secrets
from .util import RUN_DIR_RE, log

if TYPE_CHECKING:
    from .layers import Loaded

CONFIG_NAME = "orch.toml"
DEFAULT_GATE_SHELL: list[str] = ["bash", "-lc"]
DEFAULT_GATE_HANG_IDLE_S = 600
DEFAULT_GATE_HANG_FACTOR = 2
GATE_STAGES = ("attempt", "integration", "base")
TIERS: tuple[str, ...] = ("small", "standard", "frontier")
_CAPABILITY_RE = re.compile(r"[a-z][a-z0-9-]{0,31}")
NOTIFY_EVENTS: dict[str, tuple[str, str]] = {
    "question": ("action", "New question for you"),
    "human-task": ("action", "Task for you"),
    "needs-human": ("action", "Ticket needs you"),
    "ready-to-merge": ("action", "Ready to merge"),
    "merge-blocked": ("action", "Merge blocked"),
    "merge-blocked-env": ("action", "Merge blocked (env)"),
    "approval-void": ("action", "Approval void"),
    "provider-paused": ("action", "Provider paused"),
    "pipeline-close-check": ("action", "Pipeline close needs confirmation"),
    "message": ("action", "orch"),
    "pipeline-started": ("info", "Pipeline started"),
    "pipeline-finished": ("info", "Pipeline finished"),
    "pipeline-step": ("info", "Pipeline step"),
    "release-started": ("info", "Release gate started"),
    "released": ("info", "Released"),
    "restarted": ("info", "Restarted"),
    "change-merged": ("info", "Change merged"),
    "ranking": ("info", "Ranking"),
    "batch-chosen": ("info", "Batch chosen"),
    "provider-resumed": ("info", "Provider resumed"),
    "gate-flaky": ("info", "Gate flaky"),
    "flaky-debt": ("info", "Flaky test ticket"),
}
NOTIFY_GROUPS = ("action", "info")
AGENT_ANSWERERS = frozenset({"opus", "system"})  # answerers that are agents, not the human
NOTIFY_PRIORITIES = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}
CHANNEL_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
APPROVAL_DEFAULTS: dict = {
    "threshold": 40,
    "labels": ["security-sensitive"],
    "paths": [],
    "max_diff_lines": 400,
}
PIPELINE_PLACEHOLDERS: dict[str, tuple[str, ...]] = {
    "commands": ("version", "tag", "change", "repo"),
    "version_command": ("change", "repo"),
    "validate_command": ("change",),
}
PIPELINE_DEFAULTS: dict = {
    "max_changes": 1,
    "release_branch": "main",
    "validate_command": "openspec validate {change} --type change --strict",
    "propose_role": "propose",
    "commands": {},
    "human": {},
}
CONTEXT_TOKENS_DEFAULT = 128_000
CONTEXT_TOKENS_RANGE = (8_000, 10_000_000)
PROMPT_SHARE_DEFAULT = 10
PROMPT_SHARE_RANGE = (1, 50)
PROMPT_CAPS_RANGE = (100, 100_000)
PROMPT_CAP_DEFAULTS: dict[str, int] = {
    "ticket-notes": 1500,
    "answers": 3000,
    "findings": 2500,
    "history": 1000,
    "change-tickets": 1500,
    "role-notes": 2000,
    "spec": 4000,
    "decisions": 3000,
    "memory": 1500,
}
STEP_NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,39}(:[a-z0-9][a-z0-9_-]{0,39})?")
PIPELINE_NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
BRANCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")
CANDIDATES_DEFAULTS: dict = {
    "role": "rank",
    "autonomy": 0,
    "on_change_merged": False,
    "every_h": None,
}


class ConfigError(ValueError):
    """orch.toml has a value of the wrong shape; the message names the key."""


def _check_notify_channels(value: object, where: str) -> list[str]:
    if (
        not isinstance(value, list)
        or any(not isinstance(name, str) or not CHANNEL_RE.fullmatch(name) for name in value)
        or len(set(value)) != len(value)
    ):
        return [f"{where}: expected a list of distinct names matching [a-z][a-z0-9-]{{0,39}}"]
    return []


def check_notify_table(table: object, where: str) -> list[str]:
    """Check event settings shared by workspace and machine configuration."""
    if not isinstance(table, dict):
        return [f"{where}: expected a table"]
    problems: list[str] = []
    for name, settings in table.items():
        prefix = f"{where}.{str(name)[:64]}"
        if name not in NOTIFY_EVENTS and name not in NOTIFY_GROUPS:
            problems.append(f"{prefix}: unknown event")
            continue
        if not isinstance(settings, dict):
            problems.append(f"{prefix}: expected a table")
            continue
        for key, value in settings.items():
            path = f"{prefix}.{str(key)[:64]}"
            if key == "enabled":
                if not isinstance(value, bool):
                    problems.append(f"{path}: expected a boolean")
            elif key == "priority":
                if not isinstance(value, str) or value not in NOTIFY_PRIORITIES:
                    problems.append(f"{path}: expected one of {', '.join(NOTIFY_PRIORITIES)}")
            elif key == "channels":
                problems.extend(_check_notify_channels(value, path))
            elif key == "repeat_minutes":
                if type(value) is not int or not 0 <= value <= 10080:
                    problems.append(f"{path}: expected an integer 0..10080")
            else:
                problems.append(f"{path}: unknown key")
    return problems


def _check_general(general: dict) -> None:
    if "max_sendbacks" in general:
        value = general["max_sendbacks"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ConfigError(
                f"orch.toml: [general] max_sendbacks must be an integer >= 1, got {value!r}"
            )
    if "max_conflict_sendbacks" in general:
        value = general["max_conflict_sendbacks"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ConfigError(
                "orch.toml: [general] max_conflict_sendbacks must be an integer >= 1, "
                f"got {value!r}"
            )
    if "wip_limit" in general:
        value = general["wip_limit"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ConfigError(
                f"orch.toml: [general] wip_limit must be an integer >= 0, got {value!r}"
            )
    if "question_wait_minutes" in general:
        value = general["question_wait_minutes"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ConfigError(
                f"orch.toml: [general] question_wait_minutes must be an integer >= 0, got {value!r}"
            )
    if "prompt_share_pct" in general:
        value = general["prompt_share_pct"]
        low, high = PROMPT_SHARE_RANGE
        if not _is_int(value, low) or value > high:
            raise ConfigError(
                f"orch.toml: [general] prompt_share_pct must be an integer from {low} to "
                f"{high}, got {value!r}"
            )
    if "journal" in general and not isinstance(general["journal"], bool):
        raise ConfigError(
            f"orch.toml: [general] journal must be true or false, got {general['journal']!r}"
        )


def _is_number(value: object, kind: type | tuple[type, ...]) -> bool:
    """True for a value of `kind` that is not a bool (TOML true is not a number here)."""
    return isinstance(value, kind) and not isinstance(value, bool)


def _check_gate_keys(general: dict, repos: dict) -> None:
    shell = general.get("gate_shell", DEFAULT_GATE_SHELL)
    if not isinstance(shell, list) or not shell or not all(isinstance(x, str) and x for x in shell):
        raise ConfigError(
            "orch.toml: [general] gate_shell must be a non-empty list of non-empty strings, "
            f"got {shell!r}"
        )
    idle = general.get("gate_hang_idle_s", DEFAULT_GATE_HANG_IDLE_S)
    if not _is_number(idle, int) or not (idle == 0 or 60 <= idle <= 86400):
        raise ConfigError(
            "orch.toml: [general] gate_hang_idle_s must be 0 or an integer from 60 to 86400, "
            f"got {idle!r}"
        )
    factor = general.get("gate_hang_factor", DEFAULT_GATE_HANG_FACTOR)
    # The chained comparison also rejects NaN and inf; math.isfinite would raise OverflowError
    # on a huge TOML integer, which is not a float.
    if not _is_number(factor, (int, float)) or not 1 <= factor <= 100:
        raise ConfigError(
            f"orch.toml: [general] gate_hang_factor must be a number from 1 to 100, got {factor!r}"
        )
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        for name in (
            "gate_setup",
            "attempt_test_command",
            "attempt_check_command",
            "fix_command",
            "integration_test_command",
            "standalone_test_command",
            "gate_rerun",
        ):
            if name in repo and not isinstance(repo[name], str):
                raise ConfigError(
                    f"orch.toml: [repos.{db}] {name} must be a string, got {repo[name]!r}"
                )
        every = repo.get("base_gate_every", 1)
        if not _is_number(every, int) or every < 1:
            raise ConfigError(
                f"orch.toml: [repos.{db}] base_gate_every must be an integer >= 1, "
                f"got {repo['base_gate_every']!r}"
            )
        if "reuse_gate_results" in repo and not isinstance(repo["reuse_gate_results"], bool):
            raise ConfigError(
                f"orch.toml: [repos.{db}] reuse_gate_results must be a boolean, "
                f"got {repo['reuse_gate_results']!r}"
            )
        if "integration_branches" in repo and not isinstance(repo["integration_branches"], bool):
            raise ConfigError(
                f"orch.toml: [repos.{db}] integration_branches must be a boolean, "
                f"got {repo['integration_branches']!r}"
            )


def glob_problem(pattern: object) -> str | None:
    """Return the reason a repo-relative glob is invalid, or None."""
    if not isinstance(pattern, str):
        return "not a string"
    if not pattern:
        return "empty"
    if pattern.startswith("/"):
        return "starts with /"
    if "\\" in pattern:
        return "contains \\"
    segments = pattern.split("/")
    if "" in segments:
        return "empty segment"
    if any(segment in (".", "..") for segment in segments):
        return ". or .. segment"
    if any("**" in segment and segment != "**" for segment in segments):
        return "** inside a segment"
    return None


def _check_gate_rules(repos: dict) -> None:
    """Validate gate rules without changing their configured values."""
    for db, repo in repos.items():
        if not isinstance(repo, dict) or "gate_rules" not in repo:
            continue
        rules = repo["gate_rules"]
        if not isinstance(rules, list) or not all(isinstance(rule, dict) for rule in rules):
            raise ConfigError(
                f"orch.toml: [repos.{db}] gate_rules must be a list of tables, got {rules!r}"
            )
        names: set[str] = set()
        for n, rule in enumerate(rules):
            prefix = f"orch.toml: [repos.{db}] gate_rules[{n}]"
            for key in rule:
                if key not in ("name", "paths", "command", "stages", "light"):
                    raise ConfigError(f"{prefix} {key} is unknown, got {rule[key]!r}")
            name = rule.get("name")
            if not isinstance(name, str) or re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", name) is None:
                raise ConfigError(
                    f"{prefix} name must match [a-z0-9][a-z0-9-]{{0,31}}, got {name!r}"
                )
            if name in names:
                raise ConfigError(f"{prefix} name must be unique within the repo, got {name!r}")
            names.add(name)
            paths = rule.get("paths")
            if not isinstance(paths, list) or not paths:
                raise ConfigError(
                    f"{prefix} paths must be a non-empty list of strings, got {paths!r}"
                )
            for pattern in paths:
                problem = glob_problem(pattern)
                if problem is not None:
                    raise ConfigError(f"{prefix} paths glob {problem}, got {pattern!r}")
            command = rule.get("command")
            if not isinstance(command, str) or not command:
                raise ConfigError(f"{prefix} command must be a non-empty string, got {command!r}")
            if "stages" in rule:
                stages = rule["stages"]
                if (
                    not isinstance(stages, list)
                    or not stages
                    or any(stage not in GATE_STAGES for stage in stages)
                    or len(set(stages)) != len(stages)
                ):
                    raise ConfigError(
                        f"{prefix} stages must be a non-empty list of distinct members of "
                        f"{GATE_STAGES!r}, got {stages!r}"
                    )
            if "light" in rule and type(rule["light"]) is not bool:
                raise ConfigError(f"{prefix} light must be a boolean, got {rule['light']!r}")


def _check_gate_backends(repos: dict) -> None:
    """Validate backend selections and shared options without requiring plugins."""
    from .hooks import GATE_BACKEND_RE

    stages = (*GATE_STAGES, "release")
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        prefix = f"orch.toml: [repos.{db}]"
        selections = repo.get("gate_backends", {})
        if not isinstance(selections, dict):
            raise ConfigError(f"{prefix} gate_backends must be a table, got {selections!r}")
        for stage, value in selections.items():
            key = f"{prefix} gate_backends.{stage}"
            if stage not in stages:
                raise ConfigError(f"{key} is unknown; stages are {stages!r}, got {stage!r}")
            names = [value] if isinstance(value, str) else value
            if not isinstance(names, list) or not names:
                raise ConfigError(f"{key} must be a name or non-empty list of names, got {value!r}")
            seen: set[str] = set()
            for name in names:
                if not isinstance(name, str) or not GATE_BACKEND_RE.fullmatch(name):
                    raise ConfigError(
                        f"{key} name must match {GATE_BACKEND_RE.pattern}, got {name!r}"
                    )
                if name in seen:
                    raise ConfigError(f"{key} duplicate backend name, got {name!r}")
                seen.add(name)

        options = repo.get("gate_backend_options", {})
        if not isinstance(options, dict):
            raise ConfigError(f"{prefix} gate_backend_options must be a table, got {options!r}")
        for name, table in options.items():
            key = f"{prefix} gate_backend_options.{name}"
            if not GATE_BACKEND_RE.fullmatch(name):
                raise ConfigError(f"{key} name must match {GATE_BACKEND_RE.pattern}, got {name!r}")
            if not isinstance(table, dict):
                raise ConfigError(f"{key} must be a table, got {table!r}")
            for option, value in table.items():
                valid = True
                if option == "definition":
                    valid = isinstance(value, list) and all(
                        isinstance(item, str) and bool(item) for item in value
                    )
                elif option in ("poll_s", "queue_timeout_s", "max_runs_per_day"):
                    minimum = {"poll_s": 5, "queue_timeout_s": 1, "max_runs_per_day": 0}[option]
                    valid = (
                        isinstance(value, int)
                        and not isinstance(value, bool)
                        and value >= minimum
                        and (option != "poll_s" or value <= 3600)
                    )
                elif option == "fallback":
                    valid = value in ("wait", "local", "ask")
                elif option == "rerun":
                    valid = isinstance(value, bool)
                if not valid:
                    raise ConfigError(f"{key}.{option} has an invalid value, got {value!r}")


_RR_KEYS = ("provider", "project", "remote", "api_url", "token", "approvers")
_RR_LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


BD_GC_MAX_H = 720
_BD_GC_KEYS = ("every_h",)


def _check_bd_gc(repos: dict) -> None:
    """Validate `[repos.<db>.bd_gc]` (ADR-0115 Decision 1, REQ-563)."""
    for db, repo in repos.items():
        table = repo.get("bd_gc") if isinstance(repo, dict) else None
        if table is None:
            continue
        where = f"orch.toml: [repos.{db}.bd_gc]"
        if not isinstance(table, dict):
            raise ConfigError(f"{where} must be a table, got {type(table).__name__}")
        for key in table:
            if key not in _BD_GC_KEYS:
                raise ConfigError(
                    f"orch.toml: repos.{db}.bd_gc.{str(key)[:64]} is unknown; "
                    f"keys are {_BD_GC_KEYS!r}"
                )
        value = table.get("every_h")
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= BD_GC_MAX_H:
            raise ConfigError(
                f"orch.toml: repos.{db}.bd_gc.every_h must be an integer from 1 to "
                f"{BD_GC_MAX_H}, got {value!r:.40}"
            )


def _check_review_requests(repos: dict, *, providers: bool = True) -> None:
    """Validate `[repos.<db>.review_requests]` (ADR-0090); the token form is checked by secrets."""
    from urllib.parse import urlsplit

    from . import hooks

    for db, repo in repos.items():
        table = repo.get("review_requests") if isinstance(repo, dict) else None
        if table is None:
            continue
        where = f"orch.toml: [repos.{db}.review_requests]"
        if not isinstance(table, dict):
            raise ConfigError(f"{where} must be a table, got {type(table).__name__}")
        for key in table:
            if key not in _RR_KEYS:
                raise ConfigError(f"{where} {str(key)[:64]} is unknown; keys are {_RR_KEYS!r}")
        for key in ("provider", "project", "token"):
            if key not in table:
                raise ConfigError(f"{where} {key} is required")
        for key in ("provider", "project", "remote", "api_url"):
            if key in table and not isinstance(table[key], str):
                raise ConfigError(f"{where} {key} must be a string, got {table[key]!r:.60}")
        name = table["provider"]
        known = hooks.REVIEW_PROVIDERS.keys() | hooks.BUILTIN_REVIEW_PROVIDERS
        if providers and name not in known:
            raise ConfigError(
                f"{where} provider {name[:40]!r} is not registered; registered: {sorted(known)}"
            )
        project = table["project"]
        if (
            not project
            or len(project) > 200
            or not project.isprintable()
            or any(c.isspace() for c in project)
        ):
            raise ConfigError(
                f"{where} project must be 1..200 printable characters without whitespace"
            )
        remote = table.get("remote", "origin")
        if not BRANCH_RE.fullmatch(remote) or remote.startswith("-"):
            raise ConfigError(f"{where} remote must match {BRANCH_RE.pattern} and not start with -")
        if "api_url" in table:
            _check_api_url(where, table["api_url"], urlsplit)
        approvers = table.get("approvers", [])
        if (
            not isinstance(approvers, list)
            or len(approvers) > 50
            or not all(isinstance(a, str) and _RR_LOGIN_RE.fullmatch(a) for a in approvers)
        ):
            raise ConfigError(
                f"{where} approvers must be a list of at most 50 logins matching "
                f"{_RR_LOGIN_RE.pattern}"
            )


def _check_api_url(where: str, url: str, urlsplit: Callable[[str], Any]) -> None:
    bad = f"{where} api_url must be https://, or http:// to 127.0.0.1 or localhost, "
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018 -- raises ValueError for a bad port
    except ValueError:
        raise ConfigError(bad + "got an invalid URL") from None
    if parts.scheme not in ("https", "http") or not host:
        raise ConfigError(bad + f"got {url[:80]!r}")
    if parts.scheme == "http" and host not in ("127.0.0.1", "localhost"):
        raise ConfigError(bad + f"got {url[:80]!r}")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ConfigError(f"{where} api_url must not contain user info")
    if parts.query or parts.fragment:
        raise ConfigError(f"{where} api_url must not contain a query or fragment")


_AR_KEYS = ("every", "on", "role", "target", "approval")
_AR_ON = ("release", "debt")
_AR_TARGET = "docs/architecture-target.md"


def _check_architecture_review(repos: dict, roles: dict) -> None:
    """Validate `[repos.<db>.architecture_review]` (ADR-0164 Decision 1, REQ-696)."""
    for db, repo in repos.items():
        table = repo.get("architecture_review") if isinstance(repo, dict) else None
        if table is None:
            continue
        where = f"orch.toml: [repos.{db}] architecture_review"
        if not isinstance(table, dict):
            raise ConfigError(f"{where} must be a table, got {type(table).__name__}")
        for name in table:
            if name not in _AR_KEYS:
                raise ConfigError(
                    f"{where}.{str(name)[:64]} is unknown; keys are {_AR_KEYS!r} (repo {db})"
                )
        every = table.get("every")
        if "every" in table and (
            isinstance(every, bool) or not isinstance(every, int) or every < 1
        ):
            raise ConfigError(f"{where}.every must be an integer >= 1, got {every!r:.40}")
        on = table.get("on", [])
        if not isinstance(on, list) or any(x not in _AR_ON for x in on):
            raise ConfigError(f"{where}.on must be a list of {_AR_ON!r}, got {on!r:.60}")
        target = table.get("target", _AR_TARGET)
        if (
            not isinstance(target, str)
            or not target
            or target.startswith(("/", "\\"))
            or ":" in target
            or ".." in target.replace("\\", "/").split("/")
        ):
            raise ConfigError(
                f"{where}.target must be a repo-relative path without '..', got {target!r:.80}"
            )
        if table.get("approval", "human") not in ("human", "repo"):
            raise ConfigError(
                f'{where}.approval must be "human" or "repo", got {table["approval"]!r:.40}'
            )
        role = table.get("role", "arch")
        if not isinstance(role, str):
            raise ConfigError(f"{where}.role must be a string, got {role!r:.40}")
        if "every" in table or on:
            rc = roles.get(role)
            if not isinstance(rc, dict) or rc.get("kind") != "work":
                raise ConfigError(
                    f'{where}.role must name a role of kind "work" in [roles], got {role!r:.40}'
                )


def architecture_review(cfg_repo: dict) -> dict | None:
    """The normalized architecture_review table of a repo with defaults, or None when off."""
    table = cfg_repo.get("architecture_review") if isinstance(cfg_repo, dict) else None
    if not isinstance(table, dict) or not ("every" in table or table.get("on")):
        return None
    return {
        "every": table.get("every"),
        "on": list(table.get("on", [])),
        "role": table.get("role", "arch"),
        "target": table.get("target", _AR_TARGET),
        "approval": table.get("approval", "human"),
    }


def _check_review_providers(cfg: Config) -> None:
    """Post-plugin check: every provider name is registered."""
    _check_review_requests(cfg.repos)


def _check_gate_target(repos: dict, roles: dict) -> None:
    """Validate the gate-target keys of each repo (ADR-0028)."""
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        for name in ("gate_target_s", "gate_target_window"):
            if name not in repo:
                continue
            value = repo[name]
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ConfigError(
                    f"orch.toml: [repos.{db}] {name} must be an integer >= 1, got {value!r}"
                )
        if "gate_trend_pct" in repo:
            value = repo["gate_trend_pct"]
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 1000:
                raise ConfigError(
                    f"orch.toml: [repos.{db}] gate_trend_pct must be an integer from 1 to 1000, "
                    f"got {value!r}"
                )
        if "gate_target_s" not in repo:
            continue
        role = repo.get("gate_debt_role", "test")
        rc = roles.get(role) if isinstance(role, str) else None
        if not isinstance(rc, dict) or rc.get("kind") != "work":
            raise ConfigError(
                f'orch.toml: [repos.{db}] gate_debt_role must name a role of kind "work" '
                f"in [roles], got {role!r}"
            )


def _check_flaky_debt(repos: dict, roles: dict) -> None:
    """Validate the flaky-debt keys of each repo (ADR-0113, REQ-556)."""
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        for name, low, high in (
            ("flaky_debt_threshold", 1, None),
            ("flaky_debt_window_days", 1, 90),
        ):
            if name not in repo:
                continue
            value = repo[name]
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < low
                or (high is not None and value > high)
            ):
                bound = f">= {low}" if high is None else f"from {low} to {high}"
                raise ConfigError(
                    f"orch.toml: [repos.{db}] {name} must be an integer {bound}, got {value!r}"
                )
        if "flaky_debt_threshold" not in repo:
            continue
        role = repo.get("flaky_debt_role", "impl-complex")
        rc = roles.get(role) if isinstance(role, str) else None
        if not isinstance(rc, dict) or rc.get("kind") != "work":
            raise ConfigError(
                f'orch.toml: [repos.{db}] flaky_debt_role must name a role of kind "work" '
                f"in [roles], got {role!r}"
            )


def _check_debt_budgets(repos: dict) -> None:
    """Validate the size-debt and boundary-debt keys (ADR-0169, ADR-0170, REQ-730, REQ-736)."""
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        for key, target in (
            ("size_budget", "size_debt_target"),
            ("boundary_budget", "boundary_debt_target"),
        ):
            if key in repo:
                value = repo[key]
                pure = PurePosixPath(value) if isinstance(value, str) else None
                if (
                    pure is None
                    or not value
                    or "\\" in value
                    or "\0" in value
                    or pure.is_absolute()
                    or ".." in pure.parts
                ):
                    raise ConfigError(
                        f"orch.toml: [repos.{db}] {key} must be a repo-relative path "
                        f"without '..', got {value!r}"
                    )
            if target in repo:
                value = repo[target]
                if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                    raise ConfigError(
                        f"orch.toml: [repos.{db}] {target} must be an integer >= 0, got {value!r}"
                    )


def _check_path_debt(repos: dict) -> None:
    """Validate the path-debt keys of each repo (ADR-0173, REQ-742)."""
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        if "path_registry" in repo:
            value = repo["path_registry"]
            pure = PurePosixPath(value) if isinstance(value, str) else None
            if (
                pure is None
                or not value
                or "\\" in value
                or "\0" in value
                or pure.is_absolute()
                or (len(value) > 1 and value[1] == ":" and value[0].isalpha())
                or ".." in pure.parts
            ):
                raise ConfigError(
                    f"orch.toml: [repos.{db}] path_registry must be a repo-relative path "
                    f"without '..', got {value!r}"
                )
        if "path_debt_target" in repo:
            value = repo["path_debt_target"]
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ConfigError(
                    f"orch.toml: [repos.{db}] path_debt_target must be an integer >= 0, "
                    f"got {value!r}"
                )


def _check_conflict_role(repos: dict, roles: dict) -> None:
    """Validate integration_conflict_role of each repo (integration-conflicts)."""
    for db, repo in repos.items():
        if not isinstance(repo, dict) or "integration_conflict_role" not in repo:
            continue
        value = repo["integration_conflict_role"]
        level = repo.get("level", "repo")
        rc = roles.get(value) if isinstance(value, str) else None
        if value != "" and not (
            isinstance(rc, dict)
            and rc.get("kind") == "work"
            and rc.get("level", "repo") == level
            and isinstance(rc.get("review_role"), str)
            and rc["review_role"]
            and rc.get("run_tests", True) is not False
        ):
            raise ConfigError(
                f"orch.toml: [repos.{db}] integration_conflict_role {value!r} must name a "
                f'[roles.*] with kind = "work", level {level!r}, a review_role and '
                "run_tests not false"
            )


def _check_test_budget(repos: dict) -> None:
    """Validate the test-budget keys of each repo (ADR-0029)."""
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        for name, minimum in (("test_budget_s", 1), ("test_budget_e2e", 0)):
            if name not in repo:
                continue
            value = repo[name]
            if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
                raise ConfigError(
                    f"orch.toml: [repos.{db}] {name} must be an integer >= {minimum}, got {value!r}"
                )
        if "test_budget_e2e_group" in repo:
            value = repo["test_budget_e2e_group"]
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(
                    f"orch.toml: [repos.{db}] test_budget_e2e_group must be a non-empty "
                    f"string, got {value!r}"
                )


def _check_prompt_caps(repos: dict) -> None:
    """Validate [repos.<db>.prompt_caps]: only the known kinds, each within range."""
    low, high = PROMPT_CAPS_RANGE
    for db, repo in repos.items():
        if not isinstance(repo, dict) or "prompt_caps" not in repo:
            continue
        table = repo["prompt_caps"]
        if not isinstance(table, dict):
            raise ConfigError(f"orch.toml: [repos.{db}] prompt_caps must be a table")
        for kind, value in table.items():
            if kind not in PROMPT_CAP_DEFAULTS:
                raise ConfigError(
                    f"orch.toml: [repos.{db}.prompt_caps] unknown key {str(kind)[:64]!r}; "
                    f"known: {', '.join(PROMPT_CAP_DEFAULTS)}"
                )
            if not _is_int(value, low) or value > high:
                raise ConfigError(
                    f"orch.toml: repos.{db}.prompt_caps.{kind} must be an integer from "
                    f"{low} to {high}, got {value!r}"
                )


def _check_temp_root(cfg: Config) -> None:
    """`temp_root` must not hold anything but orch's run dirs (ADR-0042 Decision 3).

    orch sweeps it at startup, so it must not equal or contain the workspace root, the system
    repo, the worktree, snapshot or data directory, a repo, or the system temp dir. A system
    temp dir inside one of its run dirs is a run's own TMPDIR and allowed.
    """
    if cfg.tmp_root is None:
        return
    tmp = Path(os.path.realpath(cfg.tmp_root))
    others = {
        "[workspace] root": cfg.root,
        "the system repo": cfg.home,
        "[workspace] worktree_root": cfg.wt_root,
        "[workspace] snapshot_root": cfg.snap,
        "[workspace] data_dir": cfg.data,
        "the system temp dir": Path(tempfile.gettempdir()),
    }
    for db, repo in cfg.repos.items():
        if isinstance(repo, dict) and isinstance(repo.get("path"), str):
            others[f"repo {db}"] = cfg.root / repo["path"]
    for name, other in others.items():
        real = Path(os.path.realpath(other))
        if not real.is_relative_to(tmp):
            continue
        rel = real.relative_to(tmp).parts
        if name == "the system temp dir" and rel and RUN_DIR_RE.fullmatch(rel[0]):
            # A gate's or agent's own TMPDIR (<run dir>/tmp): an orch command started inside a
            # run, such as `orch-agent ask`, loads the same configuration there.
            continue
        raise ConfigError(
            f"orch.toml: [workspace] temp_root {cfg.tmp_root} must not be or contain {name}; "
            "orch removes its entries at startup. Use a directory of its own."
        )


def _check_workspace_structure(system: str, repos: dict) -> None:
    """A repo-level system repo means single-repo mode: no other repo allowed (ADR-0014)."""
    entry = repos.get(system)
    if not isinstance(entry, dict) or len(repos) <= 1:
        return
    if entry.get("level", "repo") == "repo":
        raise ConfigError(
            f"orch.toml: system_repo '{system}' has level \"repo\": that is single-repo mode "
            f"and allows only one repo. Set level = \"system\" for '{system}' or remove the "
            "other repos."
        )


class Config:
    """Loaded once per process by `load()`; all modules read it through `C`."""

    loaded = False
    keyring_service = secrets.DEFAULT_SERVICE
    layers: Loaded | None = None  # set by load()
    tmp_root: Path | None = None  # set by load(); None: per-run dirs go to the system temp dir

    def load(self, path: Path, machine: bool = True) -> Config:
        from . import layers  # lazily: confkeys imports this module

        path = Path(path).resolve()
        self._mtime_ns = path.stat().st_mtime_ns
        try:
            loaded = layers.load_layers(path, machine=machine)
        except layers.LayerError as e:
            raise ConfigError(str(e)) from None
        data = loaded.merged.data
        self.layers = loaded
        self.path, self.home, self.raw = path, path.parent, data
        self.general = data.get("general", {})
        self.workspace = data["workspace"]
        self.repos = data["repos"]
        _check_general(self.general)
        _check_gate_keys(self.general, self.repos)
        _check_gate_rules(self.repos)
        _check_gate_backends(self.repos)
        _check_approval(self.repos)
        # A plugin may register the provider later (startup); POST_LOAD_CHECKS then checks it.
        _check_review_requests(self.repos, providers=not data.get("plugins"))
        _check_bd_gc(self.repos)
        self.gate_shell = list(self.general.get("gate_shell", DEFAULT_GATE_SHELL))
        self.gate_hang_idle_s: int = int(
            self.general.get("gate_hang_idle_s", DEFAULT_GATE_HANG_IDLE_S)
        )
        self.gate_hang_factor: float = float(
            self.general.get("gate_hang_factor", DEFAULT_GATE_HANG_FACTOR)
        )
        self.roles = data["roles"]
        self.tools = data.get("tools", {})
        _check_tool_keys(self.tools)
        _check_role_tools(self.roles, self.tools)
        _check_role_need(self.roles, self.tools)
        _check_role_keys(self.roles)
        _check_gate_target(self.repos, self.roles)
        _check_flaky_debt(self.repos, self.roles)
        _check_debt_budgets(self.repos)
        _check_path_debt(self.repos)
        _check_architecture_review(self.repos, self.roles)
        _check_conflict_role(self.repos, self.roles)
        _check_test_budget(self.repos)
        _check_prompt_caps(self.repos)
        _check_summary_role(self.roles)
        _check_rank_roles(self.roles)
        _check_question_triage(self.roles)
        _check_needs_human_triage(self.roles)
        _check_containers(data)
        self.notify = data.get("notify", {})
        try:
            secrets.check_tables(data)
        except secrets.SecretError as e:
            raise ConfigError(str(e)) from None
        notify_problems = []
        if "channels" in self.notify:
            notify_problems.extend(
                _check_notify_channels(self.notify["channels"], "notify.channels")
            )
        if "events" in self.notify:
            notify_problems.extend(check_notify_table(self.notify["events"], "notify.events"))
        if notify_problems:
            raise ConfigError(notify_problems[0])
        self.secrets = data.get("secrets", {})
        self.keyring_service = secrets.keyring_service(data)
        self.plugins = data.get("plugins", {})
        self.system = self.workspace["system_repo"]
        self.pipelines = _check_pipelines(self.repos, self.roles)
        self.releases = _check_releases(self.repos, self.pipelines)
        _check_candidates(
            data.get("candidates"), self.roles, self.repos, self.system, self.pipelines
        )
        self.candidates = {**CANDIDATES_DEFAULTS, **(data.get("candidates") or {})}
        _check_workspace_structure(self.system, self.repos)
        ws = self.workspace
        self.root = (self.home / ws.get("root", "..")).resolve()
        self.wt_root = self.root / ws.get("worktree_root", ".orch-worktrees")
        self.snap = self.root / ws.get("snapshot_root", ".orch-snapshot")
        # Per-run temp dirs of gates and agents, outside every worktree (ADR-0042).
        temp_root = ws.get("temp_root", ".orch-tmp")
        if not isinstance(temp_root, str) or not temp_root.strip():
            raise ConfigError(
                f"orch.toml: [workspace] temp_root must be a non-empty string, got {temp_root!r}"
            )
        self.tmp_root = self.root / temp_root
        self.data = self.home / ws.get("data_dir", ".orchestra")
        _check_temp_root(self)
        self.qdir = self.data / "questions"
        self.logs = self.data / "logs"
        self.pending = self.data / "decisions"
        self.state_file = self.data / "state.json"
        self.prompts_dir = self.home / ws["prompts_dir"] if ws.get("prompts_dir") else None
        self.skills_dir = self.home / ws["skills_dir"] if ws.get("skills_dir") else None
        # Agents call the generated <data_dir>/bin/orch-agent wrapper (ADR-0007 Decision 1).
        self.orch_cmd = "orch-agent"
        self._fingerprint = loaded.fingerprint  # states seen before each read, not after
        self.loaded = True
        return self

    def reload_if_changed(self) -> None:
        """Rebuild all layers when any source changed (ADR-0086, Decision 9).

        A failing layer keeps the previous configuration of every layer. Plugins are not
        reloaded (startup-only).
        """
        from . import layers

        try:
            new_print = layers.fingerprint(self)
        except OSError:
            return
        if new_print == self._fingerprint:
            return
        try:
            fresh = Config().load(self.path)
            for check in POST_LOAD_CHECKS:
                check(fresh)
        except Exception as exc:  # noqa: BLE001
            log(f"config reload failed: {exc}")
            self._fingerprint = new_print  # log once per change; a later edit reloads again
            return
        old_plugins = self.plugins
        self.__dict__.update(fresh.__dict__)
        self.plugins = old_plugins  # not reloaded; restart orch to pick up plugin changes
        log("config reloaded")

    def stage_backends(self, db: str, stage: str) -> list[str]:
        """Return the ordered backend names for a stage, defaulting to shell."""
        value = self.repos[db].get("gate_backends", {}).get(stage, "shell")
        return [value] if isinstance(value, str) else list(value)

    def backend_options(self, db: str, name: str) -> dict:
        """Return a backend's configured options, or an empty table."""
        return self.repos[db].get("gate_backend_options", {}).get(name, {})

    def prompt_text(self, name: str) -> str:
        """A prompt from the workspace's prompts_dir if present, else the bundled default."""
        if self.prompts_dir and (self.prompts_dir / name).exists():
            return (self.prompts_dir / name).read_text(encoding="utf-8")
        return resources.files("beads_orch").joinpath("prompts", name).read_text(encoding="utf-8")


C = Config()
secrets.bind(lambda: C.raw if C.loaded else {})


def own_agent_workspace(path: Path) -> bool:
    """True when ORCH_AGENT_CONFIG names this very orch.toml (ADR-0007 Decision 4)."""
    agent_config = os.environ.get("ORCH_AGENT_CONFIG")
    if not agent_config:
        return False
    try:
        return os.path.samefile(agent_config, path)
    except OSError:
        return False


# Checks run on a freshly loaded config before a reload replaces the current one;
# `strategies` appends to it at import.
POST_LOAD_CHECKS: list[Callable[[Config], None]] = []
POST_LOAD_CHECKS.append(_check_review_providers)

_SESSION_FLAGS = ("--session-id", "--resume", "-r", "--continue", "-c")
_CODEX_RESUME = ("resume", "--last")


def _strategy_name(t: dict) -> str:
    """The tool's `agent` key, else `claude-code` for a claude program, `codex` for a codex
    program, else `generic`."""
    if "agent" in t:
        return t["agent"]
    cmd = t.get("cmd") or [""]
    prog = re.split(r"[/\\]", str(cmd[0]))[-1]
    if prog == "claude" or (prog[:-4] == "claude" and prog[-4:].lower() == ".exe"):
        return "claude-code"
    if prog.lower() in ("codex", "codex.exe"):
        return "codex"
    return "generic"


def _bad_chars(text: str) -> bool:
    """True if `text` has a control character (Cc) or a line or paragraph separator (Zl, Zp)."""
    return any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in text)


def _check_tool_keys(tools: dict) -> None:
    for name, t in tools.items():
        if "coauthor" in t:
            v = t["coauthor"]
            if not isinstance(v, str) or _bad_chars(v):
                raise ConfigError(
                    f"orch.toml: [tools.{name}] coauthor must be a string without control "
                    f"characters or line breaks, got {v!r}"
                )
        for key in ("agent", "provider", "family", "model"):
            if key in t and not (isinstance(t[key], str) and t[key]):
                raise ConfigError(
                    f"orch.toml: [tools.{name}] {key} must be a non-empty string, got {t[key]!r}"
                )
        if "tier" in t and t["tier"] not in TIERS:
            raise ConfigError(
                f"orch.toml: [tools.{name}] tier must be one of small, standard, frontier, "
                f"got {t['tier']!r}"
            )
        if "capabilities" in t:
            _check_capabilities(f"[tools.{name}]", "capabilities", t["capabilities"])
        if "max_parallel" in t and not _is_int(t["max_parallel"], 1):
            raise ConfigError(
                f"orch.toml: tools.{name}.max_parallel must be an integer of at least 1, "
                f"got {t['max_parallel']!r}"
            )
        if "context_tokens" in t:
            low, high = CONTEXT_TOKENS_RANGE
            if not _is_int(t["context_tokens"], low) or t["context_tokens"] > high:
                raise ConfigError(
                    f"orch.toml: tools.{name}.context_tokens must be an integer from {low} "
                    f"to {high}, got {t['context_tokens']!r}"
                )
        strategy = _strategy_name(t)
        if strategy == "codex":
            for c in t.get("cmd") or []:
                if isinstance(c, str) and c in _CODEX_RESUME:
                    raise ConfigError(
                        f"orch.toml: [tools.{name}] cmd must not contain {c}: "
                        "codex would resume the machine's most recent session"
                    )
        if strategy != "claude-code":
            continue
        for c in t.get("cmd") or []:
            if isinstance(c, str) and (
                c in _SESSION_FLAGS or c.startswith(("--session-id=", "--resume="))
            ):
                flag = c.split("=", 1)[0]
                raise ConfigError(
                    f"orch.toml: [tools.{name}] cmd must not contain {flag}: "
                    "orch passes the session flags itself"
                )


def _is_int(v: object, low: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= low


def _check_capabilities(where: str, key: str, value: object) -> None:
    if (
        not isinstance(value, list)
        or len(value) > 16
        or any(not isinstance(token, str) or not _CAPABILITY_RE.fullmatch(token) for token in value)
        or len(set(value)) != len(value)
    ):
        raise ConfigError(
            f"orch.toml: {where} {key} must be a list of at most 16 distinct tokens matching "
            f"^[a-z][a-z0-9-]{{0,31}}$, got {value!r}"
        )


def _bad_dir(v: object) -> bool:
    """Not a repo-relative path: not a string, absolute (also a Windows drive) or has `..`."""
    return (
        not isinstance(v, str) or v.startswith(("/", "\\")) or v[1:2] == ":" or ".." in v.split("/")
    )


def _check_approval(repos: dict) -> None:
    """Validate `require_approval` and `[repos.<db>.approval]` (ADR-0024 Decision 1)."""
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        mode = repo.get("require_approval", True)
        if mode is not True and mode is not False and mode != "policy":
            raise ConfigError(
                f'orch.toml: [repos.{db}] require_approval must be true, false or "policy", '
                f"got {mode!r}"
            )
        if "approval" in repo:
            _check_approval_table(db, repo["approval"])
        if mode == "policy":
            for key in ("adr_dir", "security_dir", "schemas_dir"):
                if key in repo and repo[key] != "" and _bad_dir(repo[key]):
                    raise ConfigError(
                        f"orch.toml: [repos.{db}] {key} must be a repo-relative path "
                        f'when require_approval = "policy", got {repo[key]!r}'
                    )


CONTAINER_KEYS = ("engine", "endpoint", "compose", "tls_dir", "allow_rootful", "agent_objects")
CONTAINER_ENGINES = ("podman", "docker")
CONTAINER_AGENT_OBJECTS = ("remove", "report")


def _check_containers(data: dict) -> None:
    """Check the optional [containers] table (ADR-0083 Decision 2)."""
    if "containers" not in data:
        return
    table = data["containers"]
    if not isinstance(table, dict):
        raise ConfigError(f"orch.toml: containers must be a table, got {table!r}")
    for key in table:
        if key not in CONTAINER_KEYS:
            raise ConfigError(
                f"orch.toml: containers.{str(key)[:64]} is unknown; known: "
                f"{', '.join(CONTAINER_KEYS)}"
            )
    if "engine" not in table:
        raise ConfigError(
            f"orch.toml: containers.engine is required; one of {', '.join(CONTAINER_ENGINES)}"
        )
    for key, allowed in (
        ("engine", CONTAINER_ENGINES),
        ("agent_objects", CONTAINER_AGENT_OBJECTS),
    ):
        if key in table and table[key] not in allowed:
            raise ConfigError(
                f"orch.toml: containers.{key} must be one of {', '.join(allowed)}, "
                f"got {table[key]!r}"
            )
    if "endpoint" in table:
        try:
            secrets.parse_ref(table["endpoint"], ("containers", "endpoint"))
        except secrets.SecretError as e:
            raise ConfigError(f"orch.toml: containers.endpoint: {e}") from None
    compose = table.get("compose")
    if "compose" in table and not (
        isinstance(compose, list)
        and compose
        and all(isinstance(c, str) and c.strip() for c in compose)
    ):
        raise ConfigError(
            f"orch.toml: containers.compose must be a non-empty list of non-empty strings, "
            f"got {compose!r}"
        )
    if "tls_dir" in table and not (isinstance(table["tls_dir"], str) and table["tls_dir"].strip()):
        raise ConfigError(
            f"orch.toml: containers.tls_dir must be a non-empty string, got {table['tls_dir']!r}"
        )
    if "allow_rootful" in table and not isinstance(table["allow_rootful"], bool):
        raise ConfigError(
            f"orch.toml: containers.allow_rootful must be true or false, "
            f"got {table['allow_rootful']!r}"
        )


def _check_approval_table(db: str, table: object) -> None:
    where = f"orch.toml: [repos.{db}.approval]"
    if not isinstance(table, dict):
        raise ConfigError(f"{where} must be a table, got {table!r}")
    known = ("labels", "max_diff_lines", "paths", "threshold")
    for k in table:
        if k not in known:
            raise ConfigError(f"{where} unknown key {k!r}; known: {', '.join(known)}")
    if "threshold" in table and not _is_int(table["threshold"], 0):
        raise ConfigError(f"{where} threshold must be an integer >= 0, got {table['threshold']!r}")
    if "labels" in table:
        v = table["labels"]
        if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
            raise ConfigError(f"{where} labels must be a list of non-empty strings, got {v!r}")
    if "paths" in table:
        v = table["paths"]
        if not isinstance(v, list) or not all(
            isinstance(x, str) and x and not x.startswith("/") and ".." not in x.split("/")
            for x in v
        ):
            raise ConfigError(
                f"{where} paths must be a list of repo-relative glob patterns, got {v!r}"
            )
    if "max_diff_lines" in table and not _is_int(table["max_diff_lines"], 1):
        raise ConfigError(
            f"{where} max_diff_lines must be an integer >= 1, got {table['max_diff_lines']!r}"
        )


def _check_summary_role(roles: dict) -> None:
    """Only the role named `summary` may (and must) have kind "summary" (ADR-0024 Decision 4)."""
    for name, rc in roles.items():
        if not isinstance(rc, dict):
            continue
        if name == "summary":
            if "kind" in rc and rc["kind"] != "summary":
                raise ConfigError(
                    f'orch.toml: [roles.summary] kind must be "summary", got {rc["kind"]!r}'
                )
        elif rc.get("kind") == "summary":
            raise ConfigError(
                f'orch.toml: [roles.{name}] kind "summary" is only allowed for the role '
                "named summary"
            )


def _check_rank_roles(roles: dict) -> None:
    """A role of kind "rank" needs a tool (ADR-0025 Decision 10)."""
    for name, rc in roles.items():
        if isinstance(rc, dict) and rc.get("kind") == "rank":
            if "tool" not in rc and "tools" not in rc:
                raise ConfigError(f'orch.toml: [roles.{name}] kind "rank" needs tool or tools')


def _check_question_triage(roles: dict) -> None:
    """`question_triage` names an answer role of the same level, on work roles only (ADR-0037)."""
    for name, rc in roles.items():
        if not isinstance(rc, dict) or "question_triage" not in rc:
            continue
        where = f"orch.toml: [roles.{name}] question_triage"
        value = rc["question_triage"]
        if rc.get("kind") != "work":
            raise ConfigError(
                f'{where} is only allowed on kind "work", got kind {rc.get("kind")!r}'
            )
        if value == "":
            continue
        if not isinstance(value, str):
            raise ConfigError(f"{where} must be a string naming a role, got {value!r}")
        target = roles.get(value)
        if not isinstance(target, dict):
            raise ConfigError(f"{where} names {value!r}, which is not a role")
        if target.get("kind") != "answer":
            raise ConfigError(
                f'{where} names role {value!r} of kind {target.get("kind")!r}, not kind "answer"'
            )
        if target.get("level", "repo") != rc.get("level", "repo"):
            raise ConfigError(
                f"{where} names role {value!r} of level {target.get('level', 'repo')!r}, "
                f"but roles.{name} has level {rc.get('level', 'repo')!r}"
            )


def _check_needs_human_triage(roles: dict) -> None:
    """Validate `needs_human_triage` on work roles with question_triage (ADR-0048)."""
    for name, rc in roles.items():
        if not isinstance(rc, dict) or "needs_human_triage" not in rc:
            continue
        where = f"orch.toml: [roles.{name}] needs_human_triage"
        value = rc["needs_human_triage"]
        if not isinstance(value, bool):
            raise ConfigError(f"{where} must be true or false, got {value!r}")
        if rc.get("kind") != "work":
            raise ConfigError(
                f'{where} is only allowed on kind "work", got kind {rc.get("kind")!r}'
            )
        if not rc.get("question_triage"):
            raise ConfigError(f"{where} needs a non-empty question_triage on the same role")


def _check_placeholders(where: str, key: str, template: str, allowed: tuple[str, ...]) -> None:
    """Accept a pipeline command template only with plain, allowed placeholders (ADR-0026)."""
    try:
        fields = list(string.Formatter().parse(template))
    except ValueError as e:
        raise ConfigError(f"{where} {key}: bad placeholder syntax: {e}") from None
    for _, name, spec, conv in fields:
        if name is None:
            continue
        if not name or name.isdigit() or "." in name or "[" in name or spec or conv:
            raw = name + (f"!{conv}" if conv else "") + (f":{spec}" if spec else "")
            raise ConfigError(f"{where} {key}: placeholder {{{raw}}} must be a plain name")
        if name not in allowed:
            names = ", ".join("{" + a + "}" for a in allowed)
            raise ConfigError(f"{where} {key}: unknown placeholder {{{name}}}; allowed: {names}")


def _check_commands_human(where: str, table: dict, allowed: tuple[str, ...]) -> tuple[dict, dict]:
    """Check the `commands` and `human` sub-tables shared by pipeline and release tables."""
    cmds = table.get("commands", {})
    if not isinstance(cmds, dict):
        raise ConfigError(f"{where} commands must be a table, got {cmds!r}")
    for name, v in cmds.items():
        if not PIPELINE_NAME_RE.fullmatch(name):
            raise ConfigError(f"{where} commands: bad name {name!r}")
        if not isinstance(v, str) or not v:
            raise ConfigError(f"{where} commands.{name} must be a non-empty string, got {v!r}")
        _check_placeholders(where, f"commands.{name}", v, allowed)
    human = table.get("human", {})
    if not isinstance(human, dict):
        raise ConfigError(f"{where} human must be a table, got {human!r}")
    for name, v in human.items():
        if not PIPELINE_NAME_RE.fullmatch(name):
            raise ConfigError(f"{where} human: bad name {name!r}")
        if not isinstance(v, str):
            raise ConfigError(f"{where} human.{name} must be a string, got {v!r}")
    return cmds, human


def _check_step_order(
    where: str, commands_table: str, steps: list[str], cmds: dict, refused: tuple[str, ...] = ()
) -> None:
    """The step-name and order checks shared by pipeline and release tables (ADR-0103)."""
    seen: list[str] = []
    for step in steps:
        if not STEP_NAME_RE.fullmatch(step):
            raise ConfigError(f"{where} steps: bad step name {step!r}")
        if step in refused:
            raise ConfigError(f"{where} steps: `{step}` is not allowed in the release pipeline")
        if step in seen:
            raise ConfigError(f"{where} steps: step {step!r} appears twice")
        if step.startswith("command:") and step[8:] not in cmds:
            raise ConfigError(
                f"{where} steps: step {step!r} has no command; add {step[8:]} = "
                f'"..." to {commands_table}'
            )
        if step in ("approve-proposal", "plan") and "propose" not in seen:
            raise ConfigError(f"{where} steps: step {step!r} needs a propose step before it")
        if step == "follow-up" and "release" in steps and "release" not in seen:
            raise ConfigError(f"{where} steps: step {step!r} needs a release step before it")
        if step == "command:install" and (
            len(seen) + 1 >= len(steps) or steps[len(seen) + 1] != "restart-self"
        ):
            raise ConfigError(
                f"{where} steps: step 'command:install' must be directly followed by 'restart-self'"
            )
        seen.append(step)


RELEASE_REFUSED_STEPS = (
    "close-candidates",
    "propose",
    "approve-proposal",
    "plan",
    "trigger-release",
)
RELEASE_KEYS = ("commands", "human", "release_branch", "steps", "timeout_s", "version_command")
RELEASE_PLACEHOLDERS = ("version", "tag", "repo")
_DEPRECATION_WARNED: set[str] = set()


def _warn_stderr(text: str) -> None:
    """One log line on stderr, so machine-readable stdout (`--json`) stays valid."""
    print(f"[orch {time.strftime('%H:%M:%S')}] {text}", file=sys.stderr, flush=True)


def deprecated_release_text(db: str) -> str:
    return (
        f"[repos.{db}.pipeline] steps: release steps in the change pipeline are deprecated; "
        f"move them to [repos.{db}.release] and use trigger-release (ADR-0103)"
    )


def release_after_propose(steps: list[str]) -> bool:
    """True when `release` is listed after `propose` in a change pipeline's steps (ADR-0118)."""
    return (
        "release" in steps
        and "propose" in steps
        and steps.index("release") > steps.index("propose")
    )


def _check_releases(repos: dict, pipelines: dict[str, dict]) -> dict[str, dict]:
    """Validate `[repos.<db>.release]` (ADR-0103 Decisions 2 and 7) and the cross-table rules."""
    out: dict[str, dict] = {}
    for db, repo in repos.items():
        if isinstance(repo, dict) and "release" in repo:
            out[db] = _check_release_table(db, repo)
    for db, pipe in pipelines.items():
        steps = pipe["steps"]
        if "release" in steps and db in out:
            raise ConfigError(
                "orch.toml: release belongs in only one of "
                f"[repos.{db}.pipeline] and [repos.{db}.release]"
            )
        if "trigger-release" in steps and db not in out:
            raise ConfigError(
                f"orch.toml: [repos.{db}.pipeline] steps: step 'trigger-release' needs "
                f"a [repos.{db}.release] table (ADR-0103)"
            )
        if "release" in steps and db not in _DEPRECATION_WARNED:
            _DEPRECATION_WARNED.add(db)
            _warn_stderr(deprecated_release_text(db))
    return out


def _check_release_table(db: str, repo: dict) -> dict:
    where = f"orch.toml: [repos.{db}.release]"
    table = repo["release"]
    if not isinstance(table, dict):
        raise ConfigError(f"{where} must be a table, got {table!r}")
    for k in table:
        if k not in RELEASE_KEYS:
            raise ConfigError(f"{where} unknown key {k!r}; known: {', '.join(RELEASE_KEYS)}")
    steps = table.get("steps")
    if not isinstance(steps, list) or not steps or not all(isinstance(x, str) for x in steps):
        raise ConfigError(f"{where} steps must be a non-empty list of step names, got {steps!r}")
    if "release" not in steps:
        raise ConfigError(f"{where} steps: the release pipeline needs a `release` step")
    cmds, human = _check_commands_human(where, table, RELEASE_PLACEHOLDERS)
    _check_step_order(where, f"[repos.{db}.release.commands]", steps, cmds, RELEASE_REFUSED_STEPS)
    rb = table.get("release_branch", PIPELINE_DEFAULTS["release_branch"])
    if "release_branch" in table and (not isinstance(rb, str) or not BRANCH_RE.fullmatch(rb)):
        raise ConfigError(f"{where} release_branch must be a branch name, got {rb!r}")
    if rb == repo.get("base_branch", "main"):
        raise ConfigError(f"{where} release_branch {rb!r} must differ from base_branch")
    if "version_command" in table:
        v = table["version_command"]
        if not isinstance(v, str) or not v:
            raise ConfigError(f"{where} version_command must be a non-empty string, got {v!r}")
        _check_placeholders(where, "version_command", v, ("repo",))
    if "timeout_s" in table and not _is_int(table["timeout_s"], 1):
        raise ConfigError(f"{where} timeout_s must be an integer >= 1, got {table['timeout_s']!r}")
    return {
        **table,
        "steps": list(steps),
        "commands": dict(cmds),
        "human": dict(human),
        "release_branch": rb,
    }


def _check_pipelines(repos: dict, roles: dict) -> dict[str, dict]:
    """Validate `[repos.<db>.pipeline]` strictly (ADR-0026 Decision 4); defaults filled in."""
    out: dict[str, dict] = {}
    for db, repo in repos.items():
        if isinstance(repo, dict) and "pipeline" in repo:
            out[db] = _check_pipeline_table(db, repo, roles)
    return out


def _check_pipeline_table(db: str, repo: dict, roles: dict) -> dict:
    where = f"orch.toml: [repos.{db}.pipeline]"
    table = repo["pipeline"]
    if not isinstance(table, dict):
        raise ConfigError(f"{where} must be a table, got {table!r}")
    if "propose_early" in table:
        raise ConfigError(f"{where} propose_early was removed in 0.53.0; delete it (ADR-0118)")
    known = (
        "commands",
        "human",
        "max_changes",
        "propose_role",
        "release_branch",
        "steps",
        "timeout_s",
        "validate_command",
        "version_command",
    )
    for k in table:
        if k not in known:
            raise ConfigError(f"{where} unknown key {k!r}; known: {', '.join(known)}")
    steps = table.get("steps")
    if not isinstance(steps, list) or not steps or not all(isinstance(x, str) for x in steps):
        raise ConfigError(f"{where} steps must be a non-empty list of step names, got {steps!r}")
    cmds, human = _check_commands_human(where, table, PIPELINE_PLACEHOLDERS["commands"])
    _check_step_order(where, f"[repos.{db}.pipeline.commands]", steps, cmds)
    if release_after_propose(steps):
        raise ConfigError(
            f"{where} steps: release after propose is not allowed; "
            f"move it before propose or to [repos.{db}.release] (ADR-0118)"
        )
    rb = table.get("release_branch", PIPELINE_DEFAULTS["release_branch"])
    if "release_branch" in table and (not isinstance(rb, str) or not BRANCH_RE.fullmatch(rb)):
        raise ConfigError(f"{where} release_branch must be a branch name, got {rb!r}")
    if "release" in steps and rb == repo.get("base_branch", "main"):
        raise ConfigError(f"{where} release_branch {rb!r} must differ from base_branch")
    for key in ("version_command", "validate_command"):
        if key in table:
            v = table[key]
            if not isinstance(v, str) or not v:
                raise ConfigError(f"{where} {key} must be a non-empty string, got {v!r}")
            _check_placeholders(where, key, v, PIPELINE_PLACEHOLDERS[key])
    if "propose" in steps:
        pr = table.get("propose_role", PIPELINE_DEFAULTS["propose_role"])
        level = repo.get("level", "repo")
        rc = roles.get(pr) if isinstance(pr, str) else None
        if not (isinstance(rc, dict) and rc.get("kind") == "work" and rc.get("level") == level):
            raise ConfigError(
                f'{where} propose_role {pr!r} must name a [roles.*] with kind = "work" '
                f"and level {level!r}"
            )
    if "timeout_s" in table and not _is_int(table["timeout_s"], 1):
        raise ConfigError(f"{where} timeout_s must be an integer >= 1, got {table['timeout_s']!r}")
    max_changes = table.get("max_changes", PIPELINE_DEFAULTS["max_changes"])
    if not _is_int(max_changes, 1):
        raise ConfigError(f"{where} max_changes must be an integer >= 1, got {max_changes!r}")
    if max_changes > 1:
        if "plan" not in steps:
            raise ConfigError(f"{where} max_changes needs a plan step")
        if repo.get("integration_branches") is not True:
            raise ConfigError(
                f"{where} max_changes needs integration_branches = true in [repos.{db}]"
            )
    merged = {**PIPELINE_DEFAULTS, **table}
    merged["steps"] = list(steps)
    merged["commands"] = dict(cmds)
    merged["human"] = dict(human)
    return merged


def _check_candidates(
    table: object, roles: dict, repos: dict, system: str, pipelines: dict[str, dict]
) -> None:
    """Validate the optional [candidates] table (ADR-0025 Decision 10)."""
    if table is None:
        return
    where = "orch.toml: [candidates]"
    if not isinstance(table, dict):
        raise ConfigError(f"{where} must be a table, got {table!r}")
    known = ("autonomy", "every_h", "on_change_merged", "role")
    for k in table:
        if k not in known:
            raise ConfigError(f"{where} unknown key {k!r}; known: {', '.join(known)}")
    role = table.get("role", CANDIDATES_DEFAULTS["role"])
    if not isinstance(role, str) or not role:
        raise ConfigError(f"{where} role must be a non-empty string, got {role!r}")
    rc = roles.get(role)
    if not isinstance(rc, dict):
        raise ConfigError(f"{where} role {role!r} is not defined in [roles]")
    if rc.get("kind") != "rank":
        raise ConfigError(f'{where} role {role!r} must have kind = "rank", got {rc.get("kind")!r}')
    sys_entry = repos.get(system)
    sys_level = sys_entry.get("level", "repo") if isinstance(sys_entry, dict) else "repo"
    level = rc.get("level", "repo")
    if level != sys_level:
        raise ConfigError(
            f"{where} role {role!r} has level {level!r}, but the ranking ticket goes to the "
            f"system repo {system!r} of level {sys_level!r}; set level = {sys_level!r} "
            f"in [roles.{role}]"
        )
    if "autonomy" in table:
        a = table["autonomy"]
        if not (_is_int(a, 0) and a <= 3):
            raise ConfigError(f"{where} autonomy must be 0, 1, 2 or 3, got {a!r}")
        if a == 3 and not any("propose" in p["steps"] for p in pipelines.values()):
            raise ConfigError(
                f"{where} autonomy = 3 needs the change pipeline: add a propose step to a "
                "[repos.<db>.pipeline]; use 0, 1 or 2 otherwise"
            )
    if "on_change_merged" in table and not isinstance(table["on_change_merged"], bool):
        raise ConfigError(
            f"{where} on_change_merged must be true or false, got {table['on_change_merged']!r}"
        )
    if "every_h" in table and not _is_int(table["every_h"], 1):
        raise ConfigError(f"{where} every_h must be an integer >= 1, got {table['every_h']!r}")


def _check_role_keys(roles: dict) -> None:
    """Fail closed on bad `description`, `plannable` and `cross_family` (ADR-0027 Decision 7)."""
    for name, rc in roles.items():
        if not isinstance(rc, dict):
            continue
        if "description" in rc:
            d = rc["description"]
            if not isinstance(d, str):
                raise ConfigError(
                    f"orch.toml: [roles.{name}] description must be a string of 1 to 500 "
                    f"characters, got {d!r}"
                )
            if not 1 <= len(d) <= 500:
                raise ConfigError(
                    f"orch.toml: [roles.{name}] description must be a string of 1 to 500 "
                    f"characters, got {len(d)} characters"
                )
            if _bad_chars(d):
                raise ConfigError(
                    f"orch.toml: [roles.{name}] description must not contain control "
                    "characters or line breaks"
                )
        if "plannable" in rc and not isinstance(rc["plannable"], bool):
            raise ConfigError(
                f"orch.toml: [roles.{name}] plannable must be true or false, "
                f"got {rc['plannable']!r}"
            )
        if "cross_family" in rc:
            if not isinstance(rc["cross_family"], bool):
                raise ConfigError(
                    f"orch.toml: [roles.{name}] cross_family must be true or false, "
                    f"got {rc['cross_family']!r}"
                )
            if rc.get("kind") != "review":
                raise ConfigError(
                    f"orch.toml: [roles.{name}] cross_family is only allowed on kind "
                    f'"review", got kind {rc.get("kind")!r}'
                )


def _check_role_tools(roles: dict, tools: dict) -> None:
    """Fail closed on a bad role `tools` list (ADR-0016 Decision 3); `tool` is not checked."""
    for name, rc in roles.items():
        if not isinstance(rc, dict):
            continue
        if "tool" in rc and "tools" in rc:
            raise ConfigError(f"orch.toml: [roles.{name}] sets both tool and tools; use one")
        if "tools" not in rc:
            continue
        lst = rc["tools"]
        if not isinstance(lst, list) or not lst or not all(isinstance(t, str) and t for t in lst):
            raise ConfigError(
                f"orch.toml: [roles.{name}] tools must be a non-empty list of tool names, "
                f"got {lst!r}"
            )
        for t in lst:
            if t not in tools:
                raise ConfigError(f"orch.toml: [roles.{name}] tools names an undefined tool {t!r}")
        for i, t in enumerate(lst):
            if t in lst[:i]:
                raise ConfigError(f"orch.toml: [roles.{name}] tools lists {t!r} twice")


def _check_role_need(roles: dict, tools: dict) -> None:
    """Validate `tier` and `needs` of every role (ADR-0088 Decision 3)."""
    for name, rc in roles.items():
        if not isinstance(rc, dict):
            continue
        where = f"[roles.{name}]"
        if "tier" in rc and rc["tier"] not in TIERS:
            raise ConfigError(
                f"orch.toml: {where} tier must be one of small, standard, frontier, "
                f"got {rc['tier']!r}"
            )
        if "needs" in rc:
            _check_capabilities(where, "needs", rc["needs"])
            if "tier" not in rc:
                raise ConfigError(f"orch.toml: {where} needs requires tier")
        if "tier" not in rc:
            continue
        needs = rc.get("needs", [])
        suffix = f" needs {needs}" if needs else ""
        for t in listed_tools(rc):
            if not _meets(tools, rc, t):
                raise ConfigError(
                    f"orch.toml: {where} tools names {t}, which does not meet tier "
                    f"{rc['tier']}{suffix}"
                )
        if not any(_meets(tools, rc, t) for t in tools):
            with_needs = f" with needs {needs}" if needs else ""
            raise ConfigError(f"orch.toml: {where} no tool meets tier {rc['tier']}{with_needs}")


def _meets(tools: dict, rc: dict, tool: str) -> bool:
    t = tools.get(tool) if isinstance(tool, str) else None
    tier = rc.get("tier")
    if not isinstance(t, dict) or t.get("tier") not in TIERS or tier not in TIERS:
        return False
    have, want = TIERS.index(t["tier"]), TIERS.index(tier)
    if have != want and not (rc.get("kind") == "review" and have > want):
        return False
    return set(rc.get("needs", [])) <= set(t.get("capabilities", []))


def meets(tool: str, rc: dict, cfg: Config) -> bool:
    """Whether `tool` meets the role's tier and needs (ADR-0088 Decision 3)."""
    return _meets(cfg.tools, rc, tool)


def listed_tools(rc: dict) -> list[str]:
    """rc["tools"] when set, else [rc["tool"]] when set, else [] (agentless kinds)."""
    if "tools" in rc:
        return list(rc["tools"])
    return [rc["tool"]] if rc.get("tool") else []


def role_tools(rc: dict, cfg: Config | None = None) -> list[str]:
    """The listed tools; for a role with `tier`, plus every other tool that meets the need."""
    listed = listed_tools(rc)
    if "tier" not in rc:
        return listed
    cfg = cfg or C
    result = listed + [t for t in cfg.tools if t not in listed and meets(t, rc, cfg)]
    if rc.get("kind") == "review":
        result.sort(key=lambda t: TIERS.index(cfg.tools[t]["tier"]) if meets(t, rc, cfg) else 0)
    return result


def derived_tools(rc: dict, cfg: Config | None = None) -> list[str]:
    """The tools role_tools adds beyond the listed ones, in order."""
    listed = listed_tools(rc)
    return [t for t in role_tools(rc, cfg) if t not in listed]


DEFAULT_DESCRIPTIONS: dict[str, str] = {
    "arch": "ADRs, schemas with examples, architecture docs.",
    "security-arch": "This repo's threat model, security requirements (REQ-*), risk register.",
    "impl-simple": "Small, fully specified changes: 1–3 files, about 150 changed lines at most, "
    "exact signatures, the files and functions to change named, no decisions needed.",
    "impl-complex": "Several files, refactoring, tricky logic, integration.",
    "impl-codex": "Isolated modules or scripts with a clear interface.",
    "test": "The security test cases of the REQs a change implements, plus edge cases and "
    "regressions. Create one after every security-sensitive implementation ticket and "
    "let it depend on it.",
    "plan": "Follow-up planning after arch/security-arch tickets.",
}


def role_description(name: str, rc: dict) -> str | None:
    """rc["description"] when set, else DEFAULT_DESCRIPTIONS.get(name)."""
    return rc["description"] if "description" in rc else DEFAULT_DESCRIPTIONS.get(name)


def propose_roles(cfg: Config) -> frozenset[str]:
    """The propose_role of every configured pipeline."""
    return frozenset(p["propose_role"] for p in cfg.pipelines.values())


def conflict_roles(cfg: Config) -> frozenset[str]:
    """The integration_conflict_role of every repo that sets one."""
    return frozenset(
        r["integration_conflict_role"]
        for r in getattr(cfg, "repos", {}).values()
        if isinstance(r, dict) and r.get("integration_conflict_role")
    )


def catalog_roles(cfg: Config, level: str, *, described: bool = True) -> list[str]:
    """Role names meeting rules 1-5 for `level` (1-4 with described=False), in
    configuration order; never the program test."""
    proposers = propose_roles(cfg) | conflict_roles(cfg)
    names = []
    for name, rc in cfg.roles.items():
        if not isinstance(rc, dict):
            continue
        if rc.get("kind") not in ("work", "plan"):
            continue
        if rc.get("level", "repo") != level or rc.get("plannable") is False:
            continue
        if name in proposers:
            continue
        if described and role_description(name, rc) is None:
            continue
        names.append(name)
    return names


def tool_strategy(tool: str, cfg: Config | None = None) -> str:
    return _strategy_name((cfg or C).tools[tool])


def tool_provider(tool: str, cfg: Config | None = None) -> str | None:
    return (cfg or C).tools[tool].get("provider")


def tool_family(tool: str, cfg: Config | None = None) -> str | None:
    return (cfg or C).tools[tool].get("family")


def tool_model(tool: str, cfg: Config | None = None) -> str | None:
    return (cfg or C).tools[tool].get("model")


def tool_tier(tool: str, cfg: Config | None = None) -> str | None:
    return (cfg or C).tools.get(tool, {}).get("tier")


def context_tokens(tool: str, cfg: Config | None = None) -> int:
    """The tool's context window in estimated tokens (unset: CONTEXT_TOKENS_DEFAULT)."""
    return (cfg or C).tools.get(tool, {}).get("context_tokens", CONTEXT_TOKENS_DEFAULT)


def prompt_share_pct(cfg: Config | None = None) -> int:
    """Percent of the context window a prompt's variable parts may use."""
    return (cfg or C).general.get("prompt_share_pct", PROMPT_SHARE_DEFAULT)


def prompt_caps(db: str, cfg: Config | None = None) -> dict[str, int]:
    """Per-kind caps of a repo: the defaults merged with [repos.<db>.prompt_caps]."""
    return {**PROMPT_CAP_DEFAULTS, **(cfg or C).repos[db].get("prompt_caps", {})}


def find_config(explicit: str | None = None) -> Path:
    """--config, then $ORCH_CONFIG, then orch.toml in the working directory or a parent."""
    if explicit:
        return Path(explicit)
    if os.environ.get("ORCH_CONFIG"):
        return Path(os.environ["ORCH_CONFIG"])
    for d in [Path.cwd(), *Path.cwd().parents]:
        if (d / CONFIG_NAME).is_file():
            return d / CONFIG_NAME
    raise SystemExit(
        f"No {CONFIG_NAME} found. Run `orch init` in your system repo or pass --config."
    )


# ------------------------------------------------------------------ repo helpers


def repo_path(db: str) -> Path:
    return (C.root / C.repos[db]["path"]).resolve()


def base_of(db: str) -> str:
    return C.repos[db].get("base_branch", "main")


def integration_branches(db: str) -> bool:
    return C.repos[db].get("integration_branches", False) is True


def integration_conflict_role(db: str) -> str:
    return C.repos[db].get("integration_conflict_role", "")


def level_of(db: str) -> str:
    return C.repos[db].get("level", "repo")


# Level decisions ("does this repo route to system roles?") use is_system_level(db).
# Identity uses ("which repo coordinates?": all_dbs order, question mirrors, the
# $SYSTEM_* placeholders, the default repo of `orch plan`) keep using C.system.
def is_system_level(db: str) -> bool:
    return level_of(db) == "system"


def all_dbs() -> list[str]:
    return [C.system] + [d for d in C.repos if d != C.system]


def root_of(tid: str) -> str | None:
    """Hierarchical Beads IDs: the epic of `x-1a2b.3.1` is `x-1a2b`."""
    return tid.split(".")[0] if "." in tid else None


def key(db: str, tid: str) -> str:
    return f"{db}:{tid}"
