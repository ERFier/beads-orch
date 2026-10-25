# Proposal

## Why

- **The attempt gate skips the static checks when a ticket has a `TEST:` line.** `gitops.test_cmd` returns the `TEST:` line first. This repo's `attempt_test_command` starts with `ruff check . && ruff format --check .`, but the attempt gate uses it only for tickets without a `TEST:` line. Every ticket that orch plans has a `TEST:` line, so ruff runs for the first time at the merge gate.
- **Agents skip ruff, and each miss costs a round.** On 2026-10-23, `codex-luna` skipped ruff five times in one day (candidate `beads-orch-8kvs`):
  - `5x0p.15` (format), `tygv.6` (E501 and format) and `tygv.10` (format) were caught by the review. Each cost a review round of 2–5 min.
  - `wp60` (E501 and format) and `tygv.4` (format) were caught only by the full merge gate. Each cost a gate failure after 0 s, a send-back and a model switch.

  The two ruff commands take about 1 s. AGENTS.md (must-do 2) already tells agents to run them. orch does not check that they did.
- **The code base has no type checker.** `src/beads_orch` has 17,867 lines (`wc -l`, 2026-10-25). After a language review on 2026-10-23, the user decided that orch stays in Python and that a static type checker is the cheap answer to its growth (candidate `beads-orch-0ho0`). Today no gate finds a wrong type, a missing attribute or a call with the wrong arity before a test runs the line. The planned module split (`beads-orch-92at`) will move many names, so it should be checked by a type checker.
- **Not measured yet:**
  - the run time of the type checker on `src/beads_orch`, cold and warm;
  - how many review rounds and merge-gate send-backs the attempt checks will save.

  Neither checker is installed in the gate venv (`~/.venvs/beads-orch-gate`), and this proposal installs nothing. No requirement depends on these numbers. Task 3.3 measures the run time and records it in the ADR. The saved rounds are checked after the release (Workflow follow-up).

This change takes the candidates `beads-orch-8kvs` and `beads-orch-0ho0`.

Candidates: beads-orch-8kvs, beads-orch-0ho0

## What Changes

- **Attempt checks (opt-in per repo).** A new optional key `[repos.<db>] attempt_check_command` holds the repo's fast static checks. When it is set, every attempt gate runs it after `gate_setup` and before the attempt command, in the same gate shell process. The attempt command is the `TEST:` line, `attempt_test_command` or `test_command`. When the check fails, the attempt command does not run. orch logs, journals and shows reviewers the gate command as `<check> && <command>`, and the gate-reuse fingerprint covers that text too.
- **A failing check is named.** The failure reads `Attempt check failed (<check>). Reproduce with: <check>.`, followed by the output tail. It counts as a failed attempt gate and is not rerun with `gate_rerun`. A check that cannot run (for example, command not found) is still an environment failure, as today.
- **The merge gate, the release gate and `gate_rerun` do not change.** The merge gate of a repo runs its `test_command`, and that command already contains its checks. `orch doctor --gate` probes the new key like the other gate commands.
- **mypy as the type checker of beads-orch (dev tooling only).**
  - `mypy` goes into the `dev` extra with an upper bound. `dependencies = []` stays.
  - `[tool.mypy]` in `pyproject.toml` checks `src/beads_orch` for Python 3.11. Function bodies are checked, and a new module needs typed definitions.
  - Today's findings are fixed where they are real defects. The rest go into two baseline lists of modules in `pyproject.toml`. A unit test freezes both lists, so they can only shrink.
  - `.mypy_cache/` is ignored by git, so gate trees and gate reuse stay as they are.
- **The repo's docs name mypy next to ruff.** This covers AGENTS.md (must-do 2, quick reference), `docs/agents/implementer.md`, `CONTRIBUTING.md` and `docs/development.md`. The bundled prompts stay repo-neutral and do not change.

New `orch.toml` key: `[repos.<db>] attempt_check_command` (optional string; absent or empty = off; a non-string is rejected at load). The gate status file `ORCH_GATE_STATUS` is now also set when this key is set. No new state field, result-file field, journal field, hook event, kind, label, placeholder, CLI command or runtime dependency. New dev dependency: `mypy` (dev extra, upper bound). Not BREAKING for `orch.toml` or result files: older orch versions ignore the key.

Out of scope:
- Prefixing the merge gate, the release gate or `gate_rerun` with the attempt checks, and naming the failing part of a merge-gate command. The merge gate's `test_command` already runs ruff first. Its reason names the whole command, as before.
- Type-checking `tests/`. The ticket allows leaving them unchecked at first.
- A strict mode for whole existing modules. The baseline only shrinks. Later tickets tighten it per module, for example during `beads-orch-92at`.
- `orch init` detection of a check command, and choosing gate commands by changed paths (`beads-orch-b6fw`).
- Changing this repo's `orch.toml`. Its gate commands get mypy and the new key after the release and after mypy is installed in the gate venv (Workflow follow-up). Merging them earlier would break every gate that runs before that install.

## Capabilities

### New Capabilities

- `type-check`: beads-orch is checked by a pinned static type checker that is a dev tool only. Its baseline of exempt modules can only shrink.

### Modified Capabilities

- `acceptance-gate`: an optional per-repo attempt check runs before every attempt gate command and is named when it fails. A failing check is not rerun.

## Impact

- **Code:** `config.py` (string check of the key), `gitops.py` (the attempt check in `test_cmd`/`gate_script`/`_gate_once`/`_execute_gate`, and the failure text), `doctor.py` (`_GATE_FIELDS`). Type annotations and small fixes across `src/beads_orch` where mypy finds real defects, with no change in behaviour.
- **Tooling:** `pyproject.toml` (`dev` extra, `[tool.mypy]`, baseline overrides), `.gitignore` (`.mypy_cache/`).
- **Tests:** all offline.
  - Unit tests in `tests/unit/test_gate.py` and `tests/unit/test_config.py`.
  - A new unit test `tests/unit/test_type_check_config.py` reads `pyproject.toml`. It does not run mypy.
  - Integration tests in `tests/integration/test_req_gate_output.py`, `test_req_gate_rerun.py` and `test_doctor_gate_live.py`.
  - No new e2e test. `tests/fakes/` does not change.
- **Docs:**
  - ADR-0040 and its line in `docs/decisions.md`;
  - `docs/extending.md` (the key, `ORCH_GATE_STATUS`);
  - `docs/architecture.md` (the gate description);
  - both `orch.toml` templates (the key, commented out);
  - AGENTS.md, `docs/agents/implementer.md`, `CONTRIBUTING.md`, `docs/development.md`;
  - one `added` changelog fragment.
- **Invariants:** this change does not touch "no push", "branch moves only through `merge_into`", or "hooks never stop the loop". The attempt check comes from `orch.toml`, which is trusted config, and never from ticket text. The `TEST:` line stays the only command taken from a ticket. No new trust boundary.
