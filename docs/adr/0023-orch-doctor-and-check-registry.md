# ADR-0023: `orch doctor`, the check registry, help texts and bash completion

Status: Accepted · Date: 2026-10-17 · Builds on ADR-0004 (stdlib-only runtime package), ADR-0007 (agent-facing command, refusals in an agent run), ADR-0011 (gate setup, gate shell, preflight), ADR-0015 (strategies), ADR-0016 (tool lists, Codex) · Amended by ADR-0065 (check `config-coverage`, feature registry), ADR-0068 (a static completion loader in the wheel), ADR-0077 (Decisions 6 and 10: completion through argcomplete, no `orch __complete`, a cache file per kind)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0027](0027-role-catalog-and-cross-family-review.md) (D1): built-in checks role-catalog, role-escalation; resolve_program body moves to util; [ADR-0042](0042-per-run-temp-dirs.md) (D10): --gate probe temp dir under [workspace] temp_root, not only system temp; [ADR-0065](0065-config-coverage.md) (D1): built-in check config-coverage and a feature registry for plugins; [ADR-0068](0068-completion-autoload.md) (D6): bash completion loads through a static loader in the wheel; [ADR-0077](0077-completion-ids.md) (D6, D10): completion via argcomplete, no orch __complete, one cache file per kind; [ADR-0182](0182-doctor-gate-probe-checkout.md) (D5).

## Context

Whether orch can run on a host or in a container shows up today only as failed attempts (`openspec/changes/orch-doctor/proposal.md`, "Why"). Each problem cost agent runs before a human found it:

- **Windows (2026-10-06/07):** MSYS2 bash ahead of Git Bash, `~` and the working directory in MSYS2 login shells, Git Bash without `/usr/bin`, `bin/` vs `Scripts/` in venvs, a relative `PYTHONPATH`, a removed `codex --full-auto` flag, a Codex sandbox user without access to `bd.exe`.
- **This devcontainer (2026-10-16):** two stale editable installs (`~/.local/bin/orch` and an `orch` script in the gate venv) pointed at removed worktrees. The first one came first on `PATH`, so `orch` failed with `ModuleNotFoundError`. A gate venv without `pytest-xdist` stopped an agent run (question `08l.22`).
- **Preflight is narrow:** it checks that programs resolve and that the gate shell keeps its working directory (ADR-0011). It checks no versions, logins, databases, gate tools or the install itself. There is also no command a human can run before the first `orch run`.
- **The CLI does not explain itself:** `orch --help` still says "Two-level Beads dispatcher", which predates single-repo mode (ADR-0014). 10 subcommands have no help line, most options have none, and there is no shell completion.
- **Later changes need a place for checks:** approval-policy (`beads-orch-xfl`, remote access), containers (`beads-orch-yjj`) and remote hosts (`beads-orch-4bz`, `beads-orch-vws`).

Code facts this ADR fits (develop at 4aa3699):

- `preflight.py` (depends on `config`/`util`) has `_resolve_one(prog)`, `resolve_gate_shell(gate_shell)`, `_shell_probe(argv)`, `_check_gate_shell(cfg)`, `shell_check(cfg)` and `check(cfg)`.
  - `_shell_probe` touches `.orch-preflight` in a temporary directory and runs `[*argv, "test -f .orch-preflight"]`.
  - `shell_check` covers git and the gate shell and is called by `cli.cmd_approve`.
  - `check` resolves `bd`, `git`, `cmd[0]` of every tool a role references (`config.role_tools`, first role wins in the label) and the first word of `openspec_archive`/`openspec_validate`. It logs a `.cmd`/`.bat` warning through `log` and then checks the gate shell. It prints `preflight: <msg>` per failure and raises `SystemExit(2)`.
  - `loop.run` imports `preflight` lazily and calls `preflight.check(C)`.
  - The tests call `preflight.resolve_gate_shell` and `preflight._check_gate_shell` and patch `preflight.subprocess.run`.
- `agents.install_fingerprint(dist=None, pkg_dir=None)` (REQ-19) parses `direct_url.json` and PEP 610 `dir_info.editable` of the **running** distribution inline.
- `strategies.Strategy` has `name`, `default_provider`, `default_family`, `sessions`, `env()`, `command()`, `classify()`, `transcript()` and `usage()`. Plugin strategies register in `hooks.STRATEGIES`.
- `hooks.load_plugins()` imports the modules and files of `[plugins]` once per process. A plugin registers at import time. `hooks.on` raises `ValueError` for an unknown event. `hooks.emit` catches every hook exception into a log line.
- `cli.build_parser` defines the subcommands. For each command whose `needs_config` is true, `cli.main` loads the config (exit 2 on `ConfigError`), applies the agent-run refusal (`REFUSED_IN_AGENT_RUN = {"run", "plan", "approve", "answer", "notify", "unpause"}` when `ORCH_AGENT_CONFIG` names this `orch.toml`), runs `load_plugins()` and runs `strategies.validate_strategies(C)`.
  - `config.find_config` raises `SystemExit` (not `ConfigError`) when no `orch.toml` is found.
- `gitops._gate_once(db, path, setup, command, timeout)` runs `gate_script(setup, command)` through `C.gate_shell` with `ORCH_GATE_STATUS` and returns `(rc | None, output, setup_failed)`.
- `beads.bd(db, *args, js=True, check=False)` returns `None` for a non-zero exit or empty output.
- On Python 3.11, `add_parser(name, help=argparse.SUPPRESS)` prints `==SUPPRESS==` in `orch --help`. A subparser added **without** `help` gets no help row, and `metavar` on `add_subparsers` keeps it out of the `{…}` list.
- The fake `bd` (Python `tests/fakes/bd` and Go `tests/fakes/bd-go/main.go`) reads `BEADS_DIR` before it dispatches and answers an unknown command (such as `version`) with `ok`. The fake agent needs `-p` and `ORCH_TICKET`.

This ADR records Decisions 1–6 of `openspec/changes/orch-doctor/design.md` (delta specs `workspace-doctor` and `cli-help`) and the rejected alternative (checks as hooks). It also settles what the design leaves open: the module and its imports, the exact API, the output and exit codes, how `doctor` loads its config, how preflight keeps its output, the probes, the flags, the help mechanics, the completion protocol and plugin registration.

**Contract changes:** three new commands (`orch doctor`, `orch completion`, the hidden `orch __complete`), five optional strategy attributes for plugin strategies (`probe_program`, `version_argv`, `login_argv`, `login_help_word`, `login_hint`), one new plugin API (`doctor.register`, `Check`, `Result`, `Context`), one new cache file of the completion (`<data_dir>/completion-approve.json`), new help texts, and `--gate`/`--live` refused inside an agent run. There is no new `orch.toml` key, result-file field, event, kind or prompt placeholder, and no change to the bundled prompts. The fake agent and fake `bd` learn the probes (Implementation guidance).

## Decision

### 1. A check registry in a new module `doctor.py`

**Module:** `src/beads_orch/doctor.py` (new). It imports:

- the standard library;
- `config`: `C`, `Config`, `ConfigError`, `find_config`, `role_tools`, `all_dbs`, `repo_path`, `base_of`, `tool_strategy`;
- `util`: `log`, `sh`, `git`, `resolve`, `own_group`, `direct_url_editable` (new, Decision 3);
- `hooks`: `STRATEGIES`, `load_plugins`;
- `strategies`: `validate_strategies`, `Strategy`;
- `beads`: `bd`;
- `gitops`: `probe_gate` (new, Decision 5).

It must not import `state`, `journal`, `agents`, `kinds`, `specs`, `loop`, `preflight` or `cli`. `preflight` and `cli` import it. Dependency order: `config`/`util` ← `beads` ← `state` ← `journal` ← `gitops` ← `doctor` ← `preflight` ← `loop`/`cli`. `doctor` sits beside `agents`: both import `gitops`, and neither imports the other. `preflight` stops being "`config`/`util` only". It is still imported lazily by `loop.run`, so `loop`'s import order does not change.

**API** (all public names are part of the plugin API):

```python
STATUSES = ("ok", "warn", "fail")
SCOPES = ("host", "repo", "tool")
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")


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


def register(check: Check) -> Check: ...
def checks() -> list[Check]: ...  # registration order, a copy
def make_context(cfg: Config | None, error: str | None = None) -> Context: ...
def run(
    ctx: Context,
    only: Collection[str] | None = None,
    deep: bool = False,
    live: bool = False,
    report: Callable[[Line], None] | None = None,
) -> list[Line]: ...
def resolve_program(prog: str) -> str | None: ...  # was preflight._resolve_one
def resolve_gate_shell(gate_shell: list[str]) -> str | None: ...  # moved from preflight
def version_of(text: str) -> str | None: ...  # Decision 4
```

**Registration rules.** `register` raises `ValueError` in each of these cases:

- the name does not match `NAME_RE`;
- the scope is not in `SCOPES`;
- `flag` is not `None`, `"gate"` or `"live"`;
- a check with the same name is already registered. The message is `doctor check '<name>' is already registered`.

Built-in checks register when `doctor` is imported, in the order of the table below. Plugin checks follow in plugin load order. `register` returns the check, so it can be used as a value.

**Running.** `run` does this:

- It replaces `ctx.deep`/`ctx.live` with the arguments.
- It selects the checks in registration order: those in `only`, if given, else all; drops a check with a `flag` whose flag is off; and skips a check with `needs_config` when `ctx.cfg is None`.
- It calls `fn` once for a `host` check (with `item=None`), once per `ctx.repos` entry for a `repo` check, and once per `ctx.tools` entry for a `tool` check, each time with `dataclasses.replace(ctx, item=…)`.
- Each returned `Result` becomes one `Line` with the label `name` (host) or `f"{name}:{item}"` (repo, tool). An empty list means "not applicable" and prints nothing. Examples: `windows-path` off Windows, and `openspec` when no repo uses it.
- An `Exception` raised by `fn` (not `BaseException`) becomes `Line(..., "fail", f"check raised {type(e).__name__}: {e}", "")`, and the next check or item still runs.
- A non-`list` return value, or an element that is not a `Result` or has a status outside `STATUSES`, becomes `fail` `check returned an invalid result`.
- Messages and hints are cut to 300 and 200 characters. Characters for which `str.isprintable()` is false become `?`, as in `orch logs`. So no check output can carry terminal escapes.
- `report`, when given, is called with each `Line` as soon as it exists, so `orch doctor` prints progressively. `run` returns all lines in that order.
- `run` raises `KeyError` with the name for an `only` name that is not registered. The CLI checks names before it calls `run` (Decision 7).

**Context.** `make_context(cfg)` derives `repos = tuple(all_dbs())` and `tools` from the roles in `cfg.roles` order. Each role contributes the tools of `role_tools(role_cfg)`, and a tool already seen is skipped. This is the order `preflight.check` uses today. Tools defined in `[tools]` but referenced by no role are not checked, as in preflight.

**Built-in checks** (registration order):

| # | Name | Scope | needs_config | Flag | What (decided in) |
|---|---|---|---|---|---|
| 1 | `python` | host | no | | `sys.version_info >= (3, 11)`; ok message `Python 3.12.3 (<sys.executable>)` |
| 2 | `install` | host | no | | Decision 3 |
| 3 | `config` | host | no | | config loads, plugins load, strategies validate (Decision 7) |
| 4 | `git` | host | no | | `git --version` (Decision 4) |
| 5 | `bd` | host | no | | `bd version`, Dolt-based (Decision 4) |
| 6 | `programs` | host | yes | | preflight's program resolution (Decision 2) |
| 7 | `gate-shell` | host | yes | | preflight's gate-shell resolution and working-directory probe (Decision 2) |
| 8 | `roots` | host | yes | | worktree root `C.wt_root` and snapshot root `C.snap` writable |
| 9 | `openspec` | host | yes | | `openspec --version` when a repo configures `openspec_archive`/`openspec_validate` (Decision 4) |
| 10 | `windows-path` | host | no | | Decision 8 |
| 11 | `repo` | repo | yes | | the path is a git work tree and has its base branch |
| 12 | `beads-db` | repo | yes | | the repo's Beads database is readable (Decision 4) |
| 13 | `gate` | repo | yes | `gate` | Decision 5 |
| 14 | `tool` | tool | yes | | program found, version, login (Decision 4) |
| 15 | `live` | tool | yes | `live` | Decision 5 |

- **`roots`:** one `Result` per root. A root is writable when its nearest existing ancestor (itself, if it exists) is a directory and `os.access(p, os.W_OK | os.X_OK)` holds. Nothing is created or written to find out. On failure the message is `worktree root <path> is not writable` (or `snapshot root …`) with the hint `fix the permissions or set [workspace] worktree_root`/`snapshot_root`.
- **`repo`:** runs `git rev-parse --is-inside-work-tree` and `git rev-parse --verify --quiet refs/heads/<base>^{commit}` (`base = base_of(db)`) via `util.git(..., cwd=repo_path(db), check=False, timeout=10)`.
  - If the path is missing: `fail` `<path> does not exist`.
  - If it is not a git work tree: `fail` `<path> is not a git work tree`.
  - If the base branch is missing: `fail` `base branch '<base>' not found in <path>`, hint `create the branch or set base_branch for repo <db>`. The label `repo:<db>` names the repo.
- **Overlap:** a missing tool program fails both `programs` (preflight's line) and `tool:<name>`. Both lines stay. `programs` is preflight's exact contract, and `tool:<name>` is the per-tool line the spec asks for.

### 2. Preflight runs on the registry, its output word for word

`preflight.check(cfg)` and `preflight.shell_check(cfg)` keep their signatures, output and exit code 2. They build `ctx = doctor.make_context(cfg)` and run registered checks:

- **`check(cfg)`:** `doctor.run(ctx, only=("programs", "gate-shell"))`.
- **`shell_check(cfg)`:** `doctor.resolve_program("git")` (failure message `git: not found on PATH`, as today), then `doctor.run(ctx, only=("gate-shell",))`.

The checks return preflight's messages unchanged, so the printed text is the same:

| Check | Result | Message (exact) | Preflight does |
|---|---|---|---|
| `programs` | `fail`, one per missing program, in today's order (`bd`, `git`, tools, OpenSpec words; first label wins) | `<prog>: not found on PATH (<label>)` | `print(f"preflight: {message}")` |
| `programs` | `warn`, one per tool resolving to a `.cmd`/`.bat` | today's text after `preflight: warning: ` (`tool:<t>, role:<r> resolves to '<path>', a .cmd/.bat shim; …`) | `log(f"preflight: warning: {message}")` |
| `programs` | one `ok` `<n> programs found` when nothing fails | | nothing |
| `gate-shell` | `fail` | `gate shell <prog>: not found` or `gate shell <argv0>: ignores working directory (probe dir: '<dir>')` | `print(f"preflight: {message}")` |
| `gate-shell` | `ok` | `gate shell is <resolved>` | `log(f"preflight: {message}")` (today's log line) |

All `fail` lines are printed in result order (programs first, then the gate shell, as today), and then `SystemExit(2)` is raised. `doctor` adds hints for its own output (`install <prog> or add its directory to PATH`; `set [general] gate_shell to a shell that keeps the working directory`), and preflight never prints them.

**Moves.** `_resolve_one`, `resolve_gate_shell` and `_shell_probe` move to `doctor` (as `resolve_program`, `resolve_gate_shell`, `_shell_probe`). The probe calls `subprocess.run(...)` through the `subprocess` module attribute, never `from subprocess import run`. `preflight` keeps these names for its tests and callers:

- `from .doctor import resolve_gate_shell`;
- `_resolve_one = doctor.resolve_program`;
- `_check_gate_shell(cfg) -> list[str]`, which runs `gate-shell` through the registry, logs the `ok` line and returns the `fail` messages;
- `import subprocess  # noqa: F401 - tests patch preflight.subprocess.run (same module object)`.

The existing preflight tests (`tests/e2e/test_preflight.py`, `test_req_gate_shell_preflight.py`, `test_req_tool_trailer_preflight.py`) pass unchanged. Plugin checks never run in preflight, so a plugin cannot stop `orch run` through a check.

### 3. Install check

The `install` check:

1. **PATH walk:** walks `os.environ["PATH"].split(os.pathsep)` in order and skips empty and relative entries. In each directory it looks for `orch` (POSIX) or `orch.exe` (Windows). A candidate counts when it is a regular file and, on POSIX, `os.access(p, os.X_OK)` holds. Candidates are deduplicated by `os.path.realpath`, and at most 20 are kept.
2. **No candidate:** `warn` `no orch on PATH (this orch: <sys.argv[0]>)`, hint `install with pipx install beads-orch, or add its bin directory to PATH`.
3. **Version probe:** runs `[first, "--version"]` with the user's environment unchanged (what the user gets by typing `orch`), `cwd=tempfile.gettempdir()`, `timeout=10`, captured, never shown. It works when the exit code is 0 and stdout matches `^orch (\S{1,60})\s*$`.
4. **First candidate fails** (non-zero exit, timeout, `OSError`): the next candidates are probed the same way (at most 5 more), and the first one that works is named. The check returns `fail` with the message `<first> does not run (exit <n>|timed out)` and, if found, `; working install further down PATH: <path> (orch <v>)`. The hint is `remove or fix <first>; check for a stale editable install`.
5. **Shebang:** for each candidate that is not an `.exe`, it reads at most the first 512 bytes. If they start with `#!`, it takes the first line (decoded UTF-8 with `errors="replace"`). The interpreter is its first token, or the token after `env` (and after `-S`) for `/usr/bin/env python3`, resolved by `shutil.which`. A Windows `.exe` launcher has no readable shebang, so its interpreter is unknown and only `--version` and the editable search apply.
6. **Editable detection:** a bounded glob, without running Python. The roots are the candidate's directory parent (`<bin>/..`, which also covers `~/.local`) and the interpreter's prefix (`<interpreter>/../..`). The patterns are `lib/python3*/site-packages/beads_orch-*.dist-info/direct_url.json` and `Lib/site-packages/beads_orch-*.dist-info/direct_url.json`. At most 10 matches are used, each file at most 64 KiB. Each file goes through `util.direct_url_editable(text: str) -> bool`, which returns true when the JSON has `dir_info.editable is True` and never raises. For an editable install the check also reports `url` from that JSON (a `file://` URL as a path) and whether that directory exists.
7. **Warnings:** the result is `warn` when more than one distinct candidate exists (all paths named), when the first candidate is editable (its source path named, plus `(missing)` when the directory is gone), or when the first candidate's version differs from `beads_orch.__version__` (`orch on PATH is <v>, this orch is <v>`). One `Result` carries all warnings, joined with `; `.
8. **Otherwise** the result is `ok` with the message `<first> (orch <v>)`.

**Relation to REQ-19.** The PEP 610 parsing moves out of `agents.install_fingerprint` into `util.direct_url_editable` and is shared by both. `install_fingerprint`'s behaviour and return value do not change. `doctor` does not call `install_fingerprint`, because it describes the running process's distribution, while the install check looks at the scripts on `PATH`, which may belong to other interpreters. The check reports paths and never removes, rewrites or reinstalls anything.

### 4. Version, login and database probes

**Common rules:**

- Every probe is a fixed argument list run with `util.sh(argv, cwd=…, check=False, timeout=10)` (resolved through `PATH`, no `shell=True`).
- Output is untrusted text. Only the exit code, `version_of(...)` on the first 64 KiB of stdout (then stderr when stdout has no match), and the fixed word checks below are used. No other output is ever printed or stored.
- `FileNotFoundError`/`OSError` means `fail` `<prog> not found on PATH`. `subprocess.TimeoutExpired` means `warn` `<prog> --version timed out` (or `… login status unknown (timed out)`).

**Version pattern:** `VERSION_RE = re.compile(r"(?<![\w.])v?(\d{1,4}\.\d{1,4}(?:\.\d{1,6})?(?:[-+][0-9A-Za-z.-]{1,40})?)")`. `version_of` returns the first match (at most 60 ASCII characters), else `None`. Examples: `git version 2.45.1.windows.1` gives `2.45.1`, `bd version 1.3.1 (c1c4b642a: …)` gives `1.3.1`, and `2.1.296 (Claude Code)` gives `2.1.296`.

**Program probes:**

| Check | argv | ok | warn / fail |
|---|---|---|---|
| `git` | `git --version`, cwd `tempfile.gettempdir()` | `git <v>` | non-zero exit: `fail`; no version: `warn` `git version not recognised` |
| `bd` | `bd version`, cwd `tempfile.gettempdir()`, environment without `BEADS_DIR` | `bd <v> (Dolt-based)` | missing: `fail`, hint `install a Dolt-based Beads release (bd dolt … exists)`; non-zero exit or no version: `warn` `bd version not recognised`; version below `BD_DOLT_MIN`: `warn` `bd <v> predates the Dolt backend` |
| `openspec` | `<word> --version`, when the first word of any repo's `openspec_archive`/`openspec_validate` has the stem `openspec` (case-insensitive, `.cmd`/`.exe` stripped). Another word (for example `npx`) gives `ok` `<word> resolves; version not probed`. No repo using OpenSpec gives no line. | `openspec <v>` | missing: `fail` (also reported by `programs`); no version: `warn` |

**"Dolt-based"** means that the `bd` release keeps issues in Dolt and has `bd dolt …` (the README's install requirement). It is judged only from the version output: `version_of(...)` parsed into an int tuple must be `>= BD_DOLT_MIN = (1, 0, 0)`. `BD_DOLT_MIN` is a module constant. A wrong threshold costs a warning and never a failure, because the result is `warn`. orch runs no `bd dolt` probe, because that subcommand could touch a database.

**`beads-db` (per repo):** `beads.bd(db, "list", "--limit", "1", js=True, check=False)`. That is the existing wrapper with `BEADS_DIR=<repo>/.beads` and `cwd=repo_path(db)`, a read command only.

- `ok` `readable` when the result is a `list`, or a `dict` with an `issues` list.
- `fail` `bd list failed in <path>` when it returns `None`, with the hint `run bd init or bd bootstrap in <path>, or check its .beads directory`.
- `fail` `bd list returned no JSON` on `json.JSONDecodeError`.

`doctor` issues no other `bd` subcommand. That `bd list` changes nothing is `bd`'s own contract.

**Tool probes (`tool:<name>`).** `strategies.Strategy` gains five class attributes, all optional, with base defaults that probe nothing:

```python
probe_program: str | None = None  # the CLI the argv lists below are meant for
version_argv: tuple[str, ...] | None = None  # appended to the tool's program; None: no probe
login_argv: tuple[str, ...] | None = None  # appended to the tool's program; exit 0 = logged in
login_help_word: str | None = None  # probe login only when `<program> --help` lists this subcommand
login_hint: str | None = None  # the hint for a failed login probe
```

| Strategy | `probe_program` | `version_argv` | `login_argv` | `login_help_word` | `login_hint` |
|---|---|---|---|---|---|
| `generic` (and plugin strategies that set nothing) | `None` | `None` | `None` | `None` | `None` |
| `claude-code` | `"claude"` | `("--version",)` | `("auth", "status")` | `"auth"` | ``"run `claude auth login`"`` |
| `codex` | `"codex"` | `("--version",)` | `("login", "status")` | `None` | ``"run `codex login`"`` |

`generic` probes nothing because its program is arbitrary. Running an unknown program with `--version` could start a session or do anything else, so a plugin strategy opts in by setting the attributes.

The `tool` check for tool `t` with strategy `s = hooks.STRATEGIES[tool_strategy(t)]`:

1. `prog = cmd[0]`, then `path = resolve_program(prog)`. If there is no path: `fail` `<prog> not found on PATH`, hint `install <prog> or add its directory to PATH`. Stop.
2. **Probes apply** only when `s.probe_program` is set and the lower-cased stem of `prog` (with `.exe`/`.cmd`/`.bat` stripped) equals it. Otherwise the result is `ok` `<path>; not probed`. This guard keeps a wrapper such as `["wsl", "claude", …]` from receiving `wsl auth status`.
3. **Version:** `[path, *s.version_argv]` gives `<prog> <v>`. A non-zero exit or no version gives a `warn` part `version not recognised`.
4. **Login,** when `s.login_argv`:
   1. With `s.login_help_word`, it first runs `[path, "--help"]`. The subcommand is listed when the first 64 KiB of stdout plus stderr match `^\s{2,}<word>\b` (multiline, the word `re.escape`d). If not listed, it adds the `warn` part `login status unknown` and stops.
   2. It runs `[path, *s.login_argv]`. Exit 0 means `logged in`. Any other exit code gives `fail` `not logged in` with hint `s.login_hint` (or `log in to <prog>`). A timeout gives `warn` `login status unknown (timed out)`.
5. **Result:** one `Result` per tool. Its status is the worst of the parts. Its message joins the parts with `, `, for example `claude 2.1.296, logged in` or `codex 0.46.0, not logged in`.

Version and login probes run with `os.environ` plus `s.env()`, `cwd=tempfile.gettempdir()` and no session id. They never get the scrubbed agent environment of ADR-0007, which only makes sense with the agent wrapper.

### 5. `--gate` and `--live`, off by default

**`gate` (repo scope, `flag="gate"`):**

- **Commands:** the repo's `test_command`, `attempt_test_command` and `gate_rerun`, in this order, empty and duplicate strings skipped. A repo with none gives `ok` `no gate command configured`. `TEST:` lines of tickets are not considered, since doctor reads no tickets.
- **First program:** `shlex.split(command, posix=True)`. Leading tokens matching `^[A-Za-z_][A-Za-z0-9_]*=` (environment assignments) are skipped. The first remaining token must match `^[A-Za-z0-9_./+-]{1,200}$`. A command that does not split, or whose first token does not match, gives `warn` `cannot take the first program of <field>`. Examples: `ruff check . && …` gives `ruff`, and `python -m pytest …` gives `python`.
- **Probe:** for each distinct program, `gitops.probe_gate(db, cwd, f"command -v {shlex.quote(prog)} >/dev/null", timeout)`.
  - `probe_gate` is a new public wrapper of `_gate_once` that returns `(rc | None, setup_failed)` and drops the output. So `gate_setup`, `gate_script`, `ORCH_GATE_STATUS` and `C.gate_shell` work exactly as in a gate (ADR-0011).
  - `cwd` is a fresh `tempfile.TemporaryDirectory(prefix="orch-doctor-gate-")`. A ticket worktree is also fresh: untracked files such as a `.venv` in the checkout are not there either. Running in the checkout could let `gate_setup` write into it.
  - `timeout = min(C.general.get("timeout_s", 3600), 600)`.
- **Results:** one `Result` per repo.
  - `setup_failed`: `fail` `gate_setup failed (exit <n>)`.
  - `rc is None`: `fail` `gate probe timed out`.
  - Non-zero `rc`: `fail` `<prog> not found after gate_setup`, hint `install <prog> into the environment that gate_setup activates`. The label `gate:<db>` names the repo.
  - Otherwise: `ok` `<prog>, <prog> found`.
- `--gate` runs the configured `gate_setup`, that is, project code, exactly as a gate does. This is why it is off by default.

**`live` (tool scope, `flag="live"`):**

- **Prompt:** the constant `LIVE_PROMPT = "Reply with OK."`, never a bundled prompt.
- **argv:** `s.command(cmd, LIVE_PROMPT, session=str(uuid.uuid4()), resume=False)`.
- **Run:** `util.sh(argv, cwd=tmp, check=False, timeout=120, extra_env=s.env(), group=True)` in a fresh `tempfile.TemporaryDirectory(prefix="orch-doctor-live-")`, which is removed afterwards. With `group=True`, the whole process tree ends on timeout.
- **Answered:** exit 0 and `re.search(r"\bOK\b", stdout[:65536])` give `ok` `answered`.
  - Exit 0 without the match gives `warn` `ran but did not answer OK`.
  - Non-zero exit gives `fail` `no answer (exit <n>)`. When `s.classify(stdout, stderr)` (contained like `_safe_classify`) returns a `Failure`, the class word is added: `quota` or `network`. Its `detail` is not shown.
  - Timeout gives `fail` `no answer in 120 s`.
  - The output is never printed.
- **Cost:** one prompt per tool per `orch doctor --live`, and none without the flag. The run is not journaled (ADR-0022 journals `run_agent` runs only, and doctor writes nothing). The tool keeps its own session record, as for any run of that tool.

**Inside an agent run** (ADR-0007 Decision 4, extended here; ADR-0007 and ADR-0015 are not edited): `orch doctor` without flags, `orch completion` and `orch __complete` are allowed. `orch doctor --gate` and `orch doctor --live` print `orch doctor: dispatcher commands are not available inside an agent run` to stderr and exit 2 when `cli.own_agent_workspace(C.path)` holds after the config loads. `REFUSED_IN_AGENT_RUN` does not change. The refusal is per flag, and `cmd_doctor` applies it itself because `doctor` loads its config itself (Decision 7). An agent can run `--gate` work through its own gate anyway. The refusal stops nested agent runs that spend tokens, and project code running outside the ticket's worktree.

### 6. Help and completion from the parser

**Help:**

- `ArgumentParser(prog="orch", description=DESCRIPTION, epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)` with:

  ```python
  DESCRIPTION = (
      "Dispatch Beads tickets to coding agents in git worktrees, gate their work, "
      "and merge it after approval; for one repo or a workspace of repos."
  )
  EPILOG = """\
  usual flow:
    orch doctor                       check this host and workspace
    orch plan TEXT | --change NAME    turn a request or spec into tickets
    orch run                          dispatch ready tickets to agents
    orch questions, orch answer ID    answer what agents asked
    orch pending, orch approve ID     merge reviewed work
    orch status, orch logs, orch metrics
  docs: README.md and docs/ in the beads-orch repository"""
  ```

- Every `add_parser` of a public command gets `help=`. Every `add_argument` gets `help=`, including the top-level `--version` (`show orch's version and exit`). The texts sit next to their definitions in `cli.build_parser`.
- **Hidden commands:** the module constant `HIDDEN_COMMANDS = frozenset({"__complete"})`. A hidden command is added **without** a `help` argument (`argparse.SUPPRESS` prints `==SUPPRESS==` on Python 3.11), and `add_subparsers(dest="cmd", required=True, metavar="COMMAND")` keeps it out of the usage line. It still parses.
- **Parser-walking test** (`tests/unit/test_cli_help.py`): from `build_parser()` it finds the `_SubParsersAction`. For each name in `choices` not in `HIDDEN_COMMANDS`, a `_choices_actions` entry with that name must have a non-empty `help`. For each subparser's `_actions` except `_HelpAction`, and for the top-level actions, `help` must be a non-empty string that is not `SUPPRESS`. A failure message names the subcommand and the option (`orch approve: ids has no help`). A second test asserts that `HIDDEN_COMMANDS` entries have no help row.

**Completion:**

- **`orch completion bash`:** positional `shell` with `choices=["bash"]`, `needs_config=False`, exit 0. It reads the template `src/beads_orch/templates/completion.bash` (package data, read through `importlib.resources` like `cmd_init`'s templates). It replaces three placeholders with data walked from `build_parser()` at runtime:
  - `@ORCH_TOP@`: the top-level options;
  - `@ORCH_COMMANDS@`: the public subcommands, without `HIDDEN_COMMANDS`;
  - `@ORCH_CASES@`: one `case` arm per subcommand.

  Every word written into the script must match `^-{0,2}[A-Za-z0-9][A-Za-z0-9_.-]*$`. The renderer raises `ValueError` otherwise, which is a developer error caught by the test, never a runtime input. So the static words carry no quote, glob or expansion characters.
- **Each case arm** calls `_orch_sub '<options>' '<option=kind …>' '<positional kind>'`:
  - options that take a value and have a value kind list it;
  - an option with a value but no kind gets no candidates;
  - the positional kind is empty when there is none;
  - fixed `choices` of positionals and options become static words.
- **Value kinds** live in `cli.COMPLETE_KINDS`:

  | Where | Kind |
  |---|---|
  | `answer` `qid` | `questions` |
  | `approve` `ids` | `approve` |
  | `unpause` `provider` | `paused` |
  | `prompts` `--copy` | `prompts` |
  | `plan` `--change`, `expedite` `--change`, `unexpedite` `--change` | `changes` |

- **No `eval`, no `compgen -W`.** `compgen -W` expands its word list, so a value containing `$(…)` would run. Static words are matched in a `for w in $words` loop over the validated tokens. Dynamic values are read with `while IFS= read -r line; do [[ $line == "$cur"* ]] && COMPREPLY+=("$line"); done < <(command orch __complete "$kind" 2>/dev/null)`. The quoted `"$cur"` is a literal prefix, and `$line` is never expanded. `complete -o default -F _orch orch` falls back to file names when nothing matches (for `--file`, `--csv`). zsh users load the script through `autoload -U bashcompinit && bashcompinit` (documented in task 5.1). `--config` typed on the command line is skipped when the script looks for the subcommand, and it is not passed to `__complete`, which uses `$ORCH_CONFIG` or the upward search.
- **`orch __complete <kind>`:**
  - It is hidden, has `needs_config=False` and takes `kind` without `choices`, so argparse never errors on it.
  - The whole body sits in `try: … except Exception: pass`. `SystemExit` from `find_config` is caught as well, and the command always exits 0 and never writes to stderr.
  - It loads the config itself (`C.load(find_config(None))`), never loads plugins and never logs.
  - It prints one value per line. It drops a value that is not a `str`, is longer than 200 characters, or has a non-printable character (which covers newlines and terminal escapes). It prints every other value literally, so an id containing `$(...)` is printed as such.
  - An unknown kind, a missing workspace or missing data prints nothing.

  | Kind | Source (read only) |
  |---|---|
  | `questions` | `state.q_all()`: `q["id"]` of each question without `answer`, file order |
  | `approve` | the cache below, else per `all_dbs()` repo `beads.open_issues(db)` filtered by the label `ready-to-merge` (the open part of `orch pending`); `bd ready` is not used, because a ticket waiting for approval is not ready work |
  | `paused` | `state.pause_entries(state.load_state(), now)` keys whose `until` is in the future or `None` |
  | `prompts` | the bundled prompt names (as `orch prompts`), then `all`; needs no config |
  | `changes` | per repo, the directory names under `repo_path(db)/openspec/changes/`, without `archive`, matching ADR-0021's `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$` without `..`, sorted, deduplicated |

- **The `approve` cache** is the only write of `__complete`.
  - **File:** `C.data / "completion-approve.json"` with the content `{"v": 1, "config": "<str(C.path)>", "time": <time.time() float>, "ids": [<str>, …]}` (at most 1000 ids).
  - **Valid** when it parses, `v == 1`, `config` equals `str(C.path)`, `0 <= time.time() - time < 10` and `ids` is a list of `str`. Anything else is a miss.
  - **Writing:** only when `C.data` is an existing directory, which is never created. It writes `completion-approve.json.<pid>.tmp` with `os.open(..., O_WRONLY | O_CREAT | O_EXCL, 0o600)`, then `os.replace`. Every `OSError` is ignored.
  - The other kinds are not cached.

### 7. The `orch doctor` command

`orch doctor [--gate] [--live] [--list] [--only NAME]` has `needs_config=False`. `cmd_doctor` loads the config itself, so a broken config is a `fail` line and not exit 2:

1. **Load:** `C.load(find_config(a.config))`, then `hooks.load_plugins()`, then `strategies.validate_strategies(C)`. Any `Exception` or `SystemExit` raised there is caught, `cfg = None`, and `config_error` is set:
   - `ConfigError` and other exceptions: `str(e)`;
   - plugin loading: `plugin loading failed: <type>: <msg>`;
   - `SystemExit`: its message.

   The `config` check reports it as `fail` with the hint `fix orch.toml or pass --config`, or as `ok` `<C.path>`. Plugin checks are only registered when plugins loaded.
2. **Refusal:** with `--gate` or `--live` and a loaded config, the agent-run refusal of Decision 5 applies (exit 2).
3. **`--only NAME`:** an unknown NAME prints `orch doctor: unknown check '<NAME>'; see orch doctor --list` to stderr and exits 2. If NAME has a `flag` that is off (for example `--only gate` without `--gate`), it prints `orch doctor: check '<NAME>' needs --<flag>` and exits 2. Without a config, only built-in checks are known.
4. **`--list`:** prints one line per registered check, `f"{name:<14}{scope:<6}{doc}"`, with ` (--gate)`/` (--live)` appended for flagged checks. It exits 0. Without a config it lists the built-in checks and adds the line `(plugin checks not listed: configuration not loaded)`.
5. **Run:** `doctor.run(make_context(cfg, error), only, deep=a.gate, live=a.live, report=print_line)`. Each line is `f"{status:<5}{label}  {message}"`, and for `warn`/`fail` with a hint, `f"  — hint: {hint}"` is appended. Example:

   ```
   ok   python  Python 3.12.3 (/usr/bin/python3)
   warn install  /home/u/.local/bin/orch (orch 0.9.0); 2 orch on PATH: /home/u/.local/bin/orch, /usr/local/bin/orch — hint: remove the ones you do not use
   ok   config  /ws/beads-orch/orch.toml
   ok   git  git 2.56.0
   ok   bd  bd 1.3.1 (Dolt-based)
   ok   programs  5 programs found
   ok   gate-shell  gate shell is /usr/bin/bash
   ok   roots  worktree root /ws/.orch-worktrees
   ok   roots  snapshot root /ws/.orch-snapshot
   ok   repo:beads-orch  /ws/beads-orch on develop
   ok   beads-db:beads-orch  readable
   fail tool:codex  codex not found on PATH — hint: install codex or add its directory to PATH
   doctor: 11 ok, 1 warn, 1 fail
   ```

   The last line is `doctor: <a> ok, <b> warn, <c> fail`. When checks were skipped for a missing config, it adds `, <k> checks skipped (configuration not loaded)`.
6. **Exit codes:** 1 when any line is `fail`, else 0. Usage errors (argparse), an unknown or flag-less `--only` name, and the refusal exit 2.

### 8. Windows checks

`windows-path` (host, `needs_config=False`) returns `[]` unless `sys.platform == "win32"`. It only ever returns `ok` or `warn`:

- **Bash order:** for each `PATH` entry (in order) containing `bash.exe`, it classifies the directory by its `os.path.normcase` path:
  - `git` when it contains `\git\` (Git for Windows `bin` or `usr\bin`);
  - `msys2` when it contains `\msys64\`, `\msys32\` or `\msys2\`;
  - `wsl` when it equals `%SystemRoot%\system32`;
  - `other` otherwise.

  It warns `first bash on PATH is <kind> (<dir>), not Git Bash` when the first one is not `git`, with the hint `put Git's bin directory before MSYS2 on PATH, or set [general] gate_shell to Git's bash.exe`.
- **Git `usr\bin`:** it warns `Git usr\bin is not on PATH` when a Git `bin` entry is present but no Git `usr\bin` entry is.
- **Relative `PYTHONPATH`:** it warns `relative PYTHONPATH entry <e>` for each relative entry of `PYTHONPATH`.
- With no warnings, it returns `ok` `PATH order fine`.

Its tests patch `sys.platform` and `PATH` (`tests/unit`). The check reads only the environment and `os.path.isfile`.

### 9. Plugin checks

A plugin module or file from `[plugins]` registers at import time:

```python
from beads_orch import doctor


def remote_access(ctx: doctor.Context) -> list[doctor.Result]:
    ...  # ctx.item is the repo db; read-only
    return [doctor.Result("ok", "origin reachable")]


doctor.register(doctor.Check("remote-access", "repo", remote_access, doc="remote answers"))
```

A duplicate or invalid registration raises `ValueError` while the plugin loads. In `orch doctor`, the `config` check reports it as `fail` (Decision 7). For other commands, plugin load errors behave as today: `hooks.load_plugins` is unchanged, so the exception ends the command, like any plugin import error. A plugin check runs only in `orch doctor`, never in preflight or the loop. So the guarantee that a plugin can never stop the loop holds, and an exception inside a check is a `fail` line. A plugin check is expected to be read-only and to bound its own run time. orch cannot interrupt a check that hangs.

### 10. What doctor never does

- **`orch doctor` never writes to Beads, git or orch's state.**
  - Beads: only `bd version` and `bd list --limit 1`.
  - git: only `git --version`, `git rev-parse`; no worktree, branch, ref or config change.
  - orch's state: no `state.json`, questions, decisions, journal, logs or agent wrapper written, and no data directory created.
  - It creates only temporary directories under the system temp directory and removes them (`gate-shell` probe, `--gate`, `--live`). (Amended by ADR-0042: the `--gate` probe runs through `gitops.probe_gate`, whose gate shell also gets its own per-run directory below `[workspace] temp_root`, created if missing and removed after the probe; the `temp` check only reads that root.)
  - What `gate_setup` (with `--gate`) and the agent tool (with `--live`) write is their own doing, as in a gate or an agent run.
- **`orch completion`** writes nothing. **`orch __complete`** writes only the `approve` cache file (Decision 6).
- **Never:** fixing problems, installing tools, editing `PATH`, deleting stale installs, contacting a remote, checking container images.

### Non-goals

- `orch setup` or any automatic fix.
- Remote-access checks (approval-policy, `beads-orch-xfl`) and container or remote-host checks (`beads-orch-yjj`, `beads-orch-4bz`, `beads-orch-vws`). Those changes register their own checks.
- zsh, fish or PowerShell scripts of their own (zsh through `bashcompinit`), and help or completion for `orch-agent`.
- Checking the scrubbed agent environment (`--live` runs with the user's environment).
- Version minimums for git, `openspec` or agent CLIs (only `BD_DOLT_MIN`).
- A timeout for plugin checks.

## Rejected alternatives

- **Checks as hooks (`hooks.on("doctor")` + `hooks.emit`).** The design's alternative. `emit` swallows every exception into a log line, so a raising check could not become its `fail` line. Events are a fixed set with keyword arguments and no scope, so per-repo and per-tool iteration, `--list` and `--only` would have no data to work from. Hook return values are untyped lists, not statuses with hints. Making `emit` report statuses would change the contract of every event (Decision 1).
- **Preflight keeping its own code beside the registry.** Two copies of program resolution and the gate-shell probe would drift. Running the registered checks with preflight's exact messages keeps one implementation and today's output (Decision 2).
- **`orch doctor` as a normal `needs_config` command.** `main` would exit 2 with the `ConfigError` before any check runs, so the most common first-run problem would never appear as a `fail` line with a hint (Decision 7).
- **Detecting an editable install by running each candidate's interpreter** (`python -c "import importlib.metadata …"`). That runs code in every interpreter on `PATH`. A bounded glob for `direct_url.json` answers the same question by reading files (Decision 3).
- **Calling `install_fingerprint` for the install check.** It describes the running process, not the scripts on `PATH`. Only its PEP 610 parsing is shared (Decision 3).
- **`bd dolt` or `bd info` to detect Dolt.** These may open or touch a database. A version threshold from `bd version` reads nothing and only warns (Decision 4).
- **A `--version` probe for every tool, including `generic`.** An arbitrary program run with `--version` may start a session or ignore the flag. Strategies opt in (Decision 4).
- **`--gate` in the repo checkout.** `gate_setup` could write into the user's checkout, and a fresh worktree has no untracked files either. A temporary directory matches a gate's starting point closer (Decision 5).
- **`compgen -W "$(orch __complete …)"`.** `compgen -W` expands its words, so a ticket id like `$(touch x)` would run. A `read -r` loop takes values literally (Decision 6).
- **A completion script generated at build time or checked in.** It would drift from the parser and from plugin-free installs. Rendering at runtime from `build_parser()` keeps it exact (Decision 6).

## Consequences and risks

- **Login probes differ between CLI versions:** `claude auth status` only runs when `claude --help` lists `auth`. Otherwise the result is `warn` `login status unknown`. A CLI that changes the exit code of its status command shows up as a wrong `fail`/`ok`, never as a crash.
- **`BD_DOLT_MIN` may be wrong** for some old release. The result is only a warning, and the constant is a one-line change.
- **`--gate` runs project code** (the configured `gate_setup` and `command -v`) exactly as a gate does. It is off by default and refused inside an agent run.
- **`--live` spends tokens** (one short prompt per tool). It is off by default and refused inside an agent run. The tool writes its own session record.
- **Completion latency:** `approve` calls `bd list` per repo, at most once per 10 s thanks to the cache. The other kinds read local files only. A hanging `bd` hangs the Tab press, because `beads.bd` has no timeout. That is accepted for this change.
- **Preflight now imports `doctor`, and through it `gitops`.** `loop.run` already imports both, so `orch run` does not change. `cmd_approve` imports `preflight` lazily as today.
- **Duplicate lines:** a missing tool program appears in `programs` and in `tool:<name>`. This keeps preflight's contract unchanged.
- **Plugin checks can hang `orch doctor`.** That is documented in `docs/extending.md` (task 5.1).
- **No new runtime dependency** (ADR-0004): `argparse`, `dataclasses`, `glob`, `json`, `os`, `re`, `shlex`, `shutil`, `subprocess`, `sys`, `tempfile`, `uuid` only.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - **Subprocesses:** every probe is a fixed argument list without `shell=True`. The gate shell is used only for `--gate`, through `gitops.probe_gate`/`_gate_once` as in a gate. The only interpolated token is the first program of a gate command, taken from `orch.toml` (not from tickets or agent output), checked against a strict pattern and `shlex.quote`d. The `.orch-preflight` probe is unchanged.
  - **Untrusted output:** the output of external programs (`--version`, `--help`, login status, `bd list`, the live answer) is used only as an exit code, a version match, a fixed-word match or JSON shape. It is never printed, never becomes an argument and is never stored. All printed text is cut and stripped of non-printable characters.
  - **Files read:** shebang lines (512 bytes), `direct_url.json` (64 KiB, 10 files) found by a bounded glob, the question files, `state.json` and the change directories (completion). All are parsed as data.
  - **Completion values** are printed one per line, never evaluated: no `eval` and no `compgen -W` in the script, literal `read -r` and `[[ == "$cur"* ]]`. Non-printable values are dropped. The script's static words are validated at render time.
  - **Writes:** none by `orch doctor` (Decision 10). The `approve` cache is written 0600 with `O_EXCL` + `os.replace`, only into an existing data directory.
  - **Refusals:** `--gate`/`--live` are refused inside an agent run of the same workspace (ADR-0007 Decision 4 extended).

## Implementation guidance

Work packages map to `openspec/changes/orch-doctor/tasks.md` (2.1–5.1).

These tickets are `security-sensitive`: 2.2 (preflight, gate-shell probe), 3.1 (install check: runs `orch --version`, reads files), 3.3 (subprocess probes, parsing tool output), 3.4 (`--gate` through the gate shell, `--live` agent runs) and 4.3 (completion script and `__complete` values). 2.1, 3.2, 3.5, 4.1, 4.2 and the docs are not.

**`src/beads_orch/doctor.py` (new):** the API of Decision 1 and the built-in checks in the order of the table. One private function per check: `_python`, `_install`, `_config`, `_git`, `_bd`, `_programs`, `_gate_shell`, `_roots`, `_openspec`, `_windows_path`, `_repo`, `_beads_db`, `_gate`, `_tool` and `_live`. Constants `BD_DOLT_MIN = (1, 0, 0)`, `VERSION_RE`, `LIVE_PROMPT`, `PROBE_TIMEOUT = 10`, `LIVE_TIMEOUT = 120` and `GATE_TIMEOUT_MAX = 600`. Helpers `version_of(text) -> str | None`, `_clean(text, n) -> str` (non-printable characters to `?`, cut), `_first_program(command) -> str | None` (Decision 5), `_orch_candidates(path_env: str) -> list[Path]` and `_shebang_interpreter(p: Path) -> str | None` (Decision 3).

**`src/beads_orch/preflight.py`:** `check` and `shell_check` on `doctor.run` (Decision 2), plus the compatibility names and the `noqa` import. The module docstring names the registry.

**`src/beads_orch/util.py`:** `direct_url_editable(text: str) -> bool`.

**`src/beads_orch/agents.py`:** `install_fingerprint` uses `util.direct_url_editable`. No other change.

**`src/beads_orch/gitops.py`:** `probe_gate(db: str, cwd: str, command: str, timeout: int) -> tuple[int | None, bool]`, a wrapper of `_gate_once` that drops the output and keeps `setup_failed`. `_gate_once` is unchanged.

**`src/beads_orch/strategies.py`:** the five attributes on `Strategy` (defaults `None`) and their values on `ClaudeCode` and `Codex` (Decision 4).

**`src/beads_orch/cli.py`:**

- `DESCRIPTION`, `EPILOG`, `HIDDEN_COMMANDS` and `COMPLETE_KINDS`.
- Help texts on every public subcommand and argument, and `metavar="COMMAND"`.
- Subparsers:
  - `doctor`: `--gate`, `--live`, `--list`, `--only NAME`; `needs_config=False`, `f=cmd_doctor`;
  - `completion`: `shell` with `choices=["bash"]`; `needs_config=False`;
  - `__complete`: `kind`; no help, `needs_config=False`.
- `cmd_doctor(a)` (Decision 7), `cmd_completion(a)`, `cmd_complete(a)`, `render_bash(parser) -> str`, `_complete_values(kind) -> list[str]` and the cache helpers `_approve_cache_read() -> list[str] | None` and `_approve_cache_write(ids)`.
- `main` is unchanged apart from the new subparsers, and `REFUSED_IN_AGENT_RUN` is unchanged.

**`src/beads_orch/templates/completion.bash` (new, package data):** the functions `_orch`, `_orch_sub`, `_orch_words` and `_orch_values`, and `complete -o default -F _orch orch`. It has no `eval` and no `compgen -W`. The placeholders are those of Decision 6.

**Fakes:**

- **`tests/fakes/bd`** (Python) **and `tests/fakes/bd-go/main.go`:** answer `version` with `bd version 1.3.1 (fake)` and exit 0 **before** reading `BEADS_DIR`. The Go binaries in `tests/fakes/bin/*` and `SOURCE.sha256` are rebuilt (ADR-0005). `list --limit 1` already works (`--limit` is ignored).
- **`tests/fakes/agent`:** before it reads `ORCH_TICKET`, it answers a prompt whose first line is `Reply with OK.` by printing `OK`, appending one line to the file named by `FAKE_LIVE_LOG` when that variable is set, and exiting 0. `--version` and `--help` are not needed, because the fake agent's `cmd[0]` stem is not `claude`/`codex`, so the `tool` check reports `not probed`. Login tests use small `claude`/`codex` scripts written by the test into a temporary `PATH` directory.

**Docs (task 5.1, not this ticket):**

- README: `orch doctor`, `source <(orch completion bash)`, and a Windows section with WSL2.
- `docs/development.md`.
- `docs/extending.md`: registering a check from a plugin (Decision 9), and the five strategy attributes under "Plugin strategies".
- `docs/architecture.md`: the dependency line (`gitops ← doctor ← preflight`) and the security-model lines. This ticket adds only the module rows.
- `changelog.d/+orch-doctor.added.md`.

**No change to:** `orch.toml` keys and the templates `orch.toml`/`orch-workspace.toml`, result-file fields, events, kinds, prompt placeholders, bundled prompts, `hooks.load_plugins`, `REFUSED_IN_AGENT_RUN`.

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_doctor_registry.py` | registration order kept, plugin checks after built-ins; duplicate name, bad name, scope or flag raise `ValueError`; a raising check gives `fail` `check raised …` and the next check still runs; an invalid return gives `fail`; `only=` runs one check; flagged checks skipped without their flag; `needs_config` checks skipped with `cfg=None`; repo and tool scopes give `name:item` labels in `all_dbs()`/first-reference order; non-printable characters replaced |
| unit | `tests/unit/test_doctor_parse.py` | `version_of` on git, bd, Claude, Codex and garbage strings; `_first_program` on `ruff check . && …`, `FOO=1 pytest`, an unbalanced quote, `$(x)`; `direct_url_editable` on editable, non-editable, malformed JSON; `BD_DOLT_MIN` comparison |
| unit | `tests/unit/test_doctor_windows.py` | `windows-path` off Windows gives no line; with patched `sys.platform`/`PATH`: MSYS2 first warns, Git first is ok, Git `bin` without `usr\bin` warns, relative `PYTHONPATH` warns |
| unit | `tests/unit/test_cli_help.py` | the parser walk (Decision 6) passes; a parser with one option added without help fails and names `<subcommand>: <option>`; `orch --help` lists `plan`, `run`, `approve`, `status`, `doctor` and not `__complete`; the description and epilog are shown |
| e2e | `tests/e2e/test_preflight.py`, `test_req_gate_shell_preflight.py`, `test_req_tool_trailer_preflight.py` (existing) | unchanged and passing: preflight's lines, the `.cmd`/`.bat` warning and exit 2 word for word |
| integration | `tests/integration/test_doctor_install.py` | on a temporary `PATH`: a broken first `orch` fails and names it and the working one further down; two working `orch` scripts warn with both paths; an editable install (a fake `direct_url.json` under `lib/python3.X/site-packages/beads_orch-0.dist-info`) warns |
| integration | `tests/integration/test_doctor_checks.py` | temporary repos: missing base branch fails naming repo and branch; an unwritable root fails (skipped as root); missing `bd` fails with the hint; fake `bd` gives `Dolt-based`; a `claude` script without `auth` in `--help` warns `login status unknown`; a `codex` script whose `login status` exits 1 fails with ``run `codex login` ``; a generic tool is `not probed`; the config check fails (exit 1, not 2) for an invalid `orch.toml` |
| integration | `tests/integration/test_doctor_gate_live.py` | `--gate` with a `gate_setup` that puts a directory without `pytest` on `PATH` fails and names `pytest` and the repo; `--live` sends exactly one prompt per tool (`FAKE_LIVE_LOG` lines) and none without the flag; `--gate`/`--live` with `ORCH_AGENT_CONFIG` naming the config exit 2 |
| integration | `tests/integration/test_completion.py` | the script contains every public subcommand and not `__complete`, and has no `eval` and no `compgen -W`; `__complete questions` lists two open question ids from a prepared data directory; outside a workspace every kind prints nothing and exits 0; an id containing `$(touch x)` is printed literally and nothing is created when bash sources the script and completes (when `bash` exists); the `approve` cache is reused within 10 s and is the only file written |
| e2e | `tests/e2e/test_doctor.py` | the fixture workspace with fakes on `PATH` exits 0 and prints only `ok` lines and the summary; after removing the fake agent from `PATH` it exits 1 with `fail tool:<name>`; `--list` shows the built-in checks and a plugin check registered from a plugin file; `--only nope` exits 2 |

**Error paths:**

- `orch doctor`: exit 1 on any `fail`; exit 2 for argparse errors, an unknown `--only` name, a flagged `--only` name without its flag, and `--gate`/`--live` inside an agent run. A config that does not load is a `fail` line (exit 1), never exit 2.
- `orch completion bash`: exit 0. An unknown shell is an argparse error, exit 2.
- `orch __complete`: always exit 0 and silent on errors.
- `preflight`: unchanged, exit 2 after printing its failures.
- A plugin's invalid or duplicate registration: `ValueError` at plugin load, reported by `orch doctor`'s `config` check, and ends other commands as any plugin import error does today.

## Migration

1. Nothing to migrate. Preflight's output and exit codes stay the same, and `orch doctor`, `orch completion` and the help texts are new.
2. No `orch.toml` key and no result-file field are added or changed. Older `orch.toml` files load unchanged.
3. Plugin strategies need no change. They may set `probe_program`, `version_argv`, `login_argv`, `login_help_word` and `login_hint` to get version and login lines. Without them their tools show `not probed`.
4. Plugins may register checks with `doctor.register`. The new names are reserved for built-ins.
5. Workspaces may add `source <(orch completion bash)` to their shell profile. The `approve` cache appears in the data directory, which is already kept out of git for `state.json`.
6. Rollback: revert the change. Older versions ignore `completion-approve.json`. A plugin that calls `doctor.register` fails to import on an older version, so such plugins should guard the import.
7. Not BREAKING for `orch.toml` or result files.
