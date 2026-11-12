# ADR-0035: Secret references in orch.toml and the optional keyring extra

Status: Accepted · Date: 2026-10-23 · Amends ADR-0004 Decision 1 (optional runtime extras) · Builds on ADR-0007 (refusal guard, scrubbed agent environment), ADR-0022 (the run journal holds no values), ADR-0023 (doctor check registry), ADR-0030 (short commands), ADR-0033 (format) · Amended by ADR-0067 (`[notify] events` may hold tables of event settings), ADR-0077 (argcomplete is the second optional extra, `completion`; `cli.py` is its only importing module)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0067](0067-notification-routing.md) (D1): [notify] events may hold tables of event settings; [ADR-0077](0077-completion-ids.md) (D3): argcomplete is a second optional extra, completion; [ADR-0083](0083-container-engine.md) (D1): containers.endpoint is a new secret-capable key; [ADR-0090](0090-review-requests.md) (D1): [repos.<db>.review_requests] token is a new secret-capable key.

## Context

`orch.toml` is committed in the system repo, and `[notify] ntfy_url` is the only place orch reads the ntfy topic URL from. Anyone who knows an ntfy.sh topic can read and send its notifications, so this repo's committed topic counts as known. More credentials are coming: provider tokens for review requests (`beads-orch-4tn5`), deploy commands of the change pipeline (`beads-orch-18wa`) and remote hosts (`beads-orch-4bz`). `beads-orch-7aym` (remote CI gate) is blocked by this change. On 2026-10-20 the user approved the `keyring` package and left the choice between a hard dependency and an optional extra to the design. The change takes one candidate: `beads-orch-1jk9` (`openspec/changes/secrets/proposal.md`).

Code facts this ADR fits (develop at ec1cb01):

- **Configuration.** `Config.load(self, path)` (`config.py:170`) parses `orch.toml` with `tomllib`, runs the `_check_*` functions (`:55`–`:587`), which raise `ConfigError(ValueError)` (`:51`), and keeps tables as plain dicts. `self.raw = data` holds the whole document, and `self.notify = data.get("notify", {})` (`:191`) is never checked. `reload_if_changed` (`:215`) loads a fresh `Config()`, runs `POST_LOAD_CHECKS`, and only then copies `fresh.__dict__` into `C`. A failing reload is logged as `config reload failed: <exc>` and the old config stays. `config` imports `util` (`log`), and `util` imports no `beads_orch` module.
- **Notifications.** `notify(text, title="orch")` (`notify.py:12`) emits the `notify` hook when a plugin registered one. Otherwise it reads `url = C.notify.get("ntfy_url")` (`:16`) and logs the text as a `NOTIFY` block when the URL is empty. It refuses a non-http(s) scheme (`:22`) by logging `url.split(':', 1)[0]`, which prints the whole value when it has no colon. It POSTs with `urllib.request` and logs `ntfy failed: {e}` (`:33`), and `str(e)` of a `URLError` may quote the request.
- **Child environments.** Every child process goes through `util.sh(cmd, cwd, check=True, timeout=None, extra_env=None, group=False, scrub=None, run_id=None, label="", unset=())` (`util.py:232`). It copies `os.environ`, applies `scrub_env(env, bin_dir)` (`:213`, drops `SCRUBBED_VARS` (`:16`) and the interpreter's scripts directory) for agent runs, then `extra_env`, then `unset`. The comment at `:231` says tests find `scrub=` call sites by text, so that line keeps its shape. The gate, `gate_setup`, `TEST:` lines and `command:` steps run through the gate shell in orch's environment. `agents.run_agent` sets `ORCH_AGENT_CONFIG`, `ORCH_DB` and `ORCH_TICKET` through `extra_env`.
- **Refusal guard (ADR-0007 Decision 4).** `REFUSED_IN_AGENT_RUN = frozenset({"run", "plan", "approve", "answer", "notify", "unpause", "pause"})` (`cli.py:2271`), `REFUSED_ACTIONS_IN_AGENT_RUN`, `AGENT_RUN_REFUSAL = "dispatcher commands are not available inside an agent run"` and `own_agent_workspace(path)` (`:2286`) all live in `cli`. `main` (`:2310`) refuses after `C.load`. `cmd_doctor` also uses `own_agent_workspace` for `--gate`/`--live`. `doctor` never imports `cli`.
- **Start of a run.** `cmd_run` (`cli.py:190`) only calls `loop.run(once, max_tickets)`. Preflight runs inside `loop.run` (`loop.py:837`, `preflight.check(C)` under the lock), followed by `write_agent_wrapper` and `load_plugins`.
- **Doctor.** `Check(name, scope, fn, needs_config=True, flag=None, doc="")` (`doctor.py:90`) is added with `register` (`:108`). `make_context` (`:125`) builds the `Context`, and `run` (`:170`) calls a `host` check once. Results are `Result(status ok|warn|fail, message, hint)`. `_line` cuts the message to 300 and the hint to 200 characters.
- **Dependencies.** `pyproject.toml` has `dependencies = []` and `[project.optional-dependencies]` (`:13`) with only `dev`. ADR-0004 Decision 1 says that nothing required to install or run `orch` may be added outside the standard library.
- **Existing secret guidance.** `docs/extending.md` (`:658`) tells operators to pass a secret through an environment variable of the orch process, such as `$DEPLOY_TOKEN`, into a `command:` step. Hold tickets mask secret-looking values in output tails. Neither changes here, apart from the two kinds of names Decision 5 drops.

This ADR records Decisions 1–6 of `openspec/changes/secrets/design.md`, their rejected alternatives and the risks. The delta spec `specs/secrets` only adds requirements, and `specs/agent-confinement` modifies two requirements of the living spec (secret variables in agent environments; `orch secret` refused in an agent run). The ADR also settles what the design leaves open:
- the `secrets.py` API and where the module sits in the dependency order (Decision 7);
- how a key is written and the exact error texts (Decision 8);
- how `orch secret` enumerates references and its output and exit codes (Decision 4);
- where the doctor check detects an agent run (Decision 6);
- where the start-of-run line is logged (Decision 5);
- how `notify` validates the token and what `ntfy failed:` logs (Decision 5).

**Contract changes:**

- **`orch.toml` keys**: `[notify] ntfy_url` also accepts a reference table. The new optional key `[notify] ntfy_token` takes a string or a reference. The new optional table `[secrets]` has one key, `keyring_service` (a string, default `beads-orch`).
- **New load errors**: a malformed reference, a table on any other key of `[notify]`, a non-table `[notify]` or `[secrets]`, and an unknown `[secrets]` key. An existing `orch.toml` cannot contain any of these and still work today, because `ntfy_url` is the only key orch reads from `[notify]` and `[secrets]` did not exist.
- **Command `orch secret`** with four actions: `set`, `check`, `list`, `rm`. It joins `REFUSED_IN_AGENT_RUN`, and it is not part of `orch-agent`.
- **Doctor check `secrets`** (scope `host`).
- **Module `secrets.py`.**
- **Extra `keyring = ["keyring>=25,<27"]`.**
- **New texts**: the log lines `ntfy not sent: …` and `secret '<name>' for <key> does not resolve: …`, the changed `ntfy failed: <Type>[ (HTTP <code>)]` line, and the command and doctor lines of Decisions 4 and 6.
- **Child environments** no longer carry `ORCH_SECRET_*` variables or the `env` names of references.

No new result-file field, hook event, kind, prompt placeholder or state field. Not BREAKING for `orch.toml` or result files: every existing configuration loads and behaves as before.

## Decision

### 1. A reference is a TOML table; plain strings stay values (design Decision 1)

A secret key holds either a string, which is a literal value as today, or a table:

```toml
[notify]
ntfy_url   = { secret = "ntfy-url" }
ntfy_token = { secret = "ntfy-token", env = "NTFY_TOKEN" }

[secrets]
keyring_service = "beads-orch"   # optional; the default
```

- `secret` (required) is the name. It must fully match `[a-z0-9][a-z0-9-]{0,62}`.
- `env` (optional) is an environment variable name. It must fully match `[A-Z_][A-Z0-9_]{0,127}` and must not be a reserved name (this ADR, against Decision 5's drop removing a variable orch or a child needs). The reserved names are:
  - `PATH`, `PATHEXT`, `HOME`, `USERPROFILE`, `SYSTEMROOT`, `COMSPEC`, `TEMP`, `TMP`, `TMPDIR`, `SHELL`, `USER`, `USERNAME`, `LOGNAME`, `LANG`, `TERM` and `VIRTUAL_ENV`;
  - any name that starts with `ORCH_`, `BEADS_`, `PYTHON`, `GIT_` or `LC_`, except names that start with `ORCH_SECRET_`.
- Any other key in the table, a wrong type or a bad pattern is a load error that names the `orch.toml` key.
- `secrets.SECRET_KEYS = (("notify", "ntfy_url"), ("notify", "ntfy_token"))` lists the keys that accept a reference. A table as the value of any other key in a section that has secret keys (today only `[notify]`) is a load error, because orch would otherwise use the table as a value. Other non-table keys of `[notify]` stay unchecked, as today.
- `[secrets]` accepts only `keyring_service`, a string matching the name pattern.
- A secret key's value is valid when it is absent, a string or a valid reference. Any other type is a load error.

Loading reads no secret: neither the environment value nor the keyring. `Config` keeps the reference table in `raw` and `notify`, so a dump of the config, a failing reload or `C.raw` never carries a value.

### 2. Resolution: environment, then keyring, at the moment of use (design Decision 2)

`secrets.resolve(value, key, service)` returns a string unchanged, and `""` for `None` (key absent). For a reference it tries, in this order:

1. **The environment**: the variable `env` if the reference gives one, else `ORCH_SECRET_<NAME>`, which is the name upper-cased with `-` replaced by `_` (`ntfy-url` → `ORCH_SECRET_NTFY_URL`). Only that one variable is read. A set but empty variable counts as not set.
2. **The keyring**: `keyring.get_password(service, name)`, where `service` is `[secrets] keyring_service` (default `beads-orch`). A result of `None` or `""` counts as missing.

If neither source has a value, `resolve` raises `SecretError` with the text of Decision 8. A keyring backend that raises is reported by its exception type only, because its message may quote stored data.

`secrets.source(value, key, service)` does the same lookup and returns only where the value was found (`env ORCH_SECRET_NTFY_URL`, `keyring beads-orch/ntfy-url`). It raises the same `SecretError` as `resolve`, and it never returns a value. The commands, the doctor and the start-of-run line use it.

Resolution happens at each use, never at load. orch caches no value, so a value changed in the keyring or the environment takes effect at the next use without a restart. `keyring_service` lets two workspaces on one host keep apart entries with the same name.

### 3. `keyring` is an optional extra; ADR-0035 amends ADR-0004 Decision 1 (design Decision 3)

`pyproject.toml` gains `keyring = ["keyring>=25,<27"]` under `[project.optional-dependencies]`, and `dependencies = []` stays. The comment on that line becomes `# stdlib only; optional extras: ADR-0035`.

`secrets.py` is the only module that imports `keyring`, and only inside `_keyring()`. So `import beads_orch` and every command work without it. When `keyring` is not importable:
- the keyring step is skipped;
- the error text names the extra (`keyring support not installed: pip install "beads-orch[keyring]"`);
- `orch secret set` and `orch secret rm` exit 2 with that text.

**ADR-0004 Decision 1, amended:**
- The base install still uses the standard library only, and `dependencies = []` stays.
- An optional runtime extra is allowed only when all of these hold:
  1. orch installs and runs without it;
  2. the extra has an upper version bound;
  3. exactly one module imports it, lazily inside a function;
  4. its absence gives a message that names the extra.
- `keyring` is the only such extra. Another one needs a new ADR that amends this decision, and a required runtime dependency still needs an ADR that supersedes ADR-0004.

ADR-0004 Decisions 2 and 3 (dev tooling, Go for test fakes) are unchanged. AGENTS.md (introduction and the non-negotiable) and README.md say the same.

### 4. `orch secret` commands (design Decision 4)

`orch secret <action>` is a new subcommand with `needs_config=True`. The `keyring_service` comes from the loaded `orch.toml`, and a missing or broken config exits 2 as for other commands. `secret` joins `REFUSED_IN_AGENT_RUN`. Inside an agent run against the same `orch.toml`, every action prints `orch secret: dispatcher commands are not available inside an agent run` to stderr and exits 2, before any keyring or environment read. `orch secret` is not part of `orch-agent`. Shell completion picks the command up from the parser (ADR-0023).

Each `<name>` argument is checked with `secrets.NAME_RE` first. A bad name prints `orch secret <action>: secret name must match [a-z0-9][a-z0-9-]{0,62}` to stderr and exits 2. The rejected name is not echoed, because a pasted value would otherwise be printed. Success lines go to stdout and error lines to stderr. No output ever contains a value.

| Action | Does | Output | Exit |
|---|---|---|---|
| `set <name>` | 1. Check the name. 2. `secrets.has_keyring()` must be true, else stop before reading anything. 3. Read the value: if `sys.stdin.isatty()`, use `getpass.getpass(f"value for {service}/{name}: ")`; otherwise read `sys.stdin.readline()` and remove one trailing `"\n"`, then one trailing `"\r"`. Nothing else is stripped, and EOF gives `""`. 4. Refuse `""`. 5. `secrets.store(name, value, service)`. | `stored <service>/<name>`. Errors: `orch secret set: empty value, nothing stored`; the extra text of Decision 8; `orch secret set: keyring <service>/<name> failed: <Type>` | 0; 2 on a bad name, an empty value or a missing extra; 1 on a backend error |
| `check [<name>…]` | For each name (default: the unique names of `secrets.references(C.raw)` in `SECRET_KEYS` order), print its source. A name that a key refers to uses the first such reference (so its `env`). A name no key refers to uses `Ref(name)`, that is `ORCH_SECRET_<NAME>` and the keyring. | `<name>: <source>` or `<name>: missing (<places>)`. Without arguments or references: `no secret references` | 0 when all resolve; 1 when one is missing; 2 on a bad name |
| `list` | Every reference of `orch.toml` in `SECRET_KEYS` order, one line each | `<name>  <key>  <source>` or `<name>  <key>  missing (<places>)`; `no secret references` when there are none | 0 |
| `rm <name>` | 1. Check the name. 2. `has_keyring()` must be true. 3. `secrets.remove(name, service)`. 4. If the variable the name resolves from (the first reference's `env`, else `ORCH_SECRET_<NAME>`) is set and not empty, add a note. | `removed <service>/<name>`, or `no entry <service>/<name>`. Then, when step 4 applies: `note: <VAR> is set in the environment; orch secret rm cannot remove it` (stdout) | 0 when removed; 1 when there was no entry or on a backend error (`orch secret rm: keyring <service>/<name> failed: <Type>`); 2 on a bad name or a missing extra |

`<key>` is written as in Decision 8 (`[notify] ntfy_url`), two spaces separate the `list` columns, and `<places>` is `SecretError.places`. There is no command that prints a value. `set` never takes the value from an argument, because argv is visible in the process list and the shell history. All four actions only read or change the keyring and exit; none touches Beads, git or orch's state (short-commands spec).

### 5. Values stay out of output and child processes (design Decision 5)

**Use in `notify`.** The plugin hook path is unchanged and never sees a secret. Without a hook, `notify(text, title)` runs these steps:
1. `raw_url = C.notify.get("ntfy_url")`. If it is `None` or `""`, log the text as today (the `NOTIFY` block, moved into a helper `_log_text(text, title)`) and return.
2. `url = secrets.resolve(raw_url, URL_KEY, C.keyring_service)`. A `SecretError` logs `ntfy not sent: <e>` and then `_log_text`, and returns. An empty result counts the same as step 1.
3. **Scheme check.** If `url` does not start with `https://` or `http://`, log `ntfy_url must be http(s), got <scheme>:… — not sent` only when `url` has a `:` and the part before it fully matches `[A-Za-z][A-Za-z0-9+.-]{0,15}`. Otherwise log `ntfy_url must be http(s) — not sent`. So a value without a colon is never logged (this ADR fixes today's `url.split(':', 1)[0]`). Then `_log_text` and return.
4. `token = secrets.resolve(C.notify.get("ntfy_token"), TOKEN_KEY, C.keyring_service)`. A `SecretError` logs `ntfy not sent: <e>` and `_log_text`, and returns.
5. **Token check.** A non-empty `token` is valid only when every character is in U+0021–U+007E (visible ASCII). A space, a C0 control character, DEL and every non-ASCII character, including C1 controls and Unicode line separators, make it invalid. An invalid token logs `ntfy not sent: [notify] ntfy_token is not a valid token` and `_log_text`, and returns. A valid token adds the header `Authorization: Bearer <token>`. An empty token adds no header.
6. POST as today. On an exception, log `ntfy failed: <type(e).__name__>`. When `e` is a `urllib.error.HTTPError`, add ` (HTTP <e.code>)`, for example `ntfy failed: HTTPError (HTTP 403)`. `str(e)` is never logged.

`URL_KEY = ("notify", "ntfy_url")` and `TOKEN_KEY = ("notify", "ntfy_token")` are constants in `secrets.py`. A notification is never lost silently: every path that does not send logs the text.

**Child processes.** `util.sh` imports `secrets`. After `scrub_env` and after `env.update(extra_env or {})`, and before the `unset` loop, it runs `for k in secrets.child_env_drop(env): env.pop(k, None)`. The drop set contains every key whose upper-cased name starts with `ORCH_SECRET_`, and every key whose upper-cased name equals the upper-cased `env` of a reference in the bound config (Decision 7). Upper-casing on every platform matches Windows, where variable names are case-insensitive, and drops more, never less. The drop runs after `extra_env`, so not even a caller's `extra_env` passes such a variable. A later change that must pass a secret to one step adds an explicit parameter in its own ADR. This covers agents, the gate and `gate_setup`, `TEST:` lines, `command:` steps, `bd`, `git` and tool probes. The `def sh(` line keeps its shape (`util.py:231`).

**Start of a run.** `cmd_run` only calls `loop.run`, and preflight runs inside `loop.run`. So the line goes into `loop.run`, directly after `preflight.check(C)` and before `write_agent_wrapper`:

```python
for line in secrets.unresolved(C.raw, C.keyring_service):
    log(line)
```

`secrets.unresolved` returns one line per reference that does not resolve, in `SECRET_KEYS` order: `secret '<name>' for <key> does not resolve: <places>`. An example is `secret 'ntfy-url' for [notify] ntfy_url does not resolve: env ORCH_SECRET_NTFY_URL unset; keyring beads-orch/ntfy-url empty`. The run does not stop. `unresolved` itself never raises: it calls `source` per reference and catches only `SecretError`.

**Everything else.** No value is written to state, the journal, tickets, prompts, hook arguments, notification titles or logs. Only `notify` (and a later caller that asks) holds a resolved value, in a local variable. The hold-ticket masking of secret-looking values stays as a safety net.

### 6. Doctor check `secrets` (design Decision 6)

`doctor.py` registers `Check("secrets", "host", _check_secrets, doc="secret references in orch.toml resolve; secret keys hold no literal value")` (`needs_config=True`, no flag). `_check_secrets(ctx)` runs these steps:

1. If `config.own_agent_workspace(ctx.cfg.path)` is true (Decision 7 moves the function there), return `[Result("ok", "skipped in an agent run", "")]`. Nothing else is read: no keyring, no environment value, no literal check.
2. Otherwise, for each `key` in `SECRET_KEYS` with `value = ctx.cfg.raw.get(key[0], {}).get(key[1])`:
   - **reference, resolves**: `ok`, `<key>: secret '<name>' from <source>`, hint `""`;
   - **reference, does not resolve**: `fail`, message `str(e)` (Decision 8), hint `orch secret set <name> or export <VAR>=…`, where `<VAR>` is the reference's `env`, else `ORCH_SECRET_<NAME>`;
   - **non-empty string**: `warn`, `<key> holds a literal value; use { secret = "<suggested>" }`, where `<suggested>` is the key name with `_` replaced by `-` (`ntfy-url`, `ntfy-token`), hint `orch secret set <suggested>`;
   - **absent or `""`**: no line.
3. No line at all gives `[Result("ok", "no secret references", "")]`.

The check reads the environment and the keyring through `secrets.source` only. It writes nothing and prints no value.

### 7. `secrets.py`: API and place in the dependency order (this ADR)

`secrets.py` sits at the bottom of the dependency order. It imports only the standard library (`os`, `re`, `types`, `dataclasses`, `collections.abc`), plus `keyring` inside `_keyring()`, and never a `beads_orch` module. `util` imports it (for `sh`), and so do `config` (for the checks and the binding), `notify`, `doctor`, `loop` and `cli`. So `util` stays free of `config`, and no import cycle arises.

`child_env_drop` reaches the loaded config through a provider that `config` binds once at import. `config.py` adds, after `C = Config()`:

```python
secrets.bind(lambda: C.raw if C.loaded else {})
```

The provider reads `C` at call time. So after a successful reload, `C.__dict__.update(fresh.__dict__)` makes the next `sh` call see the new references at once. A failing reload leaves the old ones in force, and a fresh `Config()` used only for checking binds nothing.

```python
Key = tuple[str, str]  # ("notify", "ntfy_url"); written as "[notify] ntfy_url"

SECRET_KEYS: tuple[Key, ...] = (("notify", "ntfy_url"), ("notify", "ntfy_token"))
URL_KEY: Key = ("notify", "ntfy_url")
TOKEN_KEY: Key = ("notify", "ntfy_token")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")  # always used with fullmatch
ENV_RE = re.compile(r"[A-Z_][A-Z0-9_]{0,127}")  # always used with fullmatch
ENV_PREFIX = "ORCH_SECRET_"
RESERVED_ENV: frozenset[str]  # Decision 1's names
RESERVED_ENV_PREFIXES = ("ORCH_", "BEADS_", "PYTHON", "GIT_", "LC_")  # ORCH_SECRET_* allowed
DEFAULT_SERVICE = "beads-orch"
EXTRA_HINT = 'keyring support not installed: pip install "beads-orch[keyring]"'


class SecretError(Exception):
    """A malformed reference, an unresolved one or a keyring failure; never holds a value.

    str(e) == text; name and places are set for "not found" only (orch secret check, list).
    """

    def __init__(self, text: str, name: str | None = None, places: str | None = None) -> None: ...


@dataclass(frozen=True)
class Ref:
    name: str  # NAME_RE
    env: str | None = None  # ENV_RE, not reserved


# "[notify] ntfy_url"
def key_text(key: Key) -> str: ...
# "ntfy-url" -> "ORCH_SECRET_NTFY_URL"
def env_name(name: str) -> str: ...
# None for None or a str; raises SecretError
def parse_ref(value: object, key: Key) -> Ref | None: ...
# Decision 1 over the whole TOML document; raises SecretError
def check_tables(data: Mapping[str, object]) -> None: ...
# [secrets] keyring_service or DEFAULT_SERVICE
def keyring_service(data: Mapping[str, object]) -> str: ...
# in SECRET_KEYS order
def references(data: Mapping[str, object]) -> list[tuple[Key, Ref]]: ...
def resolve(value: object, key: Key | None, service: str = DEFAULT_SERVICE) -> str: ...
def source(value: object, key: Key | None, service: str = DEFAULT_SERVICE) -> str: ...
# the start-of-run lines of Decision 5
def unresolved(data: Mapping[str, object], service: str) -> list[str]: ...
# _keyring() is not None
def has_keyring() -> bool: ...
# raises SecretError on a missing extra or a backend error
def store(name: str, value: str, service: str) -> None: ...
# False when there was no entry; raises SecretError like store
def remove(name: str, service: str) -> bool: ...
# the keys of env to remove; never raises
def child_env_drop(env: Mapping[str, str]) -> set[str]: ...
def bind(provider: Callable[[], Mapping[str, object]]) -> None: ...
# `import keyring`; None on ImportError
def _keyring() -> types.ModuleType | None: ...
# (value, place) or raises SecretError
def _lookup(ref: Ref, key: Key | None, service: str) -> tuple[str, str]: ...
```

Function details:

- **`parse_ref` and `check_tables`** raise `SecretError` with the texts of Decision 8. `check_tables` checks these, in order:
  1. `[notify]` and `[secrets]`, when present, are tables;
  2. every `SECRET_KEYS` entry passes `parse_ref`;
  3. no other key of a section in `{k[0] for k in SECRET_KEYS}` holds a table;
  4. `[secrets]` keys and `keyring_service`.
- **`resolve` and `source`** take a `str` or `None` as a literal: `resolve` returns it (`""` for `None`), and `source` returns `literal` or `not set`. A `dict` is parsed with `parse_ref` and looked up with `_lookup`. `key=None` is used by `orch secret check <name>` for a name no key refers to, and it leaves out the `<key>: ` prefix of the message.
- **`_lookup`** reads `os.environ.get(var)`, then calls `_keyring()` and `get_password` inside one `try`. Any exception there except `ImportError` becomes the place `keyring <service>/<name> failed: <Type>`. `ImportError` and a `None` module become `EXTRA_HINT`.
- **`store`** calls `set_password`. **`remove`** calls `get_password` first and returns `False` for `None`/`""`, then calls `delete_password`. A backend exception in either becomes `SecretError(f"keyring {service}/{name} failed: {type(e).__name__}")`. `store` and `remove` are the only writers, and only `cli` calls them.
- **`child_env_drop`** calls the provider inside `try`. A raising provider, or a malformed table, contributes no explicit names, and the `ORCH_SECRET_` prefix rule still applies.

`config.py` imports `secrets` (`from . import secrets`) and, in `Config.load` after `self.notify = …`, runs:

```python
try:
    secrets.check_tables(data)
except secrets.SecretError as e:
    raise ConfigError(str(e)) from None
self.secrets = data.get("secrets", {})
self.keyring_service = secrets.keyring_service(data)
```

`own_agent_workspace(path: Path) -> bool` moves unchanged from `cli.py` to `config.py`. `cli` imports it from there (`cli.own_agent_workspace` stays importable), and `doctor` imports it from `config`.

**Name.** The module is `beads_orch.secrets`. Inside the package it is always imported relatively (`from . import secrets`). An absolute `import secrets` anywhere, in `beads_orch` or in `keyring` and its dependencies, still gets the standard library module, because nothing runs with `src/beads_orch` on `sys.path` (`orch-agent` runs as `python -P -m beads_orch.agentcli`, ADR-0009/0010).

**Architecture table row** (added by task 5.1):

| Module | Responsibility |
|---|---|
| `secrets.py` | secret references (ADR-0035): `SECRET_KEYS`, `Ref`, `parse_ref`/`check_tables` for `orch.toml` (used by `config` at load), `resolve`/`source` (environment, then keyring, at use, never cached), `unresolved` for `orch run`'s start lines, `store`/`remove` for `orch secret`, `child_env_drop` for `util.sh` through the provider `config` binds; standard library only plus the lazy `keyring` import in `_keyring()`; imports no `beads_orch` module; used by `util`, `config`, `notify`, `doctor`, `loop` and `cli` |

The dependency-direction line gains: "`secrets` sits below `config`/`util`. It imports only the standard library, plus `keyring` lazily, and is imported by `util`, `config`, `notify`, `doctor`, `loop` and `cli`. `config` binds it to `C` once at import, so `util` never imports `config`."

### 8. Keys and error texts (this ADR)

Inside `secrets.py` and its callers, a key is the tuple `("notify", "ntfy_url")`. It is written only through `key_text` as `[notify] ntfy_url`. Texts never echo a name, `env` or value that failed its pattern, and they show the type name only for a wrong type.

| Case | Text (`str(SecretError)`; config wraps it in `ConfigError` unchanged) |
|---|---|
| wrong type | `[notify] ntfy_url must be a string or { secret = "<name>" }, got int` |
| extra table key | `[notify] ntfy_url: a secret reference takes only 'secret' and 'env', got 'value'` (the key names, sorted, `', '`-joined, cut to 100 characters) |
| missing or non-string `secret` | `[notify] ntfy_url: a secret reference needs secret = "<name>"` |
| bad name | `[notify] ntfy_url: secret name must match [a-z0-9][a-z0-9-]{0,62}` |
| bad or reserved `env` | `[notify] ntfy_token: env must match [A-Z_][A-Z0-9_]{0,127} and must not name a variable orch or its child processes use` |
| table on another key | `[notify] <other>: only ntfy_url, ntfy_token accept a secret reference` (the key is cut to 64 characters) |
| section not a table | `[notify] must be a table` / `[secrets] must be a table` |
| unknown `[secrets]` key | `[secrets] <k>: unknown key (only keyring_service)` (the key is cut to 64 characters) |
| bad `keyring_service` | `[secrets] keyring_service must match [a-z0-9][a-z0-9-]{0,62}` |
| not found | `[notify] ntfy_url: secret 'ntfy-url' not found (<places>)`; with `key=None`: `secret 'ntfy-url' not found (<places>)` |

`<places>` is joined with `; ` and has one part per source:
- environment: `env ORCH_SECRET_NTFY_URL unset`, or `env ORCH_SECRET_NTFY_URL empty`;
- keyring:
  - `keyring beads-orch/ntfy-url empty` when it gives `None` or `""`;
  - `keyring support not installed: pip install "beads-orch[keyring]"` for a missing extra;
  - `keyring beads-orch/ntfy-url failed: KeyringLocked` for a raising backend.

So the spec scenario "Nothing found" reads `[notify] ntfy_url: secret 'ntfy-url' not found (env ORCH_SECRET_NTFY_URL unset; keyring beads-orch/ntfy-url empty)`.

### Non-goals

- Encrypting values inside `orch.toml` or a file of its own.
- Passing secrets to gate commands, `command:` steps or agents. A later change may pass a named secret to one step on purpose, in its own ADR.
- Rotating or auditing this repo's committed ntfy topic. That is a Workflow follow-up.
- Secret references in plugin tables (`[plugins]`) or in any key outside `SECRET_KEYS`.
- Caching values, or reading secrets at load.

## Rejected alternatives

- **A string form `"secret:ntfy-url"`** (Decision 1). It cannot be told apart from a literal value that happens to start with `secret:`, and every reader of a string key would have to know it.
- **References on every key** (Decision 1). Most keys are not secrets, and a reference in a command string would invite passing values into shells.
- **Any `env` name allowed** (Decision 1, this ADR). `env = "PATH"` or `env = "ORCH_AGENT_CONFIG"` would make Decision 5's drop break every child process or the refusal guard.
- **Resolve at load and keep the value in `Config`** (Decision 2). A config dump, a failing reload or `C.raw` would carry the value, and a keyring change would need a restart.
- **A keyring service derived from the workspace path** (Decision 2). It moves with the checkout and is unreadable in a keyring UI.
- **`keyring` as a hard dependency** (Decision 3). On Linux it pulls in `SecretStorage`, `jeepney` and `cryptography`. On headless hosts (devcontainers, CI) there often is no keyring backend at all, and environment variables are the only working source.
- **An own keyring client per platform with the standard library** (Decision 3). It means three native APIs to maintain.
- **`orch secret get --check`** from the ticket (Decision 4). A `get` that never gets invites a later flag that prints. `check` says what it does.
- **The value as an argument of `orch secret set`** (Decision 4). argv is visible in the process list and the shell history.
- **Echo the rejected name in errors** (Decisions 4 and 8, this ADR). A value pasted as a name would be printed.
- **Drop secret variables only for agents** (Decision 5). The gate runs `TEST:` lines that agents write, so it is as exposed as an agent.
- **Drop before `extra_env`** (Decision 5, this ADR). A caller could then pass a secret into a child without a decision.
- **Log the start-of-run line in `cmd_run`** (Decision 5, this ADR). Preflight runs inside `loop.run` under the lock. A line in `cmd_run` would come before preflight, and it would also be written by a second `orch run` that then fails on the lock.
- **Token check by "control character" only** (Decision 5, this ADR). Header values are sent as Latin-1, and non-ASCII or Unicode separators either raise inside `http.client` or slip through. Visible ASCII is the exact set an access token uses.
- **`util.sh` imports `config.C`, or `secrets` reads `config.C`** (Decision 7, this ADR). Either reverses the dependency direction (`config` imports `util`). The bound provider keeps both modules below `config`.
- **Pass the tables to `child_env_drop` at every `sh` call site** (Decision 7, this ADR). There are dozens of call sites. A forgotten one would leak, and the agent-environment test finds call sites only by `scrub=`.
- **A module-level name set written by `Config.load`** (Decision 7, this ADR). A fresh `Config()` of a failing reload would overwrite the names of the config still in force.
- **Leave `own_agent_workspace` in `cli`, and give `doctor` its own copy** (Decision 6, this ADR). That makes two rules for one guard. Moving it to `config` keeps one.

## Consequences and risks

- **A keyring backend can block on an unlock prompt.** On a desktop the first lookup may ask to unlock the keyring, and `notify`, the start-of-run line or `orch doctor` would wait for it. Mitigation: environment variables come first, and the doctor check shows the source before `orch run` relies on it.
- **The keyring is per user, not per process.** Any process of the same user, an agent included, can call the keyring itself or run `python -c "import keyring; …"`. orch keeps values out of agent environments and refuses `orch secret` in agent runs, but it cannot sandbox the keyring. The docs say so (task 5.1, threat model by the security-arch ticket).
- **Removing variables from every child process** could surprise a user who exported `ORCH_SECRET_X` for a gate script or a `command:` step, or who names an operator variable such as `DEPLOY_TOKEN` as a reference's `env`. The prefix is new, so no existing workspace depends on it. `docs/extending.md`'s `$DEPLOY_TOKEN` advice stays valid for names that are neither.
- **A name used by two keys with different `env`** resolves per key. `orch secret check <name>` and `rm`'s note use the first reference.
- **The reserved `env` list is fixed in code.** A name a child needs that is not on the list (for example `SSH_AUTH_SOCK`) is still dropped when it is used as `env`. That is the operator's choice, and the doctor's `ok` line names the variable.
- **`orch doctor` in an agent run** reports `secrets` as skipped. An agent cannot learn from orch where a secret lives.
- **Mocking.** Tests fake `keyring` by a module in `sys.modules` (with `get_password`, `set_password`, `delete_password`), or make it unimportable by setting `sys.modules["keyring"] = None`. No test touches a real keyring, and none needs the extra installed.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - the reference names and `env` are checked against fixed patterns before they become an environment-variable name or a keyring argument;
  - a value never becomes an argument of a child process, because ntfy is sent from orch's own process;
  - the bearer header is restricted to visible ASCII;
  - the scheme log no longer prints a colon-less value;
  - `ntfy failed:` no longer logs `str(e)`;
  - the drop in `util.sh` covers every child, `extra_env` included.

## Implementation guidance

Work packages map to `openspec/changes/secrets/tasks.md` (2.1–5.1). These tickets are `security-sensitive`:
- 2.1: the keyring and environment reads, and the names used in them;
- 2.2: the load checks;
- 3.1: an HTTP header from a secret, and the log texts;
- 3.2: every child environment;
- 4.1: the refusal guard, keyring writes and stdin;
- 4.2: keyring reads in the doctor.

5.1 is not.

| File | Change (task) |
|---|---|
| `src/beads_orch/secrets.py` (new) | everything in Decision 7, with the texts of Decision 8 (2.1) |
| `pyproject.toml` | `keyring = ["keyring>=25,<27"]` under `[project.optional-dependencies]`; `dependencies = []` and its new comment (2.1) |
| `src/beads_orch/config.py` | `from . import secrets`; the `check_tables` call, `self.secrets` and `self.keyring_service` in `Config.load`; `secrets.bind(...)` after `C = Config()` (2.2); `own_agent_workspace` moved here (4.1) |
| `src/beads_orch/notify.py` | Decision 5's six steps, `_log_text`, the scheme log, the bearer header, `ntfy failed: <Type>[ (HTTP <code>)]` (3.1) |
| `src/beads_orch/util.py` | `from . import secrets`; the `child_env_drop` loop in `sh` after `extra_env`, before `unset`; the `def sh(` line unchanged (3.2) |
| `src/beads_orch/loop.py` | the `secrets.unresolved` lines after `preflight.check(C)` in `run` (3.2) |
| `src/beads_orch/cli.py` | `cmd_secret` and its subparser (`set`/`check`/`list`/`rm`, `name` positional, `nargs="*"` for `check`); `"secret"` in `REFUSED_IN_AGENT_RUN`; `own_agent_workspace` imported from `config` (4.1) |
| `src/beads_orch/doctor.py` | `_check_secrets` and its `register` call; `own_agent_workspace` from `config` (4.2) |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | `ntfy_url = ""` kept, with a comment showing `{ secret = "ntfy-url" }`; a commented `# ntfy_token = { secret = "ntfy-token" }`; a commented `# [secrets]` / `# keyring_service = "beads-orch"` (5.1). The empty literal gives no doctor warning |
| `tests/fakes/agent`, `tests/fakes/bd`, `tests/fakes/bd-go` | no change: no prompt, result field or `bd` call changes |
| `docs/extending.md` | (5.1) a section "Secret keys": a later change adds a key by appending `(section, key)` to `SECRET_KEYS` (the load check, `orch secret list`/`check`, the doctor check and the child-environment drop then cover it), and reads it at use with `secrets.resolve(C.raw[section].get(key), (section, key), C.keyring_service)`, never at load; plugins do not get references; `secret` added to the refused-commands list; the `$DEPLOY_TOKEN` paragraph names the two dropped kinds of names |
| `docs/architecture.md` | (5.1) the Modules row and dependency line of Decision 7; the security model: secret values, child environments, the keyring is per user; `secret` in the refusal-guard list |
| `README.md` | (5.1) install with `beads-orch[keyring]`, `[notify]` with a reference, `orch secret` |
| `docs/agents/architect.md` | (5.1) the ADR-0004 bullet gains "optional extras: ADR-0035" |
| `docs/security/threat-model.md` | the security-arch ticket |
| `changelog.d/+secrets.added.md` | (5.1) |

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_secrets.py` (new), `test_req198_…` | the scenarios of "A reference resolves from the environment, then the keyring", parametrized: environment first, explicit `env`, keyring with a workspace service, an empty variable and an empty keyring entry as missing, a changed keyring value seen on the next call (2.1) |
| unit | same file, `test_req199_…` | "Nothing found" (the exact Decision 8 text with every place), "Backend raises" (`KeyringLocked`, no `s3cr3t`), the missing-extra place; no value in any message (2.1) |
| unit | same file, `test_req200_…` | with `sys.modules["keyring"] = None`, environment resolution works and the keyring-step error names `beads-orch[keyring]`; a guard reads `pyproject.toml` and the sources and asserts `dependencies = []`, the `keyring` extra with an upper bound, and that only `secrets.py` imports `keyring`, inside a function (2.1) |
| unit | same file | `child_env_drop`: the prefix in any case, an explicit `env` from a bound provider, a raising provider (prefix rule only), a provider rebound to a new table; `parse_ref`/`check_tables` texts of Decision 8 (2.1) |
| unit | `tests/unit/test_config.py`, `test_req196_…` | a literal, a valid reference and a reference with `env` load; a fake keyring records no call during load (2.2) |
| unit | same file, `test_req197_…` | a bad name, an extra table key, a bad `env`, a reserved `env` (`PATH`, `ORCH_AGENT_CONFIG`), a table on another `[notify]` key, an unknown `[secrets]` key, each error naming its key and not echoing the bad text (2.2) |
| unit | `tests/unit/test_notify.py` (new), `test_req207_…` | "Token sent" (header `Authorization: Bearer tk_abc`), "Token with a line break", a token with a space and with `é`; `urllib.request.urlopen` patched (3.1) |
| unit | same file, `test_req204_…` | "ntfy unreachable": a `URLError` and an `HTTPError` 403 log `ntfy failed: URLError` and `ntfy failed: HTTPError (HTTP 403)` without `s3cr3t`; a colon-less resolved URL is not logged (3.1) |
| unit | same file, `test_req206_…` | "Unresolved at send time" (log names `ntfy-url` and the text); "Unresolved at start": `loop.run(once=True)` with `preflight.check` patched to a no-op and `loop.write_agent_wrapper` patched to raise a sentinel; exactly one line names `ntfy-url` and `[notify] ntfy_url` (3.1, 3.2) |
| unit | `tests/unit/test_req_agent_env.py`, `test_req12_a_scrub_env_unit` | "Secret variables in orch's environment" through `sh`'s environment: `ORCH_SECRET_NTFY_URL` and `NTFY_TOKEN` dropped, `HOME` kept, also when passed in `extra_env` (3.2) |
| integration | `tests/integration/test_req_agent_env.py`, `test_req205_…` | the fake agent's `env` output and a gate `TEST: env` output contain neither the names nor the values (3.2) |
| unit | `tests/unit/test_secret_cli.py` (new), `test_req201_…` | "Set from stdin", `\r\n` stripped, "Remove a missing entry", `rm` of a stored entry with the environment note, `set` with an empty value, a bad name and a missing extra (exit 2), a backend error (exit 1); `cli.main` in-process with a fake keyring and a temporary `orch.toml` (4.1) |
| unit | same file, `test_req202_…` | "Check reports the source only", "Missing secret", `check` of an unreferenced name, `list`, `no secret references`; no output contains a value (4.1) |
| e2e | `tests/e2e/test_req_refusal_guard.py` | one new parameter `secret` ("Agent asks for a secret's source"); the short-commands guard test passes unchanged (4.1) |
| unit | `tests/unit/test_doctor_secrets.py` (new), `test_req203_…` | "Literal ntfy URL", "Unresolved reference" (hint `orch secret set ntfy-url`), a resolved reference with its source, no references, an agent run against the same `orch.toml` (skipped, no keyring call); `orch doctor --list` lists `secrets` (4.2) |
| unit | `tests/unit/test_init.py` | the templates load, and `orch doctor` gives no `secrets` warning for them (5.1) |

**Error paths:**

- **Load:** every Decision 8 load text becomes a `ConfigError`. At start that is exit 2. On reload it is `config reload failed: …`, and the old config, with its bound references, stays.
- **`notify`:** `SecretError`, a bad scheme or a bad token log `ntfy not sent: …` (or the scheme line) and the text. A network error logs `ntfy failed: <Type>…`. None of them raises.
- **`child_env_drop`:** never raises. With a broken provider, the prefix rule alone applies.
- **`unresolved` and the doctor:** a `SecretError` becomes a line. Any other exception in the doctor check becomes its `fail` line through `doctor._call`, as for every check.
- **`orch secret`:** exit codes as in the Decision 4 table, and no traceback for a `SecretError`.

## Migration

1. **Every workspace:** nothing to migrate. Every existing `orch.toml` loads unchanged, and a literal `ntfy_url` keeps working. `orch doctor` warns about a non-empty literal `ntfy_url`. Optional: install `beads-orch[keyring]` (or export `ORCH_SECRET_NTFY_URL`), run `orch secret set ntfy-url`, and set `ntfy_url = { secret = "ntfy-url" }`. Check the result with `orch secret check` or `orch doctor`.
2. **Workspaces with an ntfy access token:** set `ntfy_token = { secret = "ntfy-token" }` and store the token the same way.
3. **Plugins:** no change. The `notify` hook gets the same `text` and `title`, and plugins cannot use references.
4. **Agents and custom prompts:** no change. Agents lose only `ORCH_SECRET_*` and the `env` names of references, which no existing workspace sets.
5. **Rollback:** an older version reads a reference table as the `ntfy_url` value and fails in `notify` (`url.startswith` on a dict), which the `except` does not cover. Before a rollback, put a literal string back.
6. **This repo:** the Workflow follow-up in `tasks.md` (a new topic, `orch secret set ntfy-url`, the reference in `orch.toml` after `orch --config <copy> doctor`, and the supervisor script switched to the same resolution).
7. Not BREAKING for `orch.toml` or result files: two optional keys (`[notify] ntfy_token`, `[secrets] keyring_service`), the reference form of `ntfy_url`, a command `orch secret`, a doctor check `secrets`, a module `secrets.py` and an optional extra `keyring`. No new result field, event, kind, placeholder or state field.
