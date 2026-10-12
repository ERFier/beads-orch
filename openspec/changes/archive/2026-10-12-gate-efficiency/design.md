# Design

## Context

### How the gate runs today

- `gitops.test_cmd(i, db, merge)` picks the command:
  - At an attempt it is the ticket's `TEST:` line, else `test_command`.
  - At merge it is `test_command`, else the `TEST:` line (ADR-0011).
- `gitops.run_gate` composes `gate_setup` and the command with `gate_script` and runs it through `C.gate_shell` in the worktree. A setup failure is reported through the `ORCH_GATE_STATUS` file. It returns `(ok, why, gate_kind)`, where `gate_kind` is `env` or `code` (`failures.classify_gate`), and a timeout is `code`.
- `kinds.process_work` runs the gate after a `done` result when the role has `run_tests`. On a green gate it calls `commit_all` (`git add -A` and a commit) and then creates the review ticket. `gitops.do_merge` calls `sync_with_base`, which merges the base branch into the clean worktree, and then calls `run_gate(..., merge=True)`. Next it checks the main checkout (branch and cleanliness) and merges `--no-ff`. A checkout failure keeps `ready-to-merge`, adds `needs-human`, and `orch approve` starts again from the top.
- `kinds.process_review` renders the review prompt with `render(rc, db, refs, TICKET=…, REVIEW=…, BRANCH=…)`. Unknown `$NAMES` stay as they are, because placeholders are documented in `docs/extending.md`.

### Configuration, state and hooks

- `config.py` validates `gate_setup` (string) and `gate_shell` (non-empty list of strings) at load and on reload. Per-ticket state is a dict in `state.json` (`tstate`): `attempts`, `review_rounds`, `replans`, `history`, `findings` and `branch`. Unknown keys survive a save.
- `cli.cmd_backlog` deduplicates findings by exact title and the `backlog` label among open issues. `hooks.EVENTS` is a fixed set: `merged`, `answered`, `needs_human`, `delegated`, `notify`, `ticket_done`. `hooks.emit` catches handler errors.
- `.pytest_cache/` is git-ignored. The suite has no `[tool.pytest.ini_options]` markers and only uses `parametrize` and `skipif`. Its tests start `python -m beads_orch` through `conftest.Workspace.orch`, and `Workspace.cycle` runs `run --once` several times.
- Real `bd` has `update --append-notes`. The two fake `bd`s (Python `tests/fakes/bd`, Go `tests/fakes/bd-go`) do not support it yet.

### The prompts

- `reviewer.md` says "Run the repo's gate yourself". `security-review.md` has only the run rule "Run tests and the gate in the foreground".
- `worker.md` and `tester.md` say to run the `TEST:` line. `AGENTS.md` must-do 2 says "Pass the gate: `ruff check . && ruff format --check . && pytest`", and `docs/agents/implementer.md` and `docs/agents/reviewer.md` repeat it.

## Goals / Non-Goals

**Goals:**
- The full suite runs once per ticket in the normal case: at merge. It also runs at an attempt only for tickets without a `TEST:` line in repos without `attempt_test_command`.
- No full-suite run repeats on code that already passed it.
- One flaky failure costs a rerun of the failed tests, not an attempt, an escalation or a rework.

**Non-Goals:**
- Running tests in parallel (pytest-xdist, a new dev dependency) or speeding up single slow tests.
- Logging gate durations. That belongs to the run journal (`beads-orch-igz`).
- Making the planner write narrower `TEST:` lines.
- Quarantining flaky tests automatically. The backlog ticket is for a human or an agent to fix them.

## Decisions

### 1. Attempt gate order: `TEST:` line, `attempt_test_command`, `test_command`

`test_cmd` gets one more fallback, used only when `merge` is false: the repo's `attempt_test_command`. `config.py` validates it as a string like `gate_setup`. The merge gate is unchanged: `test_command`, else the `TEST:` line.

For this repo, `attempt_test_command` is `ruff check . && ruff format --check . && python -m pytest -q -m "not e2e"`. It applies to tickets without a `TEST:` line, which are mostly document tickets: these run the full suite per attempt today and get the same full suite again at merge.

*Alternative rejected:* a `merge_test_command` key, the name in `beads-orch-1zt`. Since 0.4.0, `test_command` already is the merge gate. A second merge key would leave `test_command` meaning "the attempt fallback" and break every workspace's reading of it.

### 2. A record of the last green gate, keyed by tree and fingerprint

`run_gate` gets the ticket's state dict and computes the tree id before it runs anything:

- It runs `git add -A` and `git write-tree` in the worktree.
- At an attempt this stages exactly what `commit_all` will commit right afterwards. At merge, after `sync_with_base`, the tree is the merge commit's tree, because the worktree is clean.

The fingerprint is the SHA-256 of the JSON list `[gate_shell…, gate_setup, command]`.

The record lives in `st["gate_ok"]` and holds:

- `tree`, `fingerprint`
- `command` (for the log and `$GATE_RESULT`)
- `commit`, filled in after `commit_all` at an attempt, or `HEAD` at merge
- `rerun` (bool)

The rules for using it:

- **Skip:** if `reuse_gate_results` is not `false` and `st["gate_ok"]` matches tree and fingerprint, `run_gate` logs `"<tid>: gate skipped, passed on <commit> with the same tree and command"` and returns `(True, "", "code")`.
- **Write:** after a green run without a rerun, it writes the record.
- **Fail:** a failed run leaves an older record in place. It cannot match the new tree anyway, unless the code was reverted to a tree that passed. In that case skipping is correct.

Why skipping is safe:

- The tree id covers every tracked and untracked, not ignored, file the gate can read in the worktree.
- The fingerprint covers what orch passes to the shell.
- What neither covers is outside the repo: the venv, installed tools, the network, and ignored files such as `.pytest_cache`. The gate already treats those as environment, and `reuse_gate_results = false` is the switch for workspaces where they change between runs.
- `state.json` is written only by orch, in `.orchestra/` of the system repo. Agents cannot write it (agent-confinement), so an agent cannot plant a record.

*Alternatives rejected:*

- Key on the commit sha. The attempt gate runs before its commit exists, and two different commits can hold the same tree. The tree is what the gate tested.
- Skip the merge gate when the base has not moved since the attempt gate. That misses the case where the attempt gate ran a narrower command.

### 3. `gate_rerun`: one rerun of a code failure, with the operator's command

`run_gate` reruns when all of these hold:

- the first run failed,
- `gate_kind` is `code` and the cause is not a timeout,
- the setup did not fail,
- `gate_rerun` is a non-empty string.

The rerun is `gate_script(gate_setup, gate_rerun)`, through the same shell, in the same worktree, with the same timeout and the same status-file handling. A setup failure in the rerun is `env`, as in the first run.

- If the rerun passes: return `(True, "", "code")` and mark the result as rerun. `process_work` and `do_merge` see "passed".
- If the rerun fails: return the first run's tail and the rerun's tail, both cut so the reason stays within today's 2500 characters.

The command is the operator's because only the operator knows the runner. The recommended value for pytest repos is:

```
ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none
```

It re-checks the linters, which are deterministic, so a lint failure fails again. It reruns only the tests the first run recorded as failed. With nothing recorded it selects nothing, and pytest exits 5, which counts as a failure. So a gate that failed in `ruff` can never pass on a rerun that runs no tests.

`docs/extending.md` documents the trap: a bare `pytest --lf` falls back to the whole suite when the first failure was not a test, and it skips the lint step.

*Alternatives rejected:*

- Rerun the identical gate command. It is runner-agnostic, but costs a full suite per failure.
- Parse failed test ids from the output. That breaks the REQ-6 rule that orch decides from the exit status and anchored first lines only.
- A boolean `gate_rerun_failed` with a built-in `--lf`. That ties orch to pytest.

### 4. Flaky passes are recorded, not hidden

After a rerun passes, orch does three things:

- **Log:** `"<tid>: gate flaky — failed, passed on rerun (<command>)"`.
- **Hook:** `emit("gate_flaky", db=…, ticket=i, command=cmd, output=tail)`. `gate_flaky` is added to `hooks.EVENTS`, and a raising handler is caught as for every event.
- **Backlog ticket:** a new helper `beads.flaky_note(db, tid, cmd, tail)` finds the one open issue titled `Flaky tests in the <db> gate` with label `backlog`, or creates it (P3, type bug, description saying how it is filled). It then appends `<date> <tid> <command>` and the tail (at most 2000 characters, in a fenced block) with `bd update --append-notes`.

The helper reuses the title-and-label lookup of `cmd_backlog`, factored into `beads.find_backlog(db, title)`. Both fakes learn `--append-notes`, which appends with a newline the way real `bd` does.

The tail is test output and therefore untrusted text. It goes only into ticket notes, as data, which is the same trust as the failure history orch already writes into tickets. It never becomes an argument or code.

A gate that passed through a rerun writes no `gate_ok` record (Decision 2), so the next gate on the same tree runs again. Flaky code does not get a free pass twice.

### 5. Reviewers get `$GATE_RESULT` and stop running the full gate

`process_review` passes `GATE_RESULT` to `render`, taken from the reviewed ticket's `st["gate_ok"]` and its new `last_gate` entry:

- `Acceptance gate: \`<command>\` passed on <short commit>.`
- `… passed on rerun after a failure (see the flaky-tests ticket).`
- `No acceptance gate ran for this ticket (role without tests or repo without a gate).`

`last_gate` is written on every gate outcome, including a pass after a rerun, so the line is right even when no `gate_ok` record exists. The values are built by orch from config and git output. Ticket text never flows into them.

In `reviewer.md`, "Run the repo's gate yourself; a red gate is a blocking finding." is replaced by: "$GATE_RESULT Do not run the full suite again. Run single tests only when you need evidence for a finding; a test you can make fail is a blocking finding." `security-review.md` gets the same sentence under its check list. First lines stay as they are.

`docs/extending.md` lists `$GATE_RESULT` among the placeholders. A custom prompt without it renders as before.

### 6. This repo's agent instructions match the gate stages

`AGENTS.md` must-do 2 becomes:

> **Pass the gate.** In a dispatcher run, run the ticket's `TEST:` line and `ruff check . && ruff format --check .`; orch runs the full suite before merging. Interactively, run the full gate `ruff check . && ruff format --check . && pytest`.

`docs/agents/implementer.md` and `docs/agents/reviewer.md` follow. `worker.md` and `tester.md` already say "run the `TEST:` line" and stay unchanged. `architect.md` keeps its run rule: architects have `run_tests = false` in the template and run no gate.

### 7. The `e2e` marker, set per module

`pyproject.toml` gets the following under `[tool.pytest.ini_options]`:

- `markers = ["e2e: starts orch against a temp workspace and runs loop passes; deselect with -m 'not e2e'"]`
- `addopts = "--strict-markers"`

Each module whose tests drive `Workspace.cycle`, call `orch run`, or start concurrent orch processes sets `pytestmark = pytest.mark.e2e` at module level, so a new test in such a module is covered without remembering the marker.

The modules are chosen by measurement, as task 1.1 describes. It ranks modules by time using `--durations=0` and keeps unit-test modules that only call `Workspace.orch("status")` or similar single commands out of the marker. A guard test asserts that `tests/test_flow.py` and `tests/test_lock.py` carry the marker.

### 8. ADR-0013

ADR-0013, "Gate stages, gate reuse and gate reruns", records:

- Decisions 1–5,
- the trust argument for skipping,
- the REQ-6 argument for the operator's rerun command,
- the rejected alternatives.

It amends ADR-0011's merge-gate decision by one sentence: the merge gate may be skipped on an identical tree and fingerprint.

## Risks / Trade-offs

- **Something outside the repo changes between two gates on the same tree.** Examples: a venv upgrade or a tool update. A skipped gate then hides a failure the new environment would show.
  → The skip is logged with the earlier commit, `reuse_gate_results = false` turns it off, and the next ticket's merge gate runs in the new environment anyway.
- **A flaky test keeps passing on rerun and nobody fixes it.**
  → Every rerun pass lands in one visible backlog ticket per repo and emits `gate_flaky`. The ticket grows with each occurrence.
- **`--lf` and the first run's cache.** If the gate shell or setup clears `.pytest_cache`, `--lfnf=none` selects nothing and the rerun fails. That is a conservative failure, never a false pass.
- **Real failures get one more run.** A failure that is real costs one rerun of the failed tests (seconds to a minute) before the attempt counts. That is cheap next to a saved attempt.
- **Reviewers see less evidence.** They no longer see a green run with their own eyes. orch's gate is the same command on the same commit, and the reviewer may still run any single test. The risk is a reviewer trusting a selection that misses a test. The merge gate catches that, as since 0.4.0.
- **Contract:** three optional keys, one placeholder and one hook event are added, and nothing is removed. The skip is a default-on behaviour change, so it gets a `changed` fragment.

## Migration Plan

1. Release with all keys unset except the default `reuse_gate_results = true`. The skip takes effect at once, and the rest changes nothing.
2. Manual step for this workspace, after release and reinstall: add `attempt_test_command` and `gate_rerun` to `[repos.beads-orch]` in `orch.toml` (values in Decisions 1 and 3).
3. Close candidates `beads-orch-1zt`, `beads-orch-74p` and `beads-orch-gz4` with a pointer to this change.

Rollback: unset the two keys and set `reuse_gate_results = false`. The state field `gate_ok` is ignored by older versions.
