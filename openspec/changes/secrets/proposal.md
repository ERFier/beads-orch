# Proposal

## Why

- **The ntfy topic URL is a secret that lives in a committed file.** Anyone who knows an ntfy.sh topic can read and send its notifications. orch reads the URL only from `orch.toml` (`[notify] ntfy_url`, `notify.notify`), and `orch.toml` is committed in the system repo (this repo: develop `9f859c0` "add ntfy endpoint", not pushed). There is no other place orch can read it from.
- **More secrets are coming.** Provider tokens for review requests (`beads-orch-4tn5`), deploy commands of the change pipeline (`beads-orch-18wa`) and remote hosts (`beads-orch-4bz`) all need credentials, and `beads-orch-7aym` (remote CI gate) is blocked by this ticket. Each would otherwise invent its own way to keep a value out of `orch.toml`.
- **The user approved the `keyring` package (2026-10-20).** It gives one API over the macOS Keychain, the Windows Credential Locker, Secret Service/KWallet and third-party backends. This changes ADR-0004 ("no runtime dependencies"), so the change needs a new ADR that amends it.
- **Environment variables already reach agents.** An agent process gets orch's environment minus `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME` and `PYTHONPATH` (`util.scrub_env`, agent-confinement spec), and the gate runs in orch's environment. A secret put into orch's environment today would reach every agent and every `TEST:` command, both of which run text that agents wrote.

No time, process-start or test-count saving is claimed.

Candidates: beads-orch-1jk9

## What Changes

- **Secret references in `orch.toml`.** A key that holds a secret may hold a table `{ secret = "<name>" }` instead of a value, optionally with `env = "<VAR>"` for an explicit environment variable. Plain strings keep working. Only the keys listed as secret keys accept a reference: `[notify] ntfy_url` and the new `[notify] ntfy_token`. A reference anywhere else, or a malformed one, is a load error that names the key.
- **Resolution order.** At the moment of use, a reference resolves from the environment (`env`, else `ORCH_SECRET_<NAME>`), then from the keyring (service `[secrets] keyring_service`, default `beads-orch`, user name = secret name). Otherwise it fails with a message that names the reference and the places looked at, never a value.
- **`keyring` is an optional extra.** `pip install "beads-orch[keyring]"` installs it; `dependencies = []` stays. Without the extra, references resolve from the environment only, and a keyring step says how to install the extra. A new ADR-0035 amends ADR-0004 to allow optional runtime extras under fixed rules.
- **`orch secret` commands, all short:**
  - `orch secret set <name>` stores a value in the keyring, read from a hidden prompt on a terminal or from the first line of stdin otherwise, never from the arguments;
  - `orch secret check [<name>…]` says for each name whether it resolves and from where, never the value, exit 1 when one does not;
  - `orch secret list` lists the names `orch.toml` refers to, with their keys and sources;
  - `orch secret rm <name>` deletes the keyring entry.
  
  Inside an agent run against the same `orch.toml`, `orch secret` refuses to act.
- **`orch doctor` gets a `secrets` check.** It reports each reference as resolved (with its source) or not, and warns when a secret key holds a literal value.
- **Values stay out of everything orch writes and starts.** No value goes into logs, the run journal, notifications' titles, state, ticket text, prompts or hook arguments. Every child process orch starts runs without the `ORCH_SECRET_*` variables and without the explicit `env` names of references.
- **ntfy can use an access token.** The new `[notify] ntfy_token` (a reference or a literal) sends `Authorization: Bearer <token>`.

New `orch.toml` keys: `[notify] ntfy_token` and `[secrets] keyring_service`. New command `orch secret`, new doctor check `secrets`, new module `secrets.py`, new extra `keyring`. Not BREAKING for `orch.toml` or result files: every existing configuration loads and behaves as before.

## Capabilities

### New Capabilities

- `secrets`: secret references in `orch.toml`, their resolution, the optional keyring extra, the `orch secret` commands, the doctor check, and keeping values out of output and child processes.

### Modified Capabilities

- `agent-confinement`: agent processes run without secret variables, and `orch secret` is refused inside an agent run.

## Impact

- **Code:**
  - `secrets.py` (new, beside `config`/`util`): reference parsing, `resolve`, the keyring import inside one function, the set of secret keys, and the names to drop from child environments.
  - `config.py`: checks references and `[secrets]` at load.
  - `notify.py`: resolves `ntfy_url` and `ntfy_token` at send time.
  - `util.py`: `sh` drops secret variables from every child environment.
  - `cli.py`: `orch secret` and its refusal in an agent run; a start-of-run log line per unresolved reference.
  - `doctor.py`: the `secrets` check.
  - `pyproject.toml`: the `keyring` extra with an upper bound.
- **Security:** values are read only in `secrets.resolve` and used only by the caller that asked; reference names are checked against a fixed pattern before they are used in an environment-variable name or a keyring call. A value never becomes an argument of a child process (ntfy is sent from orch's own process).
- **Tests:** offline. The keyring is faked by a module injected into `sys.modules`; no test touches a real keyring.
- **Docs:** ADR-0035 (amends ADR-0004), `docs/decisions.md`, AGENTS.md non-negotiable, README (install and `[notify]`), `docs/architecture.md` (module map, security model, refusal guard), `docs/extending.md` (secret keys for plugins and later steps), the `orch.toml` templates, and an `added` changelog fragment.
