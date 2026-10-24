# Design

## Context

- **Configuration.** `Config.load` (`config.py`) parses `orch.toml` with `tomllib`, runs `_check_*` functions that raise on bad values, and keeps tables as plain dicts (`C.notify = data.get("notify", {})`). `reload_if_changed` re-reads the file when its mtime changes; a failing reload is logged and the old config stays.
- **Notifications.** `notify.notify` hands the text to a `notify` hook if a plugin registered one. Otherwise it reads `C.notify["ntfy_url"]`, logs the text when the URL is empty, refuses a non-http(s) scheme (logging only the scheme), and POSTs with `urllib.request`. Errors are logged as `ntfy failed: <exception>`.
- **Child environments.** Every child process goes through `util.sh`. It copies `os.environ`, for agent runs applies `scrub_env` (drops `SCRUBBED_VARS` and the interpreter's scripts directory), then applies `extra_env` and `unset`. The gate, `gate_setup` and `command:` steps run through the gate shell in orch's environment (docs/architecture.md security model: "secrets go into environment variables, never into `orch.toml`").
- **Refusal guard (ADR-0007).** `cli.main` refuses `REFUSED_IN_AGENT_RUN` commands and `REFUSED_ACTIONS_IN_AGENT_RUN` actions when `ORCH_AGENT_CONFIG` names the same `orch.toml`.
- **Doctor.** Checks are registered with a name and a scope (`host`, `repo`, `tool`) and return results with `ok`/`warn`/`fail`; `orch doctor` writes nothing (short-commands spec).
- **Dependencies.** ADR-0004: `pyproject.toml` keeps `dependencies = []`; a runtime dependency needs a superseding ADR. The user approved `keyring` on 2026-10-20 and left hard dependency vs. optional extra to this design.

## Goals / Non-Goals

**Goals:**
- A workspace can keep the ntfy URL (and an ntfy token) out of `orch.toml`, in an environment variable or the system keyring.
- One mechanism that later changes (`beads-orch-4tn5`, `beads-orch-18wa`, `beads-orch-4bz`) extend by adding a key to one list.
- No value in anything orch writes or in any process it starts.
- Every existing `orch.toml` loads and behaves unchanged; `orch` installs and runs without `keyring`.

**Non-Goals:**
- Encrypting values inside `orch.toml` or a file of its own.
- Passing secrets to gate commands, `command:` steps or agents (a later change may pass a named secret to one step on purpose).
- Rotating or auditing the existing committed ntfy topic; that is a Workflow follow-up for this repo.
- Secret references in plugin tables (`[plugins]`).

## Decisions

### 1. A reference is a TOML table; plain strings stay values

A secret key holds either a string (a literal value, as today) or a table:

```toml
[notify]
ntfy_url   = { secret = "ntfy-url" }
ntfy_token = { secret = "ntfy-token", env = "NTFY_TOKEN" }
```

- `secret` (required) is the name: `[a-z0-9][a-z0-9-]{0,62}`.
- `env` (optional) is an environment variable name: `[A-Z_][A-Z0-9_]{0,127}`.
- Any other key in the table, a wrong type or a bad pattern is a load error that names the `orch.toml` key (`[notify] ntfy_url: …`).
- `secrets.SECRET_KEYS = (("notify", "ntfy_url"), ("notify", "ntfy_token"))` lists the keys that accept a reference. A table as the value of any other key of `[notify]` is a load error, because orch would otherwise use the table as a value. `[secrets]` accepts only `keyring_service`.

Rejected: a string form `"secret:ntfy-url"`. It cannot be told apart from a literal value that happens to start with `secret:`, and every reader of a string key would have to know it. Rejected: references on every key. Most keys are not secrets, and a reference in a command string would invite passing values into shells.

### 2. Resolution: environment, then keyring, at the moment of use

`secrets.resolve(value, key) -> str` returns a literal string unchanged. For a reference it tries, in this order:
1. the environment variable `env` if given, else `ORCH_SECRET_<NAME>` (name upper-cased, `-` → `_`; `ntfy-url` → `ORCH_SECRET_NTFY_URL`); a set but empty variable counts as not set;
2. the keyring: `keyring.get_password(<service>, <name>)` with `<service>` = `[secrets] keyring_service` (default `beads-orch`, same pattern as a name); an empty or `None` result counts as missing.

Otherwise it raises `SecretError` whose message names the key, the reference and the places looked at, for example `[notify] ntfy_url: secret 'ntfy-url' not found (env ORCH_SECRET_NTFY_URL unset; keyring beads-orch/ntfy-url empty)`. A keyring backend that raises is reported by its exception type only (its message may quote stored data).

`secrets.source(value, key)` does the same lookup and returns only where it was found (`env ORCH_SECRET_NTFY_URL`, `keyring beads-orch/ntfy-url`) or the error text; it never returns the value. Commands and the doctor use it.

Resolution happens at use, never at load: `Config` holds the reference table, so a config dump, a failing reload or `C.raw` never carries a value, and a value changed in the keyring takes effect without a restart. No value is cached by orch.

`[secrets] keyring_service` lets two workspaces on one host keep apart entries with the same name. Rejected: a service derived from the workspace path (moves with the checkout and is unreadable in a keyring UI).

### 3. `keyring` is an optional extra (ADR-0035 amends ADR-0004)

`pyproject.toml` gains `keyring = ["keyring>=25,<27"]` under `[project.optional-dependencies]`; `dependencies = []` stays. `secrets.py` is the only module that imports `keyring`, inside one function (`_keyring()`), so `import beads_orch` never needs it. When the import fails, the keyring step is skipped and the error text adds `keyring support not installed: pip install "beads-orch[keyring]"`. `orch secret set` and `orch secret rm` exit 2 with that text.

ADR-0035 amends ADR-0004 Decision 1: the base install still uses the standard library only; an optional runtime extra is allowed when orch installs and runs without it, the extra has an upper bound, exactly one module imports it lazily, and its absence gives a message naming the extra. `keyring` is the only such extra. AGENTS.md's non-negotiable says the same.

Rejected: a hard dependency. On Linux `keyring` pulls in `SecretStorage`, `jeepney` and `cryptography`, and on headless hosts (devcontainers, CI) there often is no keyring backend at all, where environment variables are the only working source. Rejected: an own keyring client per platform with the standard library (three native APIs to maintain).

### 4. `orch secret` commands

| Command | Does | Exit |
|---|---|---|
| `orch secret set <name>` | Reads the value with `getpass.getpass` on a terminal, else the first line of stdin without its line ending; refuses an empty value; `keyring.set_password(service, name, value)`; prints `stored <service>/<name>` | 0, 2 on a bad name, empty value or missing extra |
| `orch secret check [<name>…]` | For each name (default: every name `orch.toml` refers to) prints `<name>: <source>` or `<name>: missing (<places>)` | 0 when all resolve, 1 otherwise |
| `orch secret list` | Every reference in `orch.toml`: name, `orch.toml` key, source or `missing` | 0 |
| `orch secret rm <name>` | `keyring.delete_password`; says so when there was no entry, and names a set environment variable it cannot remove | 0, 1 when nothing was stored, 2 on a missing extra |

`check` for a name that no key refers to uses `ORCH_SECRET_<NAME>` and the keyring. There is no command that prints a value. `set` never takes the value from an argument (argv is visible in the process list and shell history).

All four only read or change the keyring and exit (short-commands spec). `secret` joins `REFUSED_IN_AGENT_RUN`: inside an agent run against the same `orch.toml`, every action refuses with the existing refusal text. `orch secret` is not part of `orch-agent`.

Rejected: `orch secret get --check` from the ticket. A `get` that never gets invites a later flag that prints; `check` says what it does.

### 5. Values stay out of output and child processes

- **Use.** `notify` resolves `ntfy_url` and `ntfy_token` per send. A `SecretError` is logged as `ntfy not sent: <message>` (the message names only the reference) and the text is logged as for an empty URL, so a notification is never lost silently. The scheme check stays and still logs only the scheme. `ntfy failed:` logs the exception type and the HTTP status code only, never `str(e)` (a `URLError` may quote the request).
- **Token.** A non-empty `ntfy_token` adds the header `Authorization: Bearer <token>`. A token with a control character or space is refused with `ntfy not sent: [notify] ntfy_token is not a valid token` (header injection).
- **Child processes.** `util.sh` removes from every child environment, after `scrub_env` and `extra_env`, every variable whose name starts with `ORCH_SECRET_` and every `env` name of a reference in the loaded config (`secrets.child_env_drop()`). This covers agents, the gate and `gate_setup`, `TEST:` lines, `command:` steps, `bd`, `git` and tool probes. Nothing orch starts needs them today; a later change that passes a secret to one step does it explicitly.
- **Start of run.** `orch run` logs one line per unresolved reference after preflight (`secret '<name>' for [notify] ntfy_url does not resolve: …`); it does not stop.
- **Everything else.** No value is written to state, the journal, tickets, prompts, hook arguments or logs; the hold-ticket masking of secret-looking values stays as a safety net.

Rejected: dropping secret variables only for agents. The gate runs `TEST:` lines that agents write, so it is as exposed as an agent.

### 6. Doctor check `secrets`

A `host` check named `secrets`:
- `ok` per reference: `<key>: secret '<name>' from <source>`;
- `fail` per reference that does not resolve, with the error text and the hint `orch secret set <name>` or `export ORCH_SECRET_<NAME>=…`;
- `warn` per secret key holding a non-empty literal string: `<key> holds a literal value; use { secret = "<name>" }`;
- `ok` `no secret references` when there are none and no literal.

It reads the keyring, writes nothing and prints no value. Inside an agent run against the same `orch.toml` it reports `skipped in an agent run` instead of reading the keyring.

## Risks / Trade-offs

- **A keyring backend can block on an unlock prompt.** On a desktop the first lookup may ask to unlock the keyring; `notify` would wait for it. Mitigation: environment variables come first, and the doctor check shows the source before `orch run` relies on it.
- **The keyring is per user, not per process.** Any process of the same user, an agent included, can call the keyring itself. orch keeps values out of agent environments and refuses `orch secret` in agent runs, but it cannot sandbox the keyring; the docs say so.
- **Removing variables from every child process** could surprise a user who exported `ORCH_SECRET_X` for a gate script. The prefix is new, so no existing workspace depends on it.

## Migration Plan

Additive. Existing `orch.toml` files load unchanged; the doctor warns about a literal `ntfy_url`. This repo's follow-up after the release: a new ntfy topic stored with `orch secret set ntfy-url` (the committed topic is treated as known), `ntfy_url = { secret = "ntfy-url" }` in `orch.toml`.

## Open Questions

None.
