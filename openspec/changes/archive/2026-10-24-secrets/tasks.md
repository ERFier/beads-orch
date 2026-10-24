# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0035-secrets.md`, amending ADR-0004 Decision 1, with design Decisions 1–6, their rejected alternatives and the risks. Add its line to `docs/decisions.md`, mark ADR-0004 as amended by ADR-0035 in its status line, and change the "No runtime dependencies" non-negotiable in `AGENTS.md` (and the same wording in README.md and CONTRIBUTING.md, if present) to the optional-extra rule of design Decision 3.
  - Verify: the ADR names the candidate `beads-orch-1jk9`, the new keys `[notify] ntfy_token` and `[secrets] keyring_service`, the command `orch secret`, the doctor check `secrets`, the module `secrets.py` and the extra `keyring`, and says the change is not BREAKING for `orch.toml` or result files. `pytest tests/unit` still passes (doc checks).

## 2. References and resolution

- [ ] 2.1 Add `src/beads_orch/secrets.py` (standard library plus the lazy `keyring` import in `_keyring()` only): `SECRET_KEYS`, reference parsing and checking, `resolve`, `source`, `SecretError` and `child_env_drop()` (design Decisions 1–3, 5). Add `keyring = ["keyring>=25,<27"]` to `[project.optional-dependencies]` in `pyproject.toml`; `dependencies = []` stays.
  - Verify (unit, `tests/unit/test_secrets.py`, keyring faked through `sys.modules`, no real keyring): `test_req198_…` parametrized over the scenarios of "A reference resolves from the environment, then the keyring" (environment first, explicit `env`, keyring with a workspace service, empty values as missing, a changed keyring value seen on the next call). `test_req199_…` covers "An unresolved reference names where orch looked" (nothing found with every place named, a raising backend reported by type, no value in either message). `test_req200_…` covers "The keyring is an optional extra": with `keyring` made unimportable, environment resolution works and the keyring-step error names `beads-orch[keyring]`; a guard reads `pyproject.toml` and the sources and asserts `dependencies = []`, that the `keyring` extra has an upper bound, and that only `secrets.py` imports `keyring`, inside a function.
- [ ] 2.2 In `config.py`, check the `[notify]` secret keys and `[secrets]` at load with the `secrets.py` parser (design Decision 1). Loading reads no secret.
  - Verify (unit, `tests/unit/test_config.py`): `test_req196_…` parametrized over a literal, a valid reference and a reference with `env` (a fake keyring records no call during load); `test_req197_…` parametrized over a bad name, an extra table key, a bad `env`, a table on another `[notify]` key and an unknown `[secrets]` key, each error naming its `orch.toml` key.

## 3. Use and confinement

- [ ] 3.1 In `notify.py`, resolve `ntfy_url` and `ntfy_token` per send, add the bearer header, refuse a token with a space or control character, log a `SecretError` and the text as for an empty URL, and log `ntfy failed:` with the exception type and HTTP status only (design Decision 5).
  - Verify (unit, `tests/unit/test_notify.py`, `urllib.request.urlopen` patched, no network): `test_req207_…` covers "Token sent" and "Token with a line break". `test_req204_…` covers "ntfy unreachable" and `test_req206_…` covers "Unresolved at send time"; the log never contains the URL, the token or the stored value.
- [ ] 3.2 In `util.sh`, remove `secrets.child_env_drop()` from every child environment after `scrub_env`, `extra_env` and before `unset`. In `cmd_run`, log one line per unresolved reference after preflight.
  - Verify: add the scenario "Unresolved at start" to `test_req206_…` (unit, `cmd_run`'s start step with the loop patched out). Extend `test_req12_a_scrub_env_unit` in `tests/unit/test_req_agent_env.py` with the scenario "Secret variables in orch's environment" (an `ORCH_SECRET_*` variable and an explicit `env` name dropped, `HOME` kept). Extend the agent-environment test in `tests/integration/test_req_agent_env.py` so the fake agent's `env` output and a gate `TEST: env` output contain neither the names nor the values (scenario "Gate command reads the environment", `test_req205_…`). No new e2e test.

## 4. Commands and doctor

- [ ] 4.1 Add `orch secret set|check|list|rm` to `cli.py` (design Decision 4), add `secret` to `REFUSED_IN_AGENT_RUN`, and add the command to the shell completion. `set` reads with `getpass.getpass` on a terminal, else the first stdin line.
  - Verify (unit, `tests/unit/test_secret_cli.py`, `cli.main` run in-process with a fake keyring module and a temporary `orch.toml`): `test_req201_…` parametrized over "Set from stdin", "Remove a missing entry", `rm` of a stored entry, and `set` with an empty value, a bad name and a missing extra (exit 2); `test_req202_…` parametrized over "Check reports the source only", "Missing secret" and `list`; no output contains a value. Add `secret` to the agent-run refusal cases in `tests/e2e/test_req_refusal_guard.py` as one parameter (scenario "Agent asks for a secret's source"); the short-commands guard test passes unchanged.
- [ ] 4.2 Register the `host` doctor check `secrets` (design Decision 6).
  - Verify (unit, `tests/unit/test_doctor_registry.py` or a new `tests/unit/test_doctor_secrets.py`): `test_req203_…` parametrized over "Literal ntfy URL", "Unresolved reference", a resolved reference reported with its source, no references, and an agent run against the same `orch.toml` (skipped, no keyring call); no line contains a value. `orch doctor --list` lists `secrets`.

## 5. Docs

- [ ] 5.1 Update README (install with `beads-orch[keyring]`, `[notify]` with a reference, `orch secret`), `docs/architecture.md` (module map row for `secrets.py`, the dependency-direction line, the security model: secret values and child environments, the refusal guard list), `docs/extending.md` (how a later change adds a key to `SECRET_KEYS`; the refused-commands list), both templates in `src/beads_orch/templates/` (`ntfy_url` comment showing `{ secret = "ntfy-url" }`, commented `ntfy_token` and `[secrets]`), and write `changelog.d/+secrets.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment; the bundled-content and template tests (`tests/unit/test_init.py`) pass.

## 6. Integration

- [ ] 6.1 Run the merge gate command and `openspec validate secrets --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-1jk9` (done by `close-candidates`); `beads-orch-7aym` is no longer blocked by it.
- After the release, in this repo: install `beads-orch[keyring]` into orch's environment or use `ORCH_SECRET_NTFY_URL` (the devcontainer may have no keyring backend; `orch secret check ntfy-url` tells), create a NEW ntfy topic (the committed one counts as known), store it with `orch secret set ntfy-url`, and set `ntfy_url = { secret = "ntfy-url" }` in `orch.toml`. Verify with `orch --config <copy> doctor` before writing the live `orch.toml`; the `secrets` check must report `ok`. The supervisor script reads `[notify] ntfy_url` itself; switch it to `orch secret check`-compatible resolution (environment or keyring) at the same time.
- After the release, check: `orch doctor` warns for no literal secret, a notification arrives on the new topic, and no log line under `.orchestra/logs` contains the topic.
