# Proposal

## Why

The acceptance gate decides whether work is committed, reviewed and merged, but today it can pass or fail for reasons that have nothing to do with the ticket:

- **A ticket's `TEST:` line replaces the whole gate, including its environment setup.** Planners copy the short gate from `AGENTS.md` instead of the repo's `test_command`. All 11 tickets of `native-fake-bd` (`beads-orch-7gh.*`) and all 28 of `loop-safeguards` (`beads-orch-782.*`) got `ruff check . && ruff format --check . && pytest`. Without the venv activation `ruff` was not found (`7gh.1` failed an attempt), and without the absolute `PYTHONPATH` the merge gate imported the main checkout's code: `782.5`, `.9`, `.10` and `.20` failed on their own missing changes after approved reviews, and earlier merges of the same epic passed without testing their own code. The fix today is a sentence in this repo's role notes that every planner must follow.
- **The merge gate runs the ticket's `TEST:` line.** A line narrowed to one test file therefore also narrows the last check before code reaches the base branch.
- **The flow tests can test the wrong code.** They start `python -m beads_orch` with the temp workspace as working directory. With a relative `PYTHONPATH=src` that path does not exist there, so Python imports `beads_orch` from the gate venv's editable install, which points to the main checkout. False greens and unrelated reds follow. The workaround `PYTHONPATH="$PWD/src"` lives in this workspace's `orch.toml`; any other gate command, machine or CI run still has the bug (`beads-orch-pys`).
- **The gate shell is whatever `bash` PATH finds.** On Windows that was Git Bash, MSYS2 or the WSL launcher, each with a different home and working-directory behaviour (`beads-orch-jwp`). There is no way to name the shell.

Every later change is built and merged through this gate, so it comes first.

## What Changes

- **New optional per-repo key `gate_setup`.** orch runs it before every gate command in the same shell, so its effects (venv activation, exported variables) apply to the command. It runs before the repo's `test_command` and before a ticket's `TEST:` line. A `TEST:` line then only selects tests. Without `gate_setup` nothing changes.
- **A failing `gate_setup` is an environment failure.** It counts no attempt and labels the ticket `needs-human`, like a gate shell that cannot start today.
- **The merge gate always runs the repo's full gate**: `gate_setup` followed by `test_command`, regardless of the ticket's `TEST:` line. **BREAKING (behaviour):** a ticket with a narrowed `TEST:` line is now checked with the full suite before it merges; a repo without `test_command` keeps using the `TEST:` line at merge.
- **New optional key `[general] gate_shell`**, an argument list such as `["/usr/bin/bash", "-lc"]`. The gate command is appended as the last argument; there is still no `shell=True`. The default `["bash", "-lc"]` keeps today's behaviour. Preflight resolves and probes the configured shell instead of a bare `bash`, and logs it.
- **Planner and replanner prompts:** a `TEST:` line holds only the test selection (or the repo's gate when no `gate_setup` is set), never commands copied from `AGENTS.md` or the README; tickets that only change documents need no `TEST:` line. The repo overview in the prompt shows `gate_setup` and `test_command` separately. The fake agent follows.
- **The test suite tests the checkout it runs from.** `tests/conftest.py` puts this checkout's `src` (absolute) first on `PYTHONPATH` for every subprocess the tests start, and a test asserts that `python -m beads_orch` in a temp workspace imports from this checkout.
- **This repo's `orch.toml`** (a manual step for the user, not part of the commit): move the venv activation and `PYTHONPATH` into `gate_setup`; `test_command` keeps `ruff … && python -m pytest -q`. The bundled template gains a commented `gate_setup` and `gate_shell`, and its `arch`/`security-arch` roles keep `run_tests = false`.
- **ADR** for the two keys and for amending the rule "the gate runs via `bash -lc` and nowhere else" to "via the configured gate shell (default `bash -lc`)"; `docs/architecture.md` security model, `docs/extending.md`, `AGENTS.md` non-negotiable and changelog fragments updated.

## Capabilities

### New Capabilities
- `acceptance-gate`: how orch composes and runs the gate: which command runs per attempt and at merge, the setup part, the shell it runs in, and what a `TEST:` line means.

### Modified Capabilities
- `environment-failures`: preflight checks the configured gate shell instead of a bare `bash`; a failing `gate_setup` is an environment failure of the gate.
- `test-harness`: the suite's subprocesses import `beads_orch` from the checkout under test, whatever the gate command or an installed package says.

## Impact

- Code: `gitops.test_cmd`, `gitops.run_gate`, `gitops.do_merge`, `failures.classify_gate`, `preflight.py`, `config.py` (two new optional keys), `agents.repos_overview`.
- Prompts: `planner.md`, `replanner.md`, `spec-delta.md` if it repeats the ticket format; `tests/fakes/agent`.
- Tests: `tests/conftest.py` (`PYTHONPATH` for subprocesses), new gate tests, flow tests for setup failure and the merge gate.
- Config contract: two new optional keys, default behaviour unchanged except the merge gate (see BREAKING). Migration note for workspaces that put setup into `test_command` or `TEST:` lines: nothing breaks, the setup just runs twice until they move it.
- Docs: ADR-0011, `docs/architecture.md`, `docs/extending.md`, `docs/agents/architect.md` (the role note about copying `test_command` verbatim shrinks), `AGENTS.md`, template `orch.toml`. The README's security section (`beads-orch-ewk`) names `bash -lc`; it gets the configured shell if it has landed by then.
- Out of scope: a fast per-attempt gate, skipping the merge gate on an unchanged tree, reviewers re-running the gate (`beads-orch-1zt`, `beads-orch-74p`); rerunning flaky tests (`beads-orch-gz4`); `orch doctor` (`beads-orch-cz3`); Windows documentation (`beads-orch-4om`).
