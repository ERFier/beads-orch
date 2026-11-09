# Design

## Context

This design fits these code facts (develop at `e2144751`, 2026-11-08):

- **Where the agent's work is committed.** `kinds.process_work` runs the agent and handles questions, unavailable tools and environment failures. Then:
  - a tester's `defect` result is committed at once with `commit_all`, and a fix ticket is created;
  - a result that is not `done` fails the attempt without a commit;
  - for `done`, `decisions.check` runs, then the unresolved-merge check (REQ-97), then `commit_all` (with `allow_empty=True` when the result carries a decision);
  - after the commit come the "no change after send-back" check, `ensure_base`, `checks-passed` and the attempt gate (`run_gate`).
- **`commit_all(path, subject, body)`** runs `git add -A` and commits when something is staged or a merge is in progress.
- **Running a configured command like a gate.** `gitops._gate_once(db, path, setup, command, timeout, …)` builds the gate script (`gate_setup`, then the command) and runs it through `[general] gate_shell` (default `bash -lc`) in its own process group, with the gate environment and its own temporary directory. It returns `(rc or None on timeout, output, setup_failed, check_failed)`. `run_command` uses it for the pipeline's operator commands (ADR-0026 Decision 5); `probe_gate` uses it for `orch doctor --gate`.
- **Gate keys.** `config._check_gate_keys` rejects non-string `gate_setup`, `attempt_test_command`, `integration_test_command`, `attempt_check_command` and `gate_rerun`. `doctor._GATE_FIELDS` lists the commands `orch doctor --gate` probes by their first program. `confkeys` holds the catalog that `orch config show` and the configuration reference read.
- **Who reaches `process_work`.** Every work ticket: implementers, testers, proposers, and conflict resolution tickets (ADR-0038; `resolution_of` picks the merge base). A replanned ticket's next run is a work run too. The replanner runs through `_process_meta` and commits no worktree. A reviewer does not commit.

Security contracts touched: the gate shell gets one more caller with a command from `orch.toml` (see Invariants).

## Goals / Non-Goals

Goals:
- Formatting and autofixable lint in the agent's work are fixed before the attempt gate sees it, at the cost of one short command.
- A missing, broken or slow fixer never turns a good run into a failed one.
- A repo without the key behaves exactly as today.

Non-goals:
- Fixing anything at the merge gate, the release gate or after a review.
- Measuring the saving in this change (the Workflow follow-up does).
- A per-role or per-ticket fix command.

## Decisions

### Decision 1: orch runs a per-repo command before its own commit, not a git pre-commit hook

The key `[repos.<db>] fix_command` (string, default `""`, class `gate` in `confkeys`) names a shell command. orch runs it itself in the ticket's worktree before `commit_all`, and `commit_all`'s `git add -A` takes its changes into the agent's commit.

Rejected:
- **A git pre-commit hook (the `pre-commit` tool).** orch commits itself through `commit_all`. The tool's normal behaviour is to fix the files and then fail the commit, so orch would see a failed commit. Every worktree would also need the hook installed, and human commits would change behaviour too.
- **A fix step inside the attempt gate.** The gate tests a committed tree, and reuse fingerprints that tree (REQ-46). A gate that changes files would test something other than the commit.
- **Telling the agent to run the formatter.** The prompts already say so, and the measurements are the cases where it did not.

### Decision 2: Where it runs

`gitops.run_fix(db, path, ticket)` runs the command when the repo's `fix_command` is a non-empty string, and returns without starting a process otherwise. `kinds.process_work` calls it:
- on the `defect` path, right before its `commit_all`;
- on the `done` path, after the unresolved-merge check passed and right before `commit_all`.

It runs after the unresolved-merge check so that it never rewrites a file that still has conflict markers. It does not run after a `failed` or unfinished result, because orch commits nothing then. This covers implementers, testers, proposers, resolution tickets and the run after a replan, because all of them are work tickets.

Rejected:
- **Running it after every agent run of every kind** (reviewer, replanner, ranker). They commit no worktree, so there is nothing to fix.
- **Running it after the commit and amending.** It rewrites a commit orch already made and doubles the git work.

### Decision 3: The gate shell, `gate_setup` and `[general] timeout_s`

`run_fix` calls `_gate_once(db, path, gate_setup, fix_command, timeout_s, ticket=…)` without a gate stage and without the attempt check. It therefore runs through `[general] gate_shell` after `gate_setup`, with the gate environment, the schedule profile's priority and its own temporary directory, like `run_command`. It is not a gate: it writes no gate journal line, no `last_gate`, no reuse fingerprint and no `$GATE_RESULT`.

Rejected:
- **A new key `fix_timeout_s`.** A formatter is short, and `timeout_s` already bounds every configured command. A key can follow if a measurement shows a need.
- **A gate stage `fix` with pool admission (ADR-0046).** It would add a stage name to the pool, the journal and the backends for a command that only touches one worktree.
- **An argument list instead of the gate shell.** `test_command` and the pipeline commands are shell text in `orch.toml`, and a fixer like `ruff check --fix --exit-zero . && ruff format .` needs `&&`.

### Decision 4: A failing fix command is logged and never fails the run

When the command exits non-zero, times out, or `gate_setup` fails, orch logs `<ticket>: fix command failed (exit N)`, `(timed out)` or `(gate_setup failed)`, and appends the same text to the ticket history. It counts no attempt, sets no label and goes on to `commit_all` with the worktree as the command left it. The attempt gate decides, as it would without a fixer. The output is not copied into findings, because the gate's own output names what is still wrong.

Rejected:
- **Failing the attempt on a failing fixer.** A fixer that cannot fix every finding (for example `ruff check --fix` with an unfixable rule) exits non-zero. Failing would make the fixer a second gate and cost the run it should save.
- **Restoring the worktree after a failure.** The fixer's changes and the agent's are mixed in the same files, so a restore could drop the agent's work.

### Decision 5: Validated, probed, registered

- `config._check_gate_keys` checks `fix_command` like the other gate commands: a non-string value is rejected at load, naming the repo and the key.
- `doctor._GATE_FIELDS` gets `fix_command`, so `orch doctor --gate` checks that its first program resolves after `gate_setup`.
- `gitops.py` registers the feature `fix-command` (`keys=("repos.*.fix_command",)`, not default-on, `docs="docs/guide/how/fix-command.md, docs/reference/configuration.md"`). `gitops` is already in `hooks.BUILTIN_FEATURE_MODULES`. Without the key nothing of the feature runs, so it is opt-in and doctor's coverage report does not warn about it.

Rejected:
- **Adding the key to the feature `acceptance-gate`.** The fixer is not a gate and is off by default; its own feature gives it its own guide page.

## Invariants

- **No push, branch move or merge** is added. The commit is still the one `commit_all` makes.
- **Hooks never stop the loop** is untouched: no hook event is added.
- **No `shell=True`; the gate shell.** The fix command runs through the configured gate shell with an argument list, like the gate and the pipeline commands of ADR-0026 Decision 5. Its text comes only from `orch.toml`, never from ticket text, a result file, memories or answers.
- **Agent output is untrusted.** The fixer runs in the worktree the agent wrote, with the agent's files (including a formatter configuration it may have changed). The attempt gate already runs the agent's code there with the same shell and environment, so no new trust boundary is added. The fixer's changes are committed and pass the gate and the review like the agent's.
- **Compatibility:** `orch.toml` gains one optional key. An older orch ignores it, and a workspace without it behaves as today.

## Risks / Trade-offs

- **A fixer touches files outside the agent's change.** On a base that is not formatted, the first ticket after enabling the key reformats unrelated files. The review shows them. The guide page says to run the fixer once on the base before enabling it.
- **"No change after send-back".** A fixer that reverts the agent's only change (formatting only) makes the tree equal to the sent-back tree, and the check fails the attempt as today. That is correct: the gate would fail the same way.
- **A slow or hanging fixer** holds the ticket's run up to `timeout_s`, like a gate. The guide page names the risk.
- **The saving may be smaller than the 60 % estimate.** The Workflow follow-up measures it.
