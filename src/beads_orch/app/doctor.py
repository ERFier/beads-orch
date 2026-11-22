"""orch doctor's check registry and checks (ADR-0023)."""

from __future__ import annotations

import dataclasses
import itertools
import json
import ntpath
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit
from urllib.request import url2pathname

from .. import __version__
from ..adapters import containers, openspec, skills
from ..adapters import gate as gate_adapter
from ..adapters import strategies as _strategies  # noqa: F401  (registers the strategies)
from ..adapters.beads import bd as beads
from ..adapters.beads import tracker
from ..adapters.git import vcs
from ..adapters.git.ops import _tree_file, tree_file
from ..adapters.strategies import Strategy
from ..core.text import one_line
from ..platform import agent_env, confkeys, journal, secrets
from ..platform.config import (
    TIERS,
    Config,
    all_dbs,
    base_of,
    catalog_roles,
    derived_tools,
    listed_tools,
    own_agent_workspace,
    repo_path,
    role_description,
    role_tools,
    tool_strategy,
    tool_tier,
)
from ..platform.hooks import (
    BUILTIN_STEP_KINDS,
    REVIEW_PROVIDERS,
    STRATEGIES,
    Feature,
    features,
    has_key,
    register_feature,
)
from ..platform.util import (
    child_env,
    direct_url_editable,
    git,
    own_group,
    program_path,
    sh,
    temp_usage,
)
from ..services import boundaries, singlepaths, sizebudget
from .pipeline import run as _pipeline  # noqa: F401  (registers the built-in features)

STATUSES = ("ok", "warn", "fail")
SCOPES = ("host", "repo", "tool")
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_FLAGS = (None, "gate", "live")
_INVALID = "check returned an invalid result"
PROBE_TIMEOUT = 10
BD_DOLT_MIN = (1, 0, 0)
_CONFIG_HINT = "fix orch.toml or pass --config"
_PROBE_BYTES = 64 * 1024
_ORCH_MAX = 20
_ORCH_PROBES = 6
_SHEBANG_BYTES = 512
_DIRECT_URL_MAX = 10
LIVE_PROMPT = "Reply with OK."
LIVE_TIMEOUT = 120
REVIEW_LS_TIMEOUT = 60
GATE_TIMEOUT_MAX = 600
_GATE_FIELDS = (
    "test_command",
    "integration_test_command",
    "standalone_test_command",
    "attempt_test_command",
    "attempt_check_command",
    "gate_rerun",
    "fix_command",
)
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PROGRAM_RE = re.compile(r"^[A-Za-z0-9_./+][A-Za-z0-9_./+-]{0,199}$")
_NT = os.name == "nt"
_UNC_PREFIXES = ("//", "\\\\", "/\\", "\\/")
# a subset of \S{1,60}: version characters only, so no probe output can reach a Line
_ORCH_VERSION_RE = re.compile(r"orch ([0-9A-Za-z.+_!-]{1,60})\s*")
_DIRECT_URL_GLOBS = (
    "lib/python3*/site-packages/beads_orch-*.dist-info/direct_url.json",
    "Lib/site-packages/beads_orch-*.dist-info/direct_url.json",
)
VERSION_RE = re.compile(r"(?<![\w.])v?(\d{1,4}\.\d{1,4}(?:\.\d{1,6})?(?:[-+][0-9A-Za-z.-]{1,40})?)")


class Result(NamedTuple):
    status: str  # "ok" | "warn" | "fail"
    message: str
    hint: str = ""  # shown for warn and fail only


@dataclass(frozen=True)
class Context:
    cfg: Config | None  # None when the configuration did not load
    config_error: str | None  # the reason, for the `config` check
    repos: tuple[str, ...]  # all_dbs() order; () without config
    tools: tuple[str, ...]  # tools referenced by a role, first reference first; () without config
    deep: bool = False  # --gate
    live: bool = False  # --live
    item: str | None = None  # the current repo db or tool name; None for host checks


def _cfg(ctx: Context) -> Config:
    """The loaded configuration; checks that need it are skipped without one."""
    if ctx.cfg is None:
        raise RuntimeError("check needs a loaded configuration")
    return ctx.cfg


def _item(ctx: Context) -> str:
    """The current repo db or tool name; per-item checks always get one."""
    if ctx.item is None:
        raise RuntimeError("check needs an item")
    return ctx.item


@dataclass(frozen=True)
class Check:
    name: str  # NAME_RE
    scope: str  # SCOPES
    fn: Callable[[Context], list[Result]]
    needs_config: bool = True  # skipped when ctx.cfg is None
    flag: str | None = None  # None, "gate" or "live": runs only with that flag
    doc: str = ""  # one line for --list


class Line(NamedTuple):
    check: str  # the check name
    label: str  # name (host) or "name:item" (repo, tool)
    status: str
    message: str
    hint: str


_REGISTRY: list[Check] = []


def register(check: Check) -> Check:
    if not isinstance(check.name, str) or not NAME_RE.match(check.name):
        raise ValueError(f"doctor check name {check.name!r} does not match {NAME_RE.pattern}")
    if check.scope not in SCOPES:
        raise ValueError(f"doctor check '{check.name}' has unknown scope {check.scope!r}")
    if check.flag not in _FLAGS:
        raise ValueError(f"doctor check '{check.name}' has unknown flag {check.flag!r}")
    if any(c.name == check.name for c in _REGISTRY):
        raise ValueError(f"doctor check '{check.name}' is already registered")
    _REGISTRY.append(check)
    return check


def checks() -> list[Check]:
    return list(_REGISTRY)


def _tool_resolves(cfg: Config, tool: str) -> bool:
    """Whether the tool's program is found; a tool without `cmd` counts as resolving."""
    cmd = cfg.tools.get(tool, {}).get("cmd", [])
    return not (cmd and cmd[0]) or resolve_program(cmd[0]) is not None


def make_context(cfg: Config | None, error: str | None = None) -> Context:
    if cfg is None:
        return Context(cfg=None, config_error=error, repos=(), tools=())
    tools: list[str] = []
    for rc in cfg.roles.values():
        for tool in listed_tools(rc):
            if tool not in tools:
                tools.append(tool)
        if "tier" in rc:
            for tool in derived_tools(rc, cfg):
                if tool not in tools and _tool_resolves(cfg, tool):
                    tools.append(tool)
    return Context(cfg=cfg, config_error=error, repos=tuple(all_dbs()), tools=tuple(tools))


def _clean(text: str, n: int) -> str:
    """Replace every non-printable character with `?`, then cut to `n` characters."""
    return "".join(ch if ch.isprintable() else "?" for ch in text)[:n]


def _line(check: Check, item: str | None, status: str, message: str, hint: str) -> Line:
    label = check.name if item is None else f"{check.name}:{_clean(item, 100)}"
    return Line(check.name, label, status, _clean(message, 300), _clean(hint, 200))


def _valid(value: object) -> bool:
    return (
        isinstance(value, Result)
        and value.status in STATUSES
        and isinstance(value.message, str)
        and isinstance(value.hint, str)
    )


def _call(check: Check, ctx: Context, item: str | None) -> list[Line]:
    try:
        results = check.fn(dataclasses.replace(ctx, item=item))
    except Exception as e:  # noqa: BLE001 - a check must never stop the others
        return [_line(check, item, "fail", f"check raised {type(e).__name__}: {e}", "")]
    if not isinstance(results, list):
        return [_line(check, item, "fail", _INVALID, "")]
    return [
        _line(check, item, r.status, r.message, r.hint)
        if _valid(r)
        else _line(check, item, "fail", _INVALID, "")
        for r in results
    ]


def run(
    ctx: Context,
    only: Collection[str] | None = None,
    deep: bool = False,
    live: bool = False,
    report: Callable[[Line], None] | None = None,
) -> list[Line]:
    if only is not None:
        known = {c.name for c in _REGISTRY}
        for name in only:
            if name not in known:
                raise KeyError(name)
    ctx = dataclasses.replace(ctx, deep=deep, live=live)
    flags = {"gate": deep, "live": live}
    lines: list[Line] = []
    for check in checks():
        if only is not None and check.name not in only:
            continue
        if check.flag is not None and not flags[check.flag]:
            continue
        if check.needs_config and ctx.cfg is None:
            continue
        if check.scope == "host":
            items: tuple[str | None, ...] = (None,)
        elif check.scope == "repo":
            items = ctx.repos
        else:
            items = ctx.tools
        for item in items:
            for line in _call(check, ctx, item):
                lines.append(line)
                if report is not None:
                    report(line)
    return lines


def resolve_program(prog: str) -> str | None:
    return program_path(prog)


def resolve_gate_shell(gate_shell: list[str]) -> str | None:
    """Resolve gate_shell[0]: by PATH when it has no directory part, else as an executable file."""
    prog = gate_shell[0]
    if os.path.dirname(prog):
        path = Path(prog)
        return str(path) if path.is_file() and os.access(prog, os.X_OK) else None
    return resolve_program(prog)


def _shell_probe(argv: list[str]) -> list[str]:
    """Return failure messages (empty on success) for the shell cwd check."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / ".orch-preflight").touch()
        env = child_env()
        r = subprocess.run(
            [*argv, "test -f .orch-preflight"],
            cwd=tmp,
            env=env,
            capture_output=True,
            **own_group(),
        )
        if r.returncode != 0:
            return [f"gate shell {argv[0]}: ignores working directory (probe dir: {tmpdir!r})"]
    return []


def _programs(ctx: Context) -> list[Result]:
    cfg = _cfg(ctx)
    # (program -> label) — dict preserves insertion order; first entry wins on dup.
    to_check: dict[str, str] = {"bd": "bd", "git": "git"}
    tool_first_role: dict[str, str] = {}
    for role_name, role_cfg in cfg.roles.items():
        for tool_name in listed_tools(role_cfg):
            if tool_name in tool_first_role:
                continue
            tool_first_role[tool_name] = role_name
            cmd = cfg.tools.get(tool_name, {}).get("cmd", [])
            if cmd and cmd[0] and cmd[0] not in to_check:
                to_check[cmd[0]] = f"tool:{tool_name}, role:{role_name}"
    for db, repo_cfg in cfg.repos.items():
        for field in ("openspec_archive", "openspec_validate"):
            val = repo_cfg.get(field, "")
            if not val:
                continue
            words = val.split()
            if words and words[0] not in to_check:
                to_check[words[0]] = f"{field} in {db}"
    fails: list[Result] = []
    warns: list[Result] = []
    for role_name, role_cfg in cfg.roles.items():
        if not isinstance(role_cfg, dict) or "tier" not in role_cfg:
            continue
        for tool_name in derived_tools(role_cfg, cfg):
            cmd = cfg.tools.get(tool_name, {}).get("cmd", [])
            prog = cmd[0] if cmd else ""
            if prog and resolve_program(prog) is None:
                warns.append(
                    Result(
                        "warn",
                        f"{prog}: not found on PATH"
                        f" (tool:{tool_name}, role:{role_name} (derived, skipped while missing))",
                        f"install {prog} or add its directory to PATH",
                    )
                )
        if role_tools(role_cfg, cfg) and not any(
            _tool_resolves(cfg, t) for t in role_tools(role_cfg, cfg)
        ):
            fails.append(
                Result(
                    "fail",
                    f"role {role_name}: no tool resolves on PATH",
                    f"install a program of one of [roles.{role_name}] tools or its tier's tools",
                )
            )
    for prog, label in to_check.items():
        resolved = resolve_program(prog)
        if resolved is None:
            fails.append(
                Result(
                    "fail",
                    f"{prog}: not found on PATH ({label})",
                    f"install {prog} or add its directory to PATH",
                )
            )
        elif label.startswith("tool:") and Path(resolved).suffix.lower() in (".cmd", ".bat"):
            warns.append(
                Result(
                    "warn",
                    f"{label} resolves to {resolved!r},"
                    " a .cmd/.bat shim; the untrusted prompt reaches it through"
                    " cmd.exe batch-argument rules"
                    " (mitigated by Python 3.11.9+/3.12.3+ unsafe-argument rejection)",
                )
            )
    if fails:
        return [*fails, *warns]
    return [Result("ok", f"{len(to_check)} programs found"), *warns]


def _role_escalation(ctx: Context) -> list[Result]:
    roles = _cfg(ctx).roles
    out: list[Result] = []
    for a, ra in roles.items():
        target = ra.get("escalate_to") if isinstance(ra, dict) else None
        if not isinstance(target, str) or not target:
            continue
        rb = roles.get(target)
        if not isinstance(rb, dict):
            continue
        if (
            role_tools(ra) == role_tools(rb)
            and ra.get("prompt") == rb.get("prompt")
            and (ra.get("notes") or None) == (rb.get("notes") or None)
        ):
            out.append(
                Result(
                    "warn",
                    f"escalation from {a} to {target} is only a retry: "
                    "same tools, prompt and notes",
                    f"give [roles.{target}] another tool, prompt or notes, "
                    f"or change escalate_to in [roles.{a}]",
                )
            )
    return out or [Result("ok", "no escalation is only a retry", "")]


def _tier_family_warnings(cfg: Config) -> list[Result]:
    out: list[Result] = []
    seen: set[tuple[str, str, str, str]] = set()
    default_review = getattr(cfg, "general", {}).get(
        "security_review_role", confkeys.default("general.security_review_role")
    )
    for work_name, work in cfg.roles.items():
        if not isinstance(work, dict) or work.get("kind") != "work":
            continue
        names = [default_review]
        if isinstance(work.get("review_role"), str) and work["review_role"]:
            names.insert(0, work["review_role"])
        for review_name in names:
            review = cfg.roles.get(review_name)
            if (
                not isinstance(review, dict)
                or review.get("kind") != "review"
                or review.get("cross_family") is not True
                or "tier" not in review
            ):
                continue
            reach = [
                (_strategies.effective_family(t, cfg), tool_tier(t, cfg))
                for t in role_tools(review, cfg)
            ]
            pairs = {
                (_strategies.effective_family(t, cfg), tool_tier(t, cfg))
                for t in role_tools(work, cfg)
            }
            for fam, tier in sorted(pairs, key=lambda p: (p[0], str(p[1]))):
                if tier not in TIERS:
                    continue
                key = (review_name, work_name, fam, tier)
                if key in seen:
                    continue
                if not any(
                    f != fam and t in TIERS and TIERS.index(t) >= TIERS.index(tier)
                    for f, t in reach
                ):
                    seen.add(key)
                    out.append(
                        Result(
                            "warn",
                            f"review role {review_name} cannot reach a family other than"
                            f" {fam} at tier {tier} or higher for {work_name}"
                            + (
                                " (general.security_review_role also runs the change security"
                                " review in repos with integration branches)"
                                if review_name == default_review
                                else ""
                            ),
                            f"add a tool of tier {tier} or higher of another family"
                            f" to [roles.{review_name}] tools",
                        )
                    )
    return out


def _role_catalog(ctx: Context) -> list[Result]:
    cfg = _cfg(ctx)
    levels: list[str] = []
    for repo_cfg in cfg.repos.values():
        level = repo_cfg.get("level", "repo") if isinstance(repo_cfg, dict) else "repo"
        if level not in levels:
            levels.append(level)
    out: list[Result] = []
    seen: set[str] = set()
    for level in levels:
        for name in catalog_roles(cfg, level, described=False):
            if name in seen or role_description(name, cfg.roles[name]) is not None:
                continue
            seen.add(name)
            out.append(
                Result(
                    "warn",
                    f"role {name} is plannable but has no description; "
                    "the planner prompts leave it out",
                    f"set description in [roles.{name}], or plannable = false",
                )
            )
    for name, rc in cfg.roles.items():
        if not isinstance(rc, dict) or rc.get("kind") != "review":
            continue
        if rc.get("cross_family") is not True:
            continue
        tools = role_tools(rc, cfg)
        families = {_strategies.effective_family(t, cfg) for t in tools}
        if tools and len(families) == 1:
            out.append(
                Result(
                    "warn",
                    f"review role {name} has cross_family = true, "
                    f"but all its tools are of family {next(iter(families))}",
                    f"add a tool of another family to [roles.{name}] tools",
                )
            )
    out.extend(_tier_family_warnings(cfg))
    return out or [Result("ok", "every plannable role has a description", "")]


def _config_coverage(ctx: Context) -> list[Result]:
    cfg = _cfg(ctx)
    out: list[Result] = []
    configured_count = 0
    not_applicable_count = 0
    for feature in features():
        if feature.default_on:
            continue
        try:
            applies = True if feature.applies is None else feature.applies(cfg)
            if type(applies) is not bool:
                out.append(
                    Result(
                        "warn",
                        f"{feature.name}: feature check returned an invalid result",
                        f"see {feature.docs}",
                    )
                )
                continue
            if not applies:
                not_applicable_count += 1
                continue

            configured = (
                any(has_key(cfg.raw, key) for key in feature.keys)
                if feature.configured is None
                else feature.configured(cfg)
            )
            if type(configured) is not bool:
                out.append(
                    Result(
                        "warn",
                        f"{feature.name}: feature check returned an invalid result",
                        f"see {feature.docs}",
                    )
                )
                continue
            if not configured:
                keys = " or ".join(feature.keys)
                out.append(
                    Result(
                        "warn",
                        f"{feature.name} (since {feature.since}) is not set up: {feature.summary}",
                        f"add {keys}; see {feature.docs}",
                    )
                )
                continue

            configured_count += 1
            problems = [] if feature.check is None else feature.check(cfg)
            if not isinstance(problems, list) or any(
                not isinstance(problem, str) for problem in problems
            ):
                out.append(
                    Result(
                        "warn",
                        f"{feature.name}: feature check returned an invalid result",
                        f"see {feature.docs}",
                    )
                )
                continue
            out.extend(
                Result("warn", f"{feature.name}: {problem}", f"see {feature.docs}")
                for problem in problems
            )
        except Exception as e:  # noqa: BLE001 - feature checks must not stop doctor
            out.append(
                Result(
                    "warn",
                    f"{feature.name}: feature check raised {type(e).__name__}: {e}",
                    f"see {feature.docs}",
                )
            )
    return out or [
        Result(
            "ok",
            f"{configured_count} features set up, {not_applicable_count} not applicable",
        )
    ]


def _gate_shell(ctx: Context) -> list[Result]:
    gate_shell = _cfg(ctx).gate_shell
    resolved = resolve_gate_shell(gate_shell)
    if resolved is None:
        return [
            Result(
                "fail",
                f"gate shell {gate_shell[0]}: not found",
                "install the shell or set [general] gate_shell to one that exists",
            )
        ]
    hint = "set [general] gate_shell to a shell that keeps the working directory"
    failures = _shell_probe([resolved, *gate_shell[1:]])
    return [
        Result("ok", f"gate shell is {resolved}"),
        *(Result("fail", m, hint) for m in failures),
    ]


def version_of(text: str) -> str | None:
    """The first version number in `text`, cut to 60 characters, else None."""
    m = VERSION_RE.search(text)
    return m.group(1)[:60] if m else None


def _probe(
    argv: list[str], extra_env: dict[str, str] | None = None, unset: tuple[str, ...] = ()
) -> tuple[int | None, str, str]:
    """Run a fixed argv with a timeout and tree kill; (returncode, stdout, stderr) bounded.

    A timeout gives `(None, "", "")`; a missing program raises FileNotFoundError/OSError.
    """
    try:
        r = sh(
            argv,
            cwd=tempfile.gettempdir(),
            check=False,
            timeout=PROBE_TIMEOUT,
            extra_env=extra_env,
            group=True,
            unset=unset,
        )
    except subprocess.TimeoutExpired:
        return None, "", ""
    return r.returncode, (r.stdout or "")[:_PROBE_BYTES], (r.stderr or "")[:_PROBE_BYTES]


def _python(ctx: Context) -> list[Result]:
    v = sys.version_info
    if v < (3, 11):
        return [
            Result(
                "fail",
                f"Python {v[0]}.{v[1]}.{v[2]} is too old",
                "install Python 3.11 or newer",
            )
        ]
    return [Result("ok", f"Python {v[0]}.{v[1]}.{v[2]} ({sys.executable})")]


def _read_regular(p: Path, limit: int) -> bytes | None:
    """At most `limit` + 1 bytes of a regular file opened without blocking; None otherwise."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(p, flags)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        return os.read(fd, limit + 1)
    except OSError:
        return None
    finally:
        os.close(fd)


def _orch_candidates(path_env: str) -> list[Path]:
    """Every `orch` executable on `path_env`, in order, by distinct real path, at most 20."""
    name = "orch.exe" if os.name == "nt" else "orch"
    found: list[Path] = []
    seen: set[str] = set()
    for entry in path_env.split(os.pathsep):
        if not entry or not os.path.isabs(entry):
            continue
        p = Path(entry) / name
        if not p.is_file() or (os.name != "nt" and not os.access(p, os.X_OK)):
            continue
        real = os.path.realpath(p)
        if real in seen:
            continue
        seen.add(real)
        found.append(p)
        if len(found) >= _ORCH_MAX:
            break
    return found


def _shebang_interpreter(p: Path) -> str | None:
    """The interpreter a script's `#!` line names (through `env`), resolved on PATH, else None."""
    if p.suffix.lower() == ".exe":
        return None
    head = _read_regular(p, _SHEBANG_BYTES - 1)
    if head is None or not head.startswith(b"#!"):
        return None
    lines = head.decode("utf-8", errors="replace").splitlines()
    tokens = lines[0][2:].split()
    if not tokens:
        return None
    prog = tokens[0]
    if Path(prog).name == "env":
        rest = tokens[1:]
        while rest and rest[0].startswith("-"):
            rest.pop(0)
        if not rest:
            return None
        prog = rest[0]
    return shutil.which(prog)


def _editable_sources(roots: list[Path]) -> list[str | None]:
    """The `url` of each editable `direct_url.json` below `roots` (None without one)."""
    matches: list[Path] = []
    for root in roots:
        for pattern in _DIRECT_URL_GLOBS:
            try:
                matches.extend(itertools.islice(root.glob(pattern), _DIRECT_URL_MAX))
            except OSError:
                continue
    urls: list[str | None] = []
    for m in dict.fromkeys(matches[:_DIRECT_URL_MAX]):
        raw = _read_regular(m, _PROBE_BYTES)
        if raw is None or len(raw) > _PROBE_BYTES:
            continue
        text = raw.decode("utf-8", errors="replace")
        if not direct_url_editable(text):
            continue
        url = json.loads(text).get("url")
        urls.append(url[:300] if isinstance(url, str) else None)
    return urls


def _editable_text(url: str | None) -> str:
    """The editable source as text; existence is checked only for a local `file://` URL."""
    if url is None:
        return "an editable install (source unknown)"
    try:
        parts = urlsplit(url)
    except ValueError:
        return f"an editable install of {url}"
    if parts.scheme != "file" or parts.netloc not in ("", "localhost"):
        return f"an editable install of {url}"
    text_only = f"an editable install of {url}"
    if not parts.path.startswith("/"):
        return text_only
    try:
        path = url2pathname(parts.path)
    except (OSError, ValueError):
        return text_only
    if _NT:
        if path[:1] in ("\\", "/") or not re.fullmatch(r"[A-Za-z]:", ntpath.splitdrive(path)[0]):
            return text_only
    elif path[:2] in _UNC_PREFIXES:
        return text_only
    gone = "" if os.path.isdir(path) else " (missing)"
    return f"an editable install of {path}{gone}"


def _orch_version(path: Path) -> tuple[str | None, str]:
    """(version, failure) of `path --version`; version None means it does not run."""
    try:
        code, out, _ = _probe([str(path), "--version"])
    except OSError:
        return None, "exit 127"
    if code is None:
        return None, "timed out"
    m = _ORCH_VERSION_RE.fullmatch(out) if code == 0 else None
    if m is None:
        return None, f"exit {code}"
    return m.group(1), ""


def _install(ctx: Context) -> list[Result]:
    cands = _orch_candidates(os.environ.get("PATH", ""))
    if not cands:
        return [
            Result(
                "warn",
                f"no orch on PATH (this orch: {sys.argv[0]})",
                "install with pipx install beads-orch, or add its bin directory to PATH",
            )
        ]
    first = cands[0]
    version, why = _orch_version(first)
    if version is None:
        msg = f"{first} does not run ({why})"
        for other in cands[1:_ORCH_PROBES]:
            v, _ = _orch_version(other)
            if v is not None:
                msg += f"; working install further down PATH: {other} (orch {v})"
                break
        return [Result("fail", msg, f"remove or fix {first}; check for a stale editable install")]
    parts: list[str] = []
    if len(cands) > 1:
        parts.append("several orch on PATH: " + ", ".join(str(c) for c in cands))
    roots = [first.parent.parent]
    interp = _shebang_interpreter(first)
    if interp:
        roots.append(Path(interp).parent.parent)
    for url in _editable_sources(roots)[:1]:
        parts.append(f"{first} is {_editable_text(url)}")
    if version != __version__:
        parts.append(f"orch on PATH is {version}, this orch is {__version__}")
    if parts:
        return [Result("warn", "; ".join(parts), f"keep one orch on PATH; first is {first}")]
    return [Result("ok", f"{first} (orch {version})")]


def _version_tuple(v: str) -> tuple[int, ...]:
    m = re.match(r"\d+(?:\.\d+)*", v)
    if m is None:
        raise ValueError(f"not a version: {v[:40]!r}")
    return tuple(int(x) for x in m.group(0).split("."))


def _bd(ctx: Context) -> list[Result]:
    try:
        code, out, err = _probe(["bd", "version"], unset=("BEADS_DIR",))
    except OSError:
        return [
            Result(
                "fail",
                "bd not found on PATH",
                "install a Dolt-based Beads release (bd dolt … exists)",
            )
        ]
    v = version_of(out) or version_of(err) if code == 0 else None
    if v is None:
        return [Result("warn", "bd version not recognised")]
    if _version_tuple(v) < BD_DOLT_MIN:
        return [Result("warn", f"bd {v} predates the Dolt backend")]
    try:
        helps = [
            _probe(["bd", cmd, "--help"], unset=("BEADS_DIR",)) for cmd in ("create", "update")
        ]
    except OSError:
        helps = [(None, "", "")] * 2
    missing = beads.missing_metadata_flags(helps[0][1] + helps[0][2], helps[1][1] + helps[1][2])
    if "--claim" not in set(re.findall(r"--[\w-]+", helps[1][1] + helps[1][2])):
        missing.append("--claim")
    if missing:
        return [_bd_missing(flag) for flag in missing]
    return [Result("ok", f"bd {v} (Dolt-based)")]


def _bd_missing(flag: str) -> Result:
    # ADR-0181 D3: a missing metadata flag means orch cannot set gate commands.
    if flag == "--claim":
        return Result("fail", f"bd lacks {flag}", "install bd 1.3.1 or later")
    return Result(
        "fail",
        f"bd lacks {flag}; orch cannot set gate commands",
        "install bd 1.3.1 or later",
    )


def _stem(word: str) -> str:
    name = re.split(r"[/\\]", word)[-1].lower()
    for ext in (".cmd", ".exe"):
        if name.endswith(ext):
            name = name[: -len(ext)]
    return name


def _openspec(ctx: Context) -> list[Result]:
    first = ""
    for repo_cfg in _cfg(ctx).repos.values():
        for field in ("openspec_archive", "openspec_validate"):
            words = str(repo_cfg.get(field, "") or "").split()
            if any(_stem(w) == "openspec" for w in words):
                first = first or words[0]
    if not first:
        return []
    if _stem(first) == "openspec":
        return _version_part(first, ("--version",), "openspec")
    if resolve_program(first) is None:
        return [Result("fail", f"{first} not found on PATH", f"install {first} or add it to PATH")]
    return [Result("ok", f"{first} resolves; version not probed")]


def _skills_dir(ctx: Context) -> list[Result]:
    skills_dir = getattr(_cfg(ctx), "skills_dir", None)
    if skills_dir is None or not skills_dir.is_dir():
        return [Result("ok", "no skills_dir")]

    results: list[Result] = []
    matches = 0
    for skill in skills.bundled():
        path = skills_dir / skill.name / "SKILL.md"
        if not path.exists() and not path.is_symlink():
            continue
        data = _read_regular(path, 1 << 20)
        text: str | None = None
        if data is not None and len(data) <= 1 << 20:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = None
        if text is None:
            results.append(
                Result(
                    "warn", f"skills_dir file {skill.name}/SKILL.md is not a readable regular file"
                )
            )
        elif text != skill.text:
            results.append(
                Result(
                    "warn",
                    f"skills_dir override {skill.name} differs from the bundled skill of orch "
                    f"{__version__}; it gets no bundled changes",
                    f"compare it with the bundled skill {skill.name}, take what applies, or "
                    "delete the override to use the bundled skill",
                )
            )
        else:
            matches += 1
    return results or [Result("ok", f"{matches} overrides match the bundled skills")]


def _skills_installed(ctx: Context) -> list[Result]:
    """Warn (never fail) when no interactive-agent skills folder holds the bundled skills."""
    cfg = _cfg(ctx)
    bases: list[Path] = []
    root = getattr(cfg, "root", None)
    if root is not None:
        bases.append(Path(root))
    for repo_cfg in getattr(cfg, "repos", {}).values():
        if root is not None and isinstance(repo_cfg.get("path"), str):
            bases.append(Path(root) / repo_cfg["path"])
    bases.append(Path.home())
    skills_dir = getattr(cfg, "skills_dir", None)
    bundled = skills.resolved(skills_dir)[0]
    differs = False
    for base in bases:
        for target in skills.TARGET_DIRS.values():
            found = 0
            same = 0
            for skill in bundled:
                data = _read_regular(base / target / "skills" / skill.name / "SKILL.md", 1 << 20)
                if data is None:
                    continue
                found += 1
                same += data == skill.text.encode("utf-8")
            if bundled and same == len(bundled):
                return [Result("ok", f"bundled skills installed in {base / target / 'skills'}")]
            differs = differs or found > 0
    fix = "orch skills install --target claude --dir ~ (or --dir <repo>)"
    if differs:
        message = f"installed orch skills differ from the bundled skills of orch {__version__}"
    else:
        message = "the bundled orch skills are not installed for interactive agents"
    return [Result("warn", message, f"run {fix}")]


def _prompts_dir(ctx: Context) -> list[Result]:
    prompts_dir = _cfg(ctx).prompts_dir
    if prompts_dir is None or not prompts_dir.is_dir():
        return [Result("ok", "no prompts_dir")]

    results: list[Result] = []
    matches = 0
    bundled = resources.files("beads_orch").joinpath("prompts")
    for path in sorted(prompts_dir.glob("*.md")):
        name = path.name
        bundled_path = bundled.joinpath(name)
        if not bundled_path.is_file():
            continue
        data = _read_regular(path, 1 << 20)
        if data is None or len(data) > 1 << 20:
            results.append(
                Result("warn", f"prompts_dir file {name} is not a readable regular file")
            )
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            results.append(
                Result("warn", f"prompts_dir file {name} is not a readable regular file")
            )
            continue
        bundled_text = bundled_path.read_text(encoding="utf-8")
        if text != bundled_text:
            results.append(
                Result(
                    "warn",
                    f"prompts_dir copy {name} differs from the bundled prompt of orch "
                    f"{__version__}; it gets no bundled changes",
                    f"compare it with {bundled_path}, take what applies, or delete the copy "
                    "to use the bundled prompt",
                )
            )
        else:
            matches += 1
    return results or [Result("ok", f"{matches} copies match the bundled prompts")]


_SEP = os.pathsep
_norm = os.path.normcase


def _bash_kind(dirpath: str) -> str:
    low = _norm(dirpath).rstrip("\\/") + "\\"
    if "\\git\\" in low:
        return "git"
    if any(m in low for m in ("\\msys64\\", "\\msys32\\", "\\msys2\\")):
        return "msys2"
    system32 = _norm(os.environ.get("SystemRoot", r"C:\Windows")).rstrip("\\/") + "\\system32\\"
    return "wsl" if low == system32 else "other"


def _windows_path(ctx: Context) -> list[Result]:
    if sys.platform != "win32":
        return []
    entries = [e.strip().strip('"') for e in os.environ.get("PATH", "").split(_SEP)]
    entries = [e for e in entries if e]
    out: list[Result] = []
    for e in entries:
        if os.path.isfile(ntpath.join(e, "bash.exe")):
            kind = _bash_kind(e)
            if kind != "git":
                out.append(
                    Result(
                        "warn",
                        f"first bash on PATH is {kind} ({e}), not Git Bash",
                        "put Git's bin directory before MSYS2 on PATH, "
                        "or set [general] gate_shell to Git's bash.exe",
                    )
                )
            break
    lows = [_norm(e).rstrip("\\/") for e in entries]
    git_usr = any("\\git\\" in low + "\\" and low.endswith("\\usr\\bin") for low in lows)
    git_bin = any(
        "\\git\\" in low + "\\" and low.endswith("\\bin") and not low.endswith("\\usr\\bin")
        for low in lows
    )
    if git_bin and not git_usr:
        out.append(Result("warn", "Git usr\\bin is not on PATH"))
    for e in os.environ.get("PYTHONPATH", "").split(_SEP):
        e = e.strip()
        if e and not ntpath.isabs(e):
            out.append(Result("warn", f"relative PYTHONPATH entry {e}"))
    return out or [Result("ok", "PATH order fine")]


def _version_part(prog: str, argv: tuple[str, ...], name: str) -> list[Result]:
    path = resolve_program(prog)
    if path is None:
        return [Result("fail", f"{name} not found on PATH", f"install {name} or add it to PATH")]
    try:
        code, out, err = _probe([path, *argv])
    except OSError:
        return [Result("fail", f"{name} not found on PATH", f"install {name} or add it to PATH")]
    v = version_of(out) or version_of(err) if code == 0 else None
    if v is None:
        return [Result("warn", f"{name} version not recognised")]
    return [Result("ok", f"{name} {v}")]


def _beads_db(ctx: Context) -> list[Result]:
    db = _item(ctx)
    path = repo_path(db)
    try:
        data = tracker(db).list_probe()
    except json.JSONDecodeError:
        return [Result("fail", "bd list returned no JSON")]
    except subprocess.TimeoutExpired:
        return [Result("fail", f"bd list timed out in {path}")]
    except OSError:
        return [Result("fail", "bd not found on PATH", "install a Dolt-based Beads release")]
    if data is None:
        return [
            Result(
                "fail",
                f"bd list failed in {path}",
                f"run bd init or bd bootstrap in {path}, or check its .beads directory",
            )
        ]
    if isinstance(data, list) or (isinstance(data, dict) and isinstance(data.get("issues"), list)):
        return [Result("ok", "readable")]
    return [Result("fail", "bd list returned no JSON")]


_HELP_WORD_RE = r"^[ \t]{{2,}}{}\b"
_RANK = {"ok": 0, "warn": 1, "fail": 2}


def _tool(ctx: Context) -> list[Result]:
    cmd = _cfg(ctx).tools[_item(ctx)].get("cmd") or [""]
    prog = str(cmd[0])
    path = resolve_program(prog)
    if path is None:
        return [
            Result(
                "fail",
                f"{prog} not found on PATH",
                f"install {prog} or add its directory to PATH",
            )
        ]
    s: Strategy = STRATEGIES[tool_strategy(_item(ctx), _cfg(ctx))]
    stem = re.split(r"[/\\]", prog)[-1].lower()
    for ext in (".exe", ".cmd", ".bat"):
        if stem.endswith(ext):
            stem = stem[: -len(ext)]
    if not s.probe_program or stem != s.probe_program:
        return [Result("ok", f"{path}; not probed")]
    env = s.env()
    parts: list[tuple[str, str]] = []
    hint = ""
    if s.version_argv is not None:
        v = None
        try:
            code, out, err = _probe([path, *s.version_argv], env)
            v = version_of(out) or version_of(err) if code == 0 else None
        except OSError:
            pass
        parts.append(("ok", f"{prog} {v}") if v else ("warn", "version not recognised"))
    if s.login_argv:
        status, text, hint = _login(path, prog, s, env)
        parts.append((status, text))
    worst = max((p[0] for p in parts), key=_RANK.__getitem__, default="ok")
    message = ", ".join(p[1] for p in parts) or f"{path}; not probed"
    return [Result(worst, message, hint if worst == "fail" else "")]


def _login(path: str, prog: str, s, env: dict[str, str]) -> tuple[str, str, str]:
    unknown = ("warn", "login status unknown", "")
    try:
        if s.login_help_word:
            code, out, err = _probe([path, "--help"], env)
            listed = re.search(
                _HELP_WORD_RE.format(re.escape(s.login_help_word)),
                (out + err)[:_PROBE_BYTES],
                re.MULTILINE,
            )
            if code is None or not listed:
                return unknown
        code, _out, _err = _probe([path, *s.login_argv], env)
    except OSError:
        return unknown
    if code is None:
        return ("warn", "login status unknown (timed out)", "")
    if code == 0:
        return ("ok", "logged in", "")
    return ("fail", "not logged in", s.login_hint or f"log in to {prog}")


def _config_layers(ctx: Context) -> list[Result]:
    """Report layer metadata without rereading sources or changing state."""
    try:
        if ctx.cfg is None:
            if ctx.config_error and "team" in ctx.config_error.lower():
                return [Result("fail", f"team: {ctx.config_error}", _CONFIG_HINT)]
            return []
        from ..platform.layers import user_path

        cfg = ctx.cfg
        loaded = cfg.layers
        if loaded is None:
            raise RuntimeError("configuration layer metadata is unavailable")
        sources = {
            "orch": "catalog",
            "team": "not configured",
            "user": str(user_path()),
            "machine": str(loaded.machine_path),
            "workspace": str(cfg.path),
        }
        for layer in loaded.layers:
            scope = f"repo.{layer.repo}" if layer.scope == "repo" else layer.scope
            sources[scope] = layer.source
        scopes = ["orch", "team", "user", "machine", "workspace"]
        for db, entry in cfg.repos.items():
            if "repo_config" in entry:
                scope = f"repo.{db}"
                scopes.append(scope)
                sources.setdefault(
                    scope, f"{db}@{entry.get('base_branch', 'main')}:{entry['repo_config']}"
                )
        out = []
        for scope in scopes:
            state = loaded.states[scope]
            out.append(
                Result(
                    "fail" if state.startswith("ignored:") else "ok",
                    f"{scope}: {sources[scope]}: {state}",
                )
            )
        for source, table in loaded.stray:
            if source == str(cfg.path):
                message = f"{source}: [{table}] belongs in machine.toml"
                hint = f"move [{table}] to machine.toml"
            else:
                message = f"{source}: [{table}]: unknown table, ignored"
                hint = "remove the unknown table from machine.toml"
            out.append(Result("warn", message, hint))
        return out
    except Exception as exc:  # noqa: BLE001 - doctor checks must never raise
        return [Result("fail", f"check raised {type(exc).__name__}: {exc}")]


def _config(ctx: Context) -> list[Result]:
    if ctx.cfg is None or ctx.config_error:
        return [Result("fail", ctx.config_error or "configuration did not load", _CONFIG_HINT)]
    results = [Result("ok", str(ctx.cfg.path))]
    for repo, table in getattr(ctx.cfg, "pipelines", {}).items():
        for step in table["steps"]:
            if step in BUILTIN_STEP_KINDS or (
                ":" in step and step.split(":", 1)[0] + ":" in BUILTIN_STEP_KINDS
            ):
                continue
            results.append(
                Result(
                    "warn",
                    f"pipeline step {step!r} in {repo!r} is not a built-in step kind "
                    "(plugin step kinds are not checked by the config check)",
                    "check the step name or its plugin's step-kind registration",
                )
            )
    return results


def _git(ctx: Context) -> list[Result]:
    try:
        code, out, err = _probe(["git", "--version"])
    except OSError:
        return [Result("fail", "git not found on PATH", "install git or add it to PATH")]
    if code is None:
        return [Result("warn", "git --version timed out")]
    if code != 0:
        return [Result("fail", f"git --version exited with {code}", "check the git installation")]
    v = version_of(out) or version_of(err)
    if v is None:
        return [Result("warn", "git version not recognised")]
    return [Result("ok", f"git {v}")]


def _writable(path: Path) -> bool:
    """True when the nearest existing ancestor of `path` is a directory we can write to."""
    p = path
    while not p.exists():
        if p.parent == p:
            return False
        p = p.parent
    return p.is_dir() and os.access(p, os.W_OK | os.X_OK)


def _roots(ctx: Context) -> list[Result]:
    results = []
    for label, path, key in (
        ("worktree", _cfg(ctx).wt_root, "worktree_root"),
        ("snapshot", _cfg(ctx).snap, "snapshot_root"),
    ):
        if _writable(path):
            results.append(Result("ok", f"{label} root {path}"))
        else:
            results.append(
                Result(
                    "fail",
                    f"{label} root {path} is not writable",
                    f"fix the permissions or set [workspace] {key}",
                )
            )
    return results


def _temp(ctx: Context) -> list[Result]:
    """Writability of `[workspace] temp_root` and what it holds; read-only (ADR-0042)."""
    root = getattr(_cfg(ctx), "tmp_root", None)
    if not isinstance(root, Path):
        return []
    if not _writable(root):
        return [
            Result(
                "fail",
                f"temp root {root} is not writable",
                "fix the permissions or set [workspace] temp_root",
            )
        ]
    entries, size, complete = temp_usage(root)
    more = "" if complete else " or more"
    mib = size / (1024 * 1024)
    text = f"temp root {root}: {entries} entries, {mib:.1f} MiB{more}"
    if entries:
        text += " (in use by a running orch, else removed at the next `orch run` start)"
    return [Result("ok", text)]


def _machine_settings(ctx: Context) -> list[Result]:
    """The machine-local schedule file, loaded read-only (ADR-0045, ADR-0030)."""
    from ..platform import schedule  # lazy: agentcli imports doctor via cli (REQ-255)

    path = schedule.settings_path()
    try:
        st = schedule.load(path)
    except schedule.ScheduleError as e:
        host = schedule.describe(None, schedule.Active(), path=path)[-1]
        return [Result("fail", f"{e}; {host}", "fix or remove the file")]
    if st is None:
        host = schedule.describe(None, schedule.Active(), path=path)[-1]
        return [Result("ok", f"no settings file ({path}); {host}")]
    lines = schedule.describe(st, schedule.active(st, schedule.now()), path=path)
    results = [Result("ok", "; ".join(line.strip() for line in lines[1:]))]
    from . import pool  # lazy, like schedule

    readings = pool.read_readings()
    for key, missing, source in (
        ("memory_reserve_mb", readings.mem_available_mb is None, "/proc/meminfo"),
        ("cpu_target", readings.load1 is None, "os.getloadavg"),
        ("gate_cpu_target", readings.load1 is None, "os.getloadavg"),
    ):
        names = sorted(p.name for p in st.profiles.values() if getattr(p, key) is not None)
        if names and missing:
            results.append(
                Result(
                    "warn",
                    f"{key} is set but {source} is not available: profiles " + ", ".join(names),
                    f"remove {key} or ignore; the limit is not applied without the reading",
                )
            )
    if sys.platform == "win32":
        names = sorted(p.name for p in st.profiles.values() if p.nice is not None)
        if names:
            results.append(
                Result(
                    "warn",
                    "nice has no effect on Windows: profiles " + ", ".join(names),
                    "remove nice or ignore",
                )
            )
    return results


def _decisions_file(ctx: Context) -> list[Result]:
    db = _item(ctx)
    dfile = _cfg(ctx).repos.get(db, {}).get("decisions_file")
    if not dfile:
        return []
    return [
        Result(
            "warn",
            f"decisions_file removed (ADR-0074): import it with "
            f"orch decisions import --repo {db} {_clean(str(dfile), 120)} and delete the key",
            f"run orch decisions import, then remove decisions_file from repo {db}",
        )
    ]


def _spec_context(ctx: Context) -> list[Result]:
    db = _item(ctx)
    path = repo_path(db)
    base = base_of(db)
    hint = f"orch spec-context --repo {db} --format openspec --write"
    if not base or base.startswith("-"):
        return []
    try:
        found = git("cat-file", "-e", f"{base}:openspec", cwd=path, check=False, timeout=10)
        if found.returncode != 0:
            return []
        shown = git(
            "show",
            f"{base}:openspec/config.yaml",
            cwd=path,
            check=False,
            timeout=10,
            binary=True,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return [
            Result("warn", f"cannot read openspec/config.yaml of {base}: {_clean(str(exc), 200)}")
        ]
    text = ""
    if shown.returncode == 0:
        raw = shown.stdout if isinstance(shown.stdout, bytes) else str(shown.stdout).encode()
        text = raw[:51200].decode("utf-8", "replace")
    if shown.returncode != 0 or not openspec.has_context(text):
        return [
            Result(
                "warn",
                f"openspec/config.yaml on {base} is missing or has no context",
                hint,
            )
        ]
    return [Result("ok", f"openspec/config.yaml on {base} has a context")]


BD_STORE_WARN_BYTES = 1 << 30


def _human_bytes(size: int) -> str:
    """Bytes as GiB, MiB or KiB with one decimal (1.5 GiB, 20.0 MiB), else plain bytes."""
    for unit, name in ((1 << 30, "GiB"), (1 << 20, "MiB"), (1 << 10, "KiB")):
        if size >= unit:
            return f"{size / unit:.1f} {name}"
    return f"{size} B"


def _bd_store(ctx: Context) -> list[Result]:
    """Size of each repo's Beads store and backup; warns over 1 GiB without bd_gc (REQ-570)."""
    db = _item(ctx)
    if not (repo_path(db) / ".beads").is_dir():
        return []
    store = beads.store_bytes(db)
    backup = beads.backup_bytes(db)
    text = f"store {_human_bytes(store)}, backup {_human_bytes(backup)}"
    if store > BD_STORE_WARN_BYTES and "bd_gc" not in _cfg(ctx).repos[db]:
        return [
            Result(
                "warn",
                text,
                f"set repos.{db}.bd_gc.every_h (see docs/guide/how/bd-maintenance.md)",
            )
        ]
    return [Result("ok", text)]


def _repo(ctx: Context) -> list[Result]:
    db = _item(ctx)
    path = repo_path(db)
    base = base_of(db)
    if not path.exists():
        return [Result("fail", f"{path} does not exist", f"check path for repo {db}")]
    try:
        inside = git("rev-parse", "--is-inside-work-tree", cwd=path, check=False, timeout=10)
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return [Result("fail", f"{path} is not a git work tree", f"check path for repo {db}")]
        found = git(
            "rev-parse",
            "--verify",
            "--quiet",
            f"refs/heads/{base}^{{commit}}",
            cwd=path,
            check=False,
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        return [Result("fail", f"git rev-parse timed out in {path}", "check the repository")]
    if found.returncode != 0:
        return [
            Result(
                "fail",
                f"base branch '{base}' not found in {path}",
                f"create the branch or set base_branch for repo {db}",
            )
        ]
    return [Result("ok", f"{path} on {base}")]


def _first_program(command: str) -> str | None:
    """The first program of a gate command, or None when it cannot be told safely."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return None
    while tokens and _ENV_ASSIGN_RE.match(tokens[0]):
        tokens.pop(0)
    if not tokens or not _PROGRAM_RE.match(tokens[0]):
        return None
    return tokens[0]


def _probe_programs(
    db: str,
    cwd: str,
    progs: list[str],
    rule_labels: dict[str, list[str]],
    timeout: int,
    parts: list[tuple[str, str, str]],
    found: list[str],
) -> None:
    """Probe each program in `cwd`, a detached checkout of the base branch (beads-orch-5i2t6)."""
    for prog in progs:
        out: list[str] = []
        rc, setup_failed = gate_adapter.probe_gate(
            db, cwd, f"command -v {shlex.quote(prog)} >/dev/null", timeout, out
        )
        if setup_failed:
            tail = " | ".join([ln.strip() for ln in "".join(out).splitlines() if ln.strip()][-5:])
            message = f"gate_setup failed (exit {rc})"
            if tail:
                shown = tail if len(tail) <= 200 else "..." + tail[-197:]
                message += f": {one_line(shown, 200)}"
            parts.append(("fail", message, f"gate_setup ran in {cwd}"))
            return
        if rc is None:
            parts.append(("fail", "gate probe timed out", ""))
            return
        if rc != 0:
            hint = f"install {prog} into the environment that gate_setup activates"
            message = f"{prog} not found after gate_setup"
            if rule_labels.get(prog):
                message += f" ({', '.join(rule_labels[prog])})"
            parts.append(("fail", message, hint))
        else:
            found.append(prog)


def _gate(ctx: Context) -> list[Result]:
    db = _item(ctx)
    repo = _cfg(ctx).repos[db]
    parts: list[tuple[str, str, str]] = []
    progs: list[str] = []
    seen: set[str] = set()
    key_labels: dict[str, list[str]] = {}
    for field in _GATE_FIELDS:
        command = repo.get(field)
        if not isinstance(command, str) or not command:
            continue
        if field == "standalone_test_command":
            labeled = _first_program(command)
            if labeled is not None:
                key_labels.setdefault(labeled, []).append(field)
        if command in seen:
            continue
        seen.add(command)
        prog = _first_program(command)
        if prog is None:
            parts.append(("warn", f"cannot take the first program of {field}", ""))
        elif prog not in progs:
            progs.append(prog)
    rule_labels: dict[str, list[str]] = {}
    for rule in repo.get("gate_rules") or []:
        if not isinstance(rule, dict):
            continue
        command = rule.get("command")
        if not isinstance(command, str) or not command:
            continue
        label = f"gate_rules[{rule.get('name')}]"
        prog = _first_program(command)
        if prog is not None:
            labels = rule_labels.setdefault(prog, [])
            if label not in labels:
                labels.append(label)
        if command in seen:
            continue
        seen.add(command)
        if prog is None:
            parts.append(("warn", f"cannot take the first program of {label}", ""))
        elif prog not in progs:
            progs.append(prog)
    if not seen:
        return [Result("ok", "no gate command configured")]
    timeout = min(
        _cfg(ctx).general.get("timeout_s", confkeys.default("general.timeout_s")), GATE_TIMEOUT_MAX
    )
    found: list[str] = []
    labels_of = {p: key_labels.get(p, []) + rule_labels.get(p, []) for p in progs}
    base = base_of(db)
    try:
        with vcs(db).detached(base, unique=True) as tmp:
            _probe_programs(db, str(tmp), progs, labels_of, timeout, parts, found)
    except (OSError, subprocess.SubprocessError) as e:
        parts.append(
            ("fail", f"cannot check out {base} for the gate probe: {one_line(str(e), 200)}", "")
        )
    if found:
        parts.append(("ok", f"{', '.join(found)} found", ""))
    worst = max((p[0] for p in parts), key=_RANK.__getitem__)
    shown = [p for p in parts if p[0] != "ok"] or parts
    message = ", ".join(p[1] for p in shown)
    hint = next((p[2] for p in parts if p[2]), "")
    return [Result(worst, message, hint if worst != "ok" else "")]


def _gate_target(ctx: Context) -> list[Result]:
    repo = _cfg(ctx).repos[_item(ctx)]
    target = repo.get("gate_target_s")
    if target is None:
        if "gate_trend_pct" in repo:
            return [
                Result(
                    "warn",
                    "gate_trend_pct has no effect without gate_target_s",
                    f"set gate_target_s or remove gate_trend_pct from [repos.{ctx.item}]",
                )
            ]
        return [Result("ok", "no gate target")]
    warns: list[Result] = []
    if not _cfg(ctx).general.get("journal", True):
        warns.append(
            Result(
                "warn",
                "gate_target_s is set but [general] journal = false; the gate target has no data",
                f"set [general] journal = true or remove gate_target_s from [repos.{ctx.item}]",
            )
        )
    if "gate_debt_role" in repo:
        warns.append(
            Result(
                "warn",
                "gate_debt_role is ignored since the debt framework",
                f"remove gate_debt_role from [repos.{ctx.item}]; gate debt is filed as an "
                "openspec candidate without a role",
            )
        )
    if warns:
        return warns
    window = repo.get("gate_target_window") or 10
    return [Result("ok", f"gate target {target} s over {window} gates")]


def _flaky_debt(ctx: Context) -> list[Result]:
    repo = _cfg(ctx).repos[_item(ctx)]
    threshold = repo.get("flaky_debt_threshold")
    if threshold is None:
        return [Result("ok", "no flaky-debt threshold")]
    if not _cfg(ctx).general.get("journal", True):
        reason = "[general] journal = false"
        fix = "set [general] journal = true"
    elif not repo.get("gate_rerun"):
        reason = f"gate_rerun is empty in [repos.{ctx.item}]"
        fix = f"set gate_rerun in [repos.{ctx.item}]"
    else:
        window = repo.get("flaky_debt_window_days") or 7
        return [Result("ok", f"flaky-debt threshold {threshold} over {window} days")]
    return [
        Result(
            "warn",
            f"flaky_debt_threshold is set but {reason}; the flaky-debt check has no data",
            f"{fix} or remove flaky_debt_threshold from [repos.{ctx.item}]",
        )
    ]


def _path_debt(ctx: Context) -> list[Result]:
    """A repo's path-debt check can run: the journal is on and the registry parses at the base tip.

    REQ-742, ADR-0173. The registry is agent-written repo content: it is read as one regular blob
    at the base branch tip (ADR-0150) and parsed by the singlepaths service, never trusted further.
    """
    db = _item(ctx)
    rel = _cfg(ctx).repos[db].get("path_registry")
    if rel is None:
        return [Result("ok", "no path registry")]
    base = base_of(db)
    warns: list[Result] = []
    if not _cfg(ctx).general.get("journal", True):
        warns.append(
            Result(
                "warn",
                "path_registry is set but [general] journal = false; the path-debt check does "
                "not run",
                "set [general] journal = true",
            )
        )
    kind, text = tree_file(repo_path(db), f"refs/heads/{base}", rel)
    if kind != "text":
        why = "absent" if kind == "absent" else "not a regular file"
        warns.append(
            Result(
                "warn",
                f"path_registry file {rel} is {why} at the tip of {base} in repo {db}",
                f"commit {rel} to {base} or remove path_registry from [repos.{db}]",
            )
        )
    else:
        try:
            singlepaths.parse(text or "")
        except ValueError as exc:
            warns.append(
                Result(
                    "warn",
                    f"path_registry file {rel} at the tip of {base} in repo {db} does not parse: "
                    f"{_clean(str(exc), 200)}",
                    f"fix {rel} on {base} or remove path_registry from [repos.{db}]",
                )
            )
    if warns:
        return warns
    return [Result("ok", f"path registry {rel} parses at the tip of {base}")]


def _size_budget(ctx: Context) -> list[Result]:
    """A repo's size budget can run: the journal is on and the file parses at the base tip.

    The budget file is agent-written repo content: it is read as one regular blob at the base
    branch tip (ADR-0150) and parsed by the size-budget service, never trusted further (ADR-0169).
    """
    db = _item(ctx)
    rel = _cfg(ctx).repos[db].get("size_budget")
    if rel is None:
        return [Result("ok", "no size budget")]
    base = base_of(db)
    warns: list[Result] = []
    if not _cfg(ctx).general.get("journal", True):
        warns.append(
            Result(
                "warn",
                "size_budget is set but the journal is off; the size-debt check has no data",
                f"set [general] journal = true or remove size_budget from [repos.{db}]",
            )
        )
    kind, text = _tree_file(repo_path(db), f"refs/heads/{base}", rel)
    if kind != "text":
        why = "absent" if kind == "absent" else "not a regular file"
        warns.append(
            Result(
                "warn",
                f"size_budget file {rel} is {why} at the tip of {base} in repo {db}",
                f"commit {rel} to {base} or remove size_budget from [repos.{db}]",
            )
        )
    else:
        try:
            sizebudget.parse(text or "")
        except ValueError as exc:
            warns.append(
                Result(
                    "warn",
                    f"size_budget file {rel} at the tip of {base} in repo {db} does not parse: "
                    f"{_clean(str(exc), 200)}",
                    f"fix {rel} on {base} or remove size_budget from [repos.{db}]",
                )
            )
    if warns:
        return warns
    return [Result("ok", f"size budget {rel} parses at the tip of {base}")]


def _boundary_budget(ctx: Context) -> list[Result]:
    """A repo's boundary budget can run: the journal is on and the file parses at the base tip.

    REQ-736, ADR-0170. The budget file is agent-written repo content: it is read as one regular
    blob at the base branch tip (ADR-0150) and parsed by the boundaries service, never trusted
    further.
    """
    db = _item(ctx)
    rel = _cfg(ctx).repos[db].get("boundary_budget")
    if rel is None:
        return [Result("ok", "no boundary budget")]
    base = base_of(db)
    warns: list[Result] = []
    if not _cfg(ctx).general.get("journal", True):
        warns.append(
            Result(
                "warn",
                "boundary_budget is set but the journal is off; "
                "the boundary-debt check has no data",
                f"set [general] journal = true or remove boundary_budget from [repos.{db}]",
            )
        )
    kind, text = tree_file(repo_path(db), f"refs/heads/{base}", rel)
    if kind != "text":
        why = "absent" if kind == "absent" else "not a regular file"
        warns.append(
            Result(
                "warn",
                f"boundary_budget file {rel} is {why} at the tip of {base} in repo {db}",
                f"commit {rel} to {base} or remove boundary_budget from [repos.{db}]",
            )
        )
    else:
        try:
            boundaries.parse(text or "")
        except ValueError as exc:
            warns.append(
                Result(
                    "warn",
                    f"boundary_budget file {rel} at the tip of {base} in repo {db} does not parse: "
                    f"{_clean(str(exc), 200)}",
                    f"fix {rel} on {base} or remove boundary_budget from [repos.{db}]",
                )
            )
    if warns:
        return warns
    return [Result("ok", f"boundary budget {rel} parses at the tip of {base}")]


def _review_requests(ctx: Context) -> list[Result]:
    """Local setup of `[repos.<db>.review_requests]`; with --live also the remote and access.

    Nothing here pushes or opens a request (ADR-0090, REQ-468).
    """
    from ..adapters import reviewreq as adapters_reviewreq

    cfg, db = _cfg(ctx), _item(ctx)
    table = adapters_reviewreq.settings(db, cfg)
    if table is None:
        return [Result("ok", "skipped: no review_requests table")]
    results: list[Result] = []
    where = f"[repos.{db}.review_requests]"
    name = table.get("provider")
    cls = REVIEW_PROVIDERS.get(name) if isinstance(name, str) else None
    if cls is None:
        results.append(
            Result(
                "fail",
                f"provider {_clean(str(name), 40)!r} is not registered",
                f"registered: {', '.join(sorted(REVIEW_PROVIDERS))}",
            )
        )
    remote = table["remote"]
    remote_ok = False
    if not isinstance(remote, str) or not remote or remote.startswith("-"):
        results.append(Result("fail", f"{where} remote is not a remote name", "set remote"))
    else:
        try:
            got = git(
                "remote", "get-url", remote, cwd=repo_path(db), check=False, timeout=PROBE_TIMEOUT
            )
            remote_ok = got.returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            remote_ok = False
        if not remote_ok:
            results.append(
                Result(
                    "fail",
                    f"remote '{_clean(remote, 60)}' does not exist in {repo_path(db)}",
                    f"git remote add {_clean(remote, 60)} <url>",
                )
            )
    key = (f"repos.{db}.review_requests", "token")
    token_ok = False
    try:
        token_ok = bool(secrets.resolve(table.get("token"), key, cfg.keyring_service))
        if not token_ok:
            results.append(
                Result("fail", f"{secrets.key_text(key)}: not set", 'set token = { secret = "…" }')
            )
    except secrets.SecretError as e:
        ref = secrets.parse_ref(table.get("token"), key)
        hint = f"orch secret set {ref.name}" if ref is not None else ""
        results.append(Result("fail", str(e), hint))
    approvers = table["approvers"]
    if not approvers:
        results.append(
            Result(
                "warn",
                f"{where} approvers is empty: no review approves a unit",
                "set approvers; until then only `orch approve` approves",
            )
        )
    if ctx.live and remote_ok and isinstance(remote, str):
        try:
            r = sh(
                ["git", "ls-remote", "--heads", remote],
                cwd=repo_path(db),
                check=False,
                timeout=REVIEW_LS_TIMEOUT,
                extra_env={"GIT_TERMINAL_PROMPT": "0"},
            )
            if r.returncode == 0:
                results.append(Result("ok", f"git ls-remote reaches '{_clean(remote, 60)}'"))
            else:
                results.append(
                    Result("fail", f"git ls-remote failed for '{_clean(remote, 60)}'", "")
                )
        except subprocess.TimeoutExpired:
            results.append(Result("fail", f"git ls-remote timed out after {REVIEW_LS_TIMEOUT} s"))
        except OSError:
            results.append(Result("fail", "git ls-remote could not start"))
    if ctx.live and cls is not None and token_ok:
        project = str(table.get("project", ""))
        reason = cls().access(adapters_reviewreq.make_ctx(db, project, table["api_url"]))
        if reason is None:
            results.append(Result("ok", f"token has push access to {_clean(project, 100)}"))
        else:
            results.append(
                Result(
                    "fail",
                    f"no push access to {_clean(project, 100)}: {_clean(str(reason), 80)}",
                    "grant the token push access to the project",
                )
            )
    return results or [Result("ok", "review requests set up")]


def _test_budget(ctx: Context) -> list[Result]:
    repo = _cfg(ctx).repos[_item(ctx)]
    seconds = repo.get("test_budget_s")
    e2e = repo.get("test_budget_e2e")
    if seconds is None and e2e is None:
        return [Result("ok", "no test budget")]

    problems = []
    hints = []
    if not _cfg(ctx).general.get("journal", True):
        problems.append(
            "a test budget is set but [general] journal = false; the budget has no data"
        )
        hints.append(
            f"set [general] journal = true or remove test_budget_s and test_budget_e2e "
            f"from [repos.{ctx.item}]"
        )
    if repo.get("integration_branches", False) is not True:
        problems.append(
            "a test budget is set but integration_branches is not true; "
            "orch measures the budget only at a change merge"
        )
        hints.append(
            f"set integration_branches = true or remove test_budget_s and "
            f"test_budget_e2e from [repos.{ctx.item}]"
        )
    if problems:
        return [Result("warn", "; ".join(problems), "; ".join(hints))]
    hint = (
        "write JUnit XML into $ORCH_GATE_REPORT in the merge gate, see docs/extending.md "
        '"Gates in other languages"; a gate script that writes it clears this warning after '
        "its first full merge gate"
    )
    gates = [
        line
        for line in journal.read()
        if isinstance(line, dict)
        and line.get("type") == "gate"
        and line.get("repo") == ctx.item
        and line.get("stage") == "merge"
        and journal.gate_scope(line) == "full"
        and line.get("outcome") == "passed"
        and not journal._rule_gate(line)
    ]
    if gates and "tests" not in gates[-1]:
        return [
            Result(
                "warn",
                "the newest full merge gate wrote no JUnit report; "
                "the test budget has no test data",
                hint,
            )
        ]
    if not gates and not _has_gate_report_command(repo):
        return [
            Result(
                "warn",
                "no merge gate command names ORCH_GATE_REPORT; the test budget has no test data",
                hint,
            )
        ]
    group = repo.get("test_budget_e2e_group", "tests/e2e")
    seconds_text = "-" if seconds is None else seconds
    e2e_text = "-" if e2e is None else e2e
    return [Result("ok", f"test budget {seconds_text} s, {e2e_text} e2e tests in {group}")]


def _has_gate_report_command(repo: object) -> bool:
    """Whether a configured merge-gate command names the JUnit report variable."""
    if not isinstance(repo, dict):
        return False
    commands: list[str] = []
    for key in ("test_command", "integration_test_command"):
        value = repo.get(key)
        if isinstance(value, str):
            commands.append(value)
    rules = repo.get("gate_rules")
    if isinstance(rules, list):
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            stages = rule.get("stages", ("attempt", "integration", "base"))
            if isinstance(stages, (list, tuple)) and any(
                stage in ("integration", "base") for stage in stages
            ):
                command = rule.get("command")
                if isinstance(command, str):
                    commands.append(command)
    return any("ORCH_GATE_REPORT" in command for command in commands)


def _live_word(s, stdout: str, stderr: str) -> str:
    """`quota` or `network` when the strategy classifies the output so; never anything else."""
    try:
        failure = s.classify(stdout, stderr)
    except Exception:  # noqa: BLE001 - a plugin strategy must not stop the check
        return ""
    cls = getattr(failure, "cls", None)
    return cls if cls in ("quota", "network") else ""


def _live(ctx: Context) -> list[Result]:
    tool = _item(ctx)
    s: Strategy = STRATEGIES[tool_strategy(tool, ctx.cfg)]
    cmd = list(_cfg(ctx).tools[tool].get("cmd") or [])
    argv = s.command(cmd, LIVE_PROMPT, session=str(uuid.uuid4()), resume=False)
    with tempfile.TemporaryDirectory(prefix="orch-doctor-live-", ignore_cleanup_errors=True) as tmp:
        try:
            r = sh(
                argv,
                cwd=tmp,
                check=False,
                timeout=LIVE_TIMEOUT,
                extra_env=s.env(),
                group=True,
                **agent_env.agent_env(_cfg(ctx).data),
            )
        except subprocess.TimeoutExpired:
            return [Result("fail", f"no answer in {LIVE_TIMEOUT} s")]
        except OSError:
            return [Result("fail", "no answer (could not start)")]
    stdout, stderr = r.stdout or "", r.stderr or ""
    word = _live_word(s, stdout, stderr)
    extra = f", {word}" if word else ""
    if r.returncode != 0:
        return [Result("fail", f"no answer (exit {r.returncode}{extra})")]
    if re.search(r"\bOK\b", stdout[:65536]):
        return [Result("ok", "answered")]
    return [Result("warn", f"ran but did not answer OK{f' ({word})' if word else ''}")]


def _check_secrets(ctx: Context) -> list[Result]:
    cfg = _cfg(ctx)
    if own_agent_workspace(cfg.path):
        return [Result("ok", "skipped in an agent run", "")]

    results: list[Result] = []
    for key in secrets.SECRET_KEYS:
        value = cfg.raw.get(key[0], {}).get(key[1])
        try:
            ref = secrets.parse_ref(value, key)
        except secrets.SecretError as e:
            results.append(Result("fail", str(e), ""))
            continue
        if ref is not None:
            try:
                source = secrets.source(value, key, cfg.keyring_service)
            except secrets.SecretError as e:
                variable = ref.env or secrets.env_name(ref.name)
                results.append(
                    Result(
                        "fail",
                        str(e),
                        f"orch secret set {ref.name} or export {variable}=…",
                    )
                )
            else:
                results.append(
                    Result("ok", f"{secrets.key_text(key)}: secret '{ref.name}' from {source}", "")
                )
        elif isinstance(value, str) and value:
            suggested = key[1].replace("_", "-")
            text = secrets.key_text(key)
            results.append(
                Result(
                    "warn",
                    f'{text} holds a literal value; use {{ secret = "{suggested}" }}',
                    f"orch secret set {suggested}",
                )
            )
    return results or [Result("ok", "no secret references", "")]


def _containers(ctx: Context) -> list[Result]:
    cfg = _cfg(ctx)
    if not has_key(cfg.raw, "containers"):
        return [Result("ok", "skipped: no [containers] table", "")]
    try:
        st = containers.settings(cfg)
        if st is None:
            return [Result("ok", "skipped: no [containers] table", "")]
        if shutil.which(st.engine) is None:
            return [Result("fail", f"{st.engine} not found on PATH", f"install {st.engine}")]
        kind = containers.variant(cfg)
        containers.compose_call(cfg, ["version"], timeout=containers.ENGINE_TIMEOUT)
    except containers.EngineError as e:
        return [Result("fail", str(e), "see [containers] in docs/extending.md")]
    if kind == "rootful-local":
        return [
            Result(
                "warn",
                "agents with the operator's uid can reach a rootful engine (R-181)",
                "unset containers.allow_rootful or use a rootless or remote engine",
            )
        ]
    return [Result("ok", f"{st.engine} engine, variant {kind}", "")]


def _gate_backends(ctx: Context) -> list[Result]:
    from ..platform.config import GATE_STAGES
    from ..platform.hooks import GATE_BACKENDS
    from . import approval

    cfg, db = _cfg(ctx), _item(ctx)
    repo = cfg.repos[db]
    out: list[Result] = []
    if repo.get("gate_backends"):
        for stage in (*GATE_STAGES, "release"):
            if stage not in repo["gate_backends"]:
                continue
            for name in cfg.stage_backends(db, stage):
                label = f"{stage}: {name}"
                cls = GATE_BACKENDS.get(name)
                if cls is None:
                    out.append(
                        Result(
                            "fail",
                            f"{label} is not registered",
                            f"load the plugin that registers gate backend {name}",
                        )
                    )
                    continue
                try:
                    problem = cls(cfg.backend_options(db, name)).available()
                except Exception as e:  # noqa: BLE001 - a plugin backend must not stop the check
                    out.append(
                        Result(
                            "fail",
                            f"{label} available() raised {type(e).__name__}",
                            f"fix the plugin or tool behind gate backend {name}",
                        )
                    )
                    continue
                if problem is None:
                    out.append(Result("ok", f"{label} is available"))
                else:
                    out.append(
                        Result(
                            "fail",
                            f"{label} is not available: {_clean(str(problem), 120)}",
                            f"install the tool or plugin behind gate backend {name}",
                        )
                    )
    else:
        out.append(Result("ok", "shell (no gate_backends table)"))
    globs = approval.unguarded_definitions(cfg, db)
    if globs:
        shown = ", ".join(_clean(g, 60) for g in globs)
        out.append(
            Result(
                "warn",
                f"repo {db} has require_approval = false but gate definitions ({shown}) "
                "can change without approval",
                'set require_approval = "policy" or true',
            )
        )
    return out


_BUILTINS: tuple[Check, ...] = (
    Check("python", "host", _python, needs_config=False, doc="Python is 3.11 or newer."),
    Check(
        "install",
        "host",
        _install,
        needs_config=False,
        doc="The orch on PATH runs and is not a stale or editable install.",
    ),
    Check("config", "host", _config, needs_config=False, doc="The configuration loads."),
    Check(
        "config-layers",
        "host",
        _config_layers,
        needs_config=False,
        doc="Configuration scopes, sources, states and stray tables (ADR-0086).",
    ),
    Check("git", "host", _git, needs_config=False, doc="git runs and reports a version."),
    Check(
        "bd",
        "host",
        _bd,
        needs_config=False,
        doc="bd runs and is a Dolt-based release.",
    ),
    Check("programs", "host", _programs, doc="Programs the roles and repos need are on PATH."),
    Check(
        "role-escalation",
        "host",
        _role_escalation,
        doc="No escalate_to only retries the same tools, prompt and notes.",
    ),
    Check(
        "role-catalog",
        "host",
        _role_catalog,
        doc="Plannable roles have a description; cross_family review roles span families.",
    ),
    Check(
        "config-coverage",
        "host",
        _config_coverage,
        doc="Opt-in features of this orch are set up in orch.toml.",
    ),
    Check(
        "containers",
        "host",
        _containers,
        doc="The container engine resolves, its variant is accepted and compose answers.",
    ),
    Check("gate-shell", "host", _gate_shell, doc="The gate shell exists and keeps its cwd."),
    Check("roots", "host", _roots, doc="The worktree and snapshot roots are writable."),
    Check(
        "temp",
        "host",
        _temp,
        doc="The per-run temp root is writable; its entries and size (ADR-0042).",
    ),
    Check(
        "machine-settings",
        "host",
        _machine_settings,
        needs_config=False,
        doc="machine-local schedule and profiles",
    ),
    Check(
        "secrets",
        "host",
        _check_secrets,
        doc="secret references in orch.toml resolve; secret keys hold no literal value",
    ),
    Check(
        "prompts-dir",
        "host",
        _prompts_dir,
        doc="prompts_dir copies match the bundled prompts.",
    ),
    Check(
        "skills-dir",
        "host",
        _skills_dir,
        doc="skills_dir copies match the bundled skills.",
    ),
    Check(
        "skills-installed",
        "host",
        _skills_installed,
        doc="The bundled skills are installed for interactive agents.",
    ),
    Check("openspec", "host", _openspec, doc="openspec runs when a repo uses it."),
    Check(
        "windows-path",
        "host",
        _windows_path,
        needs_config=False,
        doc="On Windows, the bash order on PATH and PYTHONPATH are sane.",
    ),
    Check("repo", "repo", _repo, doc="Each repo path is a git work tree with its base branch."),
    Check(
        "decisions-file",
        "repo",
        _decisions_file,
        doc="A repo does not still set the removed decisions_file.",
    ),
    Check(
        "spec-context",
        "repo",
        _spec_context,
        doc="An OpenSpec repo's config.yaml on the base branch has a context.",
    ),
    Check("beads-db", "repo", _beads_db, doc="Each repo's Beads database lists issues."),
    Check(
        "bd-store",
        "repo",
        _bd_store,
        doc="Each repo's Beads store size; warns above 1 GiB without bd_gc.",
    ),
    Check(
        "gate",
        "repo",
        _gate,
        flag="gate",
        doc="Each repo's gate_setup runs and its gate programs are found (--gate).",
    ),
    Check("gate-target", "repo", _gate_target, doc="A repo's gate target has journal data."),
    Check(
        "gate-backends",
        "repo",
        _gate_backends,
        doc="Each configured gate backend is registered and available.",
    ),
    Check("test-budget", "repo", _test_budget, doc="A repo's test budget can be measured."),
    Check(
        "flaky-debt",
        "repo",
        _flaky_debt,
        doc="A repo's flaky-debt check has journal and rerun data.",
    ),
    Check(
        "path-debt",
        "repo",
        _path_debt,
        doc="A repo's path-debt check has journal data and a registry that parses at its base tip.",
    ),
    Check(
        "size-budget",
        "repo",
        _size_budget,
        doc="A repo's size budget has journal data and parses at its base branch tip.",
    ),
    Check(
        "boundary-budget",
        "repo",
        _boundary_budget,
        doc="A repo's boundary budget has journal data and parses at its base branch tip.",
    ),
    Check(
        "review-requests",
        "repo",
        _review_requests,
        doc="Review requests: provider, remote, token, approvers; --live reaches both.",
    ),
    Check("tool", "tool", _tool, doc="Each tool is on PATH, with its version and login."),
    Check(
        "live",
        "tool",
        _live,
        flag="live",
        doc="Each tool answers one constant prompt (--live).",
    ),
)

for _c in _BUILTINS:
    register(_c)


register_feature(
    Feature(
        "doctor",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/doctor.md, docs/reference/cli.md",
        summary="orch doctor checks this host, the configuration and the tools",
        default_on=True,
        commands=("doctor",),
    ),
    module=__name__,
)
