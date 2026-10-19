"""Workspace configuration: discovery of orch.toml, derived paths, prompt lookup.

The configuration file lives in the system repo of a workspace. Its directory is
the dispatcher's home: runtime data goes to <home>/.orchestra/.
"""

from __future__ import annotations

import os
import re
import string
import tomllib
from collections.abc import Callable
from importlib import resources
from pathlib import Path

from .util import log

CONFIG_NAME = "orch.toml"
DEFAULT_GATE_SHELL: list[str] = ["bash", "-lc"]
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
CANDIDATES_DEFAULTS: dict = {
    "role": "rank",
    "autonomy": 0,
    "on_change_merged": False,
    "every_h": None,
}


class ConfigError(ValueError):
    """orch.toml has a value of the wrong shape; the message names the key."""


def _check_general(general: dict) -> None:
    if "max_sendbacks" in general:
        value = general["max_sendbacks"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ConfigError(
                f"orch.toml: [general] max_sendbacks must be an integer >= 1, got {value!r}"
            )
    if "wip_limit" in general:
        value = general["wip_limit"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ConfigError(
                f"orch.toml: [general] wip_limit must be an integer >= 0, got {value!r}"
            )
    if "journal" in general and not isinstance(general["journal"], bool):
        raise ConfigError(
            f"orch.toml: [general] journal must be true or false, got {general['journal']!r}"
        )


def _check_gate_keys(general: dict, repos: dict) -> None:
    shell = general.get("gate_shell", DEFAULT_GATE_SHELL)
    if not isinstance(shell, list) or not shell or not all(isinstance(x, str) and x for x in shell):
        raise ConfigError(
            "orch.toml: [general] gate_shell must be a non-empty list of non-empty strings, "
            f"got {shell!r}"
        )
    for db, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        for name in ("gate_setup", "attempt_test_command", "gate_rerun"):
            if name in repo and not isinstance(repo[name], str):
                raise ConfigError(
                    f"orch.toml: [repos.{db}] {name} must be a string, got {repo[name]!r}"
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

    def load(self, path: Path) -> Config:
        path = Path(path).resolve()
        self._mtime_ns = path.stat().st_mtime_ns
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        self.path, self.home, self.raw = path, path.parent, data
        self.general = data.get("general", {})
        self.workspace = data["workspace"]
        self.repos = data["repos"]
        _check_general(self.general)
        _check_gate_keys(self.general, self.repos)
        _check_approval(self.repos)
        self.gate_shell = list(self.general.get("gate_shell", DEFAULT_GATE_SHELL))
        self.roles = data["roles"]
        self.tools = data.get("tools", {})
        _check_tool_keys(self.tools)
        _check_role_tools(self.roles, self.tools)
        _check_summary_role(self.roles)
        _check_rank_roles(self.roles)
        self.notify = data.get("notify", {})
        self.plugins = data.get("plugins", {})
        self.system = self.workspace["system_repo"]
        _check_candidates(data.get("candidates"), self.roles, self.repos, self.system)
        self.candidates = {**CANDIDATES_DEFAULTS, **(data.get("candidates") or {})}
        _check_workspace_structure(self.system, self.repos)
        ws = self.workspace
        self.root = (self.home / ws.get("root", "..")).resolve()
        self.wt_root = self.root / ws.get("worktree_root", ".orch-worktrees")
        self.snap = self.root / ws.get("snapshot_root", ".orch-snapshot")
        self.data = self.home / ws.get("data_dir", ".orchestra")
        self.qdir = self.data / "questions"
        self.logs = self.data / "logs"
        self.pending = self.data / "decisions"
        self.state_file = self.data / "state.json"
        self.prompts_dir = self.home / ws["prompts_dir"] if ws.get("prompts_dir") else None
        # Agents call the generated <data_dir>/bin/orch-agent wrapper (ADR-0007 Decision 1).
        self.orch_cmd = "orch-agent"
        self.loaded = True
        return self

    def reload_if_changed(self) -> None:
        """Re-read orch.toml when its mtime changes. Plugins are not reloaded (startup-only)."""
        try:
            new_mtime = self.path.stat().st_mtime_ns
        except OSError:
            return
        if new_mtime == self._mtime_ns:
            return
        try:
            fresh = Config().load(self.path)
            for check in POST_LOAD_CHECKS:
                check(fresh)
        except Exception as exc:  # noqa: BLE001
            log(f"config reload failed: {exc}")
            return
        old_plugins = self.plugins
        self.__dict__.update(fresh.__dict__)
        self.plugins = old_plugins  # not reloaded; restart orch to pick up plugin changes
        log("config reloaded")

    def prompt_text(self, name: str) -> str:
        """A prompt from the workspace's prompts_dir if present, else the bundled default."""
        if self.prompts_dir and (self.prompts_dir / name).exists():
            return (self.prompts_dir / name).read_text(encoding="utf-8")
        return resources.files("beads_orch").joinpath("prompts", name).read_text(encoding="utf-8")


C = Config()

# Checks run on a freshly loaded config before a reload replaces the current one;
# `strategies` appends to it at import.
POST_LOAD_CHECKS: list[Callable[[Config], None]] = []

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


def _check_tool_keys(tools: dict) -> None:
    for name, t in tools.items():
        for key in ("agent", "provider", "family", "model"):
            if key in t and not (isinstance(t[key], str) and t[key]):
                raise ConfigError(
                    f"orch.toml: [tools.{name}] {key} must be a non-empty string, got {t[key]!r}"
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


def _check_candidates(table: object, roles: dict, repos: dict, system: str) -> None:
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
        if a == 3 and isinstance(a, int) and not isinstance(a, bool):
            raise ConfigError(
                f"{where} autonomy = 3 needs the change pipeline (beads-orch-m62), which this "
                "version does not have; use 0, 1 or 2"
            )
        if not (_is_int(a, 0) and a <= 2):
            raise ConfigError(f"{where} autonomy must be 0, 1 or 2, got {a!r}")
    if "on_change_merged" in table and not isinstance(table["on_change_merged"], bool):
        raise ConfigError(
            f"{where} on_change_merged must be true or false, got {table['on_change_merged']!r}"
        )
    if "every_h" in table and not _is_int(table["every_h"], 1):
        raise ConfigError(f"{where} every_h must be an integer >= 1, got {table['every_h']!r}")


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


def role_tools(rc: dict) -> list[str]:
    """rc["tools"] when set, else [rc["tool"]] when set, else [] (agentless kinds)."""
    if "tools" in rc:
        return list(rc["tools"])
    return [rc["tool"]] if rc.get("tool") else []


def tool_strategy(tool: str, cfg: Config | None = None) -> str:
    return _strategy_name((cfg or C).tools[tool])


def tool_provider(tool: str, cfg: Config | None = None) -> str | None:
    return (cfg or C).tools[tool].get("provider")


def tool_family(tool: str, cfg: Config | None = None) -> str | None:
    return (cfg or C).tools[tool].get("family")


def tool_model(tool: str, cfg: Config | None = None) -> str | None:
    return (cfg or C).tools[tool].get("model")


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
