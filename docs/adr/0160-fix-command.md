# ADR-0160: A per-repo fix command runs before orch commits the agent's work

Status: Accepted · Date: 2026-11-08 · Candidate `beads-orch-1agv2` (coverage: full) · Ticket `beads-orch-ceks5.3` · Spec `openspec/changes/fix-command` · Capability `fix-command` (ADDED REQ-684, REQ-685, REQ-686) · Builds on [ADR-0026](0026-change-pipeline.md) Decision 5 (configured commands through the gate shell), [ADR-0038](0038-integration-conflicts.md) (resolution tickets) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

Cheap models often fail the attempt gate on formatting and lint that a formatter or an autofix would have fixed. Frontier models do too, less often (user request 2026-11-08, candidate `beads-orch-1agv2`).

Measured on 2026-11-08 from the ticket histories in `state.json` (failed attempts by cause, as reported in the candidate):

| Role | Failed attempts | Formatting only | Lint | Formatting plus another failure | Tests | Other or no change |
|---|---|---|---|---|---|---|
| `impl-simple` | 56 | 24 | 8 | 2 | 7 | 15 |
| `impl-complex` | 50 | 0 | 1 | 2 | not reported | not reported |

About 60 % of the `impl-simple` failures had a cause an autofix can remove. Attempt-gate failure rate per tool: `codex-luna` 41 of 144, `claude-haiku` 12 of 159, `claude-sonnet` (`impl-complex`) 66 of 1041.

Each such failure costs one more agent run. After the attempt limit the ticket escalates to `impl-complex`, which works against keeping cheap work on `impl-simple` (change `more-impl-simple`, candidate `beads-orch-6t7zx`).

No fixer runs today (develop `e2144751`). `kinds.process_work` commits the agent's worktree with `gitops.commit_all` right after the post-run checks:

- a tester's `defect` result is committed at once with `commit_all`, and a fix ticket is created;
- a result that is not `done` fails the attempt without a commit;
- for `done`, `decisions.check` runs, then the unresolved-merge check (REQ-97), then `commit_all` (with `allow_empty=True` when the result carries a decision);
- after the commit come the "no change after send-back" check, `ensure_base`, `checks-passed` and the attempt gate (`run_gate`), which runs `attempt_check_command` (this repo: `ruff check . && ruff format --check .`) and only reports.

`gitops._gate_once(db, path, setup, command, timeout, …)` builds the gate script (`gate_setup`, then the command) and runs it through `[general] gate_shell` (default `bash -lc`) in its own process group, with the gate environment and its own temporary directory. It returns `(rc or None on timeout, output, setup_failed, check_failed)`. `run_command` uses it for the pipeline's operator commands (ADR-0026 Decision 5), `probe_gate` for `orch doctor --gate`.

Every work ticket reaches `process_work`: implementers, testers, proposers, conflict resolution tickets (ADR-0038) and the run after a replan. The replanner runs through `_process_meta` and commits no worktree; a reviewer does not commit.

**No saving is claimed.** Fewer failed attempts, fewer escalations and a higher `impl-simple` share are a hypothesis until the Workflow follow-up measures them.

Goals: formatting and autofixable lint are fixed before the attempt gate sees the work, at the cost of one short command; a missing, broken or slow fixer never turns a good run into a failed one; a repo without the key behaves exactly as today.

Non-goals: fixing anything at the merge gate, the release gate or after a review; measuring the saving in this change; a per-role or per-ticket fix command; setting `fix_command` in this repo's `orch.toml` (the installed orch does not know the key before the release; a Workflow follow-up).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/fix-command`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/fix-command). The ids are the reserved ones.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-684 | A repo's fix command runs before the agent's commit | fix-command | ADDED |
| REQ-685 | A failing fix command never fails the run | fix-command | ADDED |
| REQ-686 | fix_command is validated, probed and registered | fix-command | ADDED |

Their index lines and mapping are in `docs/security/security-requirements.md` (class `spec`, status planned). No new risk id.

## Decision

The fix command is a **second configured command, after the pipeline commands of ADR-0026 Decision 5, that runs through the gate shell.** Its text comes only from `orch.toml`.

### Decision 1: orch runs a per-repo command before its own commit, not a git pre-commit hook

The new optional key `[repos.<db>] fix_command` (string, default `""`, class `gate` in `confkeys`, catalog key `repos.*.fix_command`) names a shell command. orch runs it itself in the ticket's worktree before `commit_all`, and `commit_all`'s `git add -A` takes its changes into the agent's commit.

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
- **A gate stage `fix` with pool admission ([ADR-0046](0046-parallel-dispatch.md)).** It would add a stage name to the pool, the journal and the backends for a command that only touches one worktree.
- **An argument list instead of the gate shell.** `test_command` and the pipeline commands are shell text in `orch.toml`, and a fixer like `ruff check --fix --exit-zero . && ruff format .` needs `&&`.

### Decision 4: A failing fix command is logged and never fails the run

When the command exits non-zero, times out, or `gate_setup` fails, orch logs `<ticket>: fix command failed (exit N)`, `(timed out)` or `(gate_setup failed)`, and appends the same text to the ticket history. It counts no attempt, sets no label, holds nothing and goes on to `commit_all` with the worktree as the command left it. The attempt gate decides, as it would without a fixer. The output is not copied into findings, because the gate's own output names what is still wrong.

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

- **No push, branch move, tag or merge** is added. The commit is still the one `commit_all` makes.
- **Hooks never stop the loop** is untouched: no hook event is added.
- **No `shell=True`; the gate shell.** The fix command runs through the configured gate shell with an argument list, like the gate and the pipeline commands of ADR-0026 Decision 5. Its text comes only from `orch.toml`, never from ticket text, a result file, memories or answers.
- **Agent output is untrusted.** The fixer runs in the worktree the agent wrote, with the agent's files (including a formatter configuration it may have changed). The attempt gate already runs the agent's code there with the same shell and environment, so no new trust boundary is added. The fixer's changes are committed and pass the attempt gate and the review like the agent's.
- **Compatibility:** `orch.toml` gains one optional key. An older orch ignores it, and a workspace without it behaves as today.
- **Layers ([ADR-0119](0119-target-architecture.md)) and dependencies ([ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md)):** no new module, import or dependency.

## Consequences and risks

- **A fixer touches files outside the agent's change.** On a base that is not formatted, the first ticket after enabling the key reformats unrelated files. The review shows them. The guide page says to run the fixer once on the base before enabling it.
- **"No change after send-back".** A fixer that reverts the agent's only change (formatting only) makes the tree equal to the sent-back tree, and the check fails the attempt as today. That is correct: the gate would fail the same way.
- **A slow or hanging fixer** holds the ticket's run up to `timeout_s`, like a gate. The guide page names the risk.
- **The saving may be smaller than the 60 % estimate.** No saving is claimed; the Workflow follow-up measures it.
- **Security:** one more caller of the gate shell, with a command from `orch.toml` only, in the place where the attempt gate already runs the agent's code. No new trust-boundary crossing, no new class of untrusted input, no `R-` id, STRIDE row or `security` REQ.

## Migration plan

None required. The key is optional and defaults to `""`, which keeps today's behaviour exactly. A workspace that wants the fixer adds, for example (for a repo whose Beads prefix is `myrepo`):

```toml
[repos.myrepo]
fix_command = "ruff check --fix --exit-zero . && ruff format ."
```

It should run that command once on its base branch first (see Consequences). No CLI command or option, state field, result-file field, hook event, notification event, Beads label, journal line type, flow node or edge, or dependency is added.

## Implementation guidance

Order (from `openspec/changes/fix-command/tasks.md`; if a named function moved on develop, the task uses the new place and says so in the PR):

1. **Config** — `src/beads_orch/confkeys.py`: catalog key `repos.*.fix_command`, type string, default `""`, class `gate`. `src/beads_orch/config.py`: `_check_gate_keys` adds `fix_command` to the string-checked keys (error names the repo and `fix_command`). `templates/orch.toml`, `templates/orch-workspace.toml`: the commented key. Unit tests: `test_req686_…` (non-string rejected, catalog default, template line).
2. **Runner** — `src/beads_orch/gitops.py`:

   ```python
   def run_fix(db: str, path: Path, ticket: str) -> None: ...
   ```

   - `command = C.repos[db].get("fix_command") or ""`; if not a non-empty string, return without starting a process.
   - `rc, _out, setup_failed, _ = _gate_once(db, path, gate_setup, command, C.general.timeout_s, ticket=ticket)` with no gate stage and no attempt check.
   - cause: `"gate_setup failed"` if `setup_failed`, `"timed out"` if `rc is None`, `f"exit {rc}"` if `rc != 0`; on a cause, `log(f"{ticket}: fix command failed ({cause})")` and append the same text to the ticket history. Never raise for a failing command; write no gate journal line, `last_gate`, fingerprint or `$GATE_RESULT`.
   - Register the feature `fix-command` (`keys=("repos.*.fix_command",)`, not default-on, `docs="docs/guide/how/fix-command.md, docs/reference/configuration.md"`, `module=__name__`).
   - Unit tests: `run_fix` without a key or with `""` starts no process (monkeypatched `_gate_once`); the feature registration.
3. **Call sites** — `src/beads_orch/kinds.py` `process_work`: `gitops.run_fix(db, path, ticket)` right before the `commit_all` of the `defect` path, and on the `done` path after the unresolved-merge check passed and right before `commit_all`. Not on `failed` or unfinished results. Integration tests (`tests/integration/`, fake agent, fake `bd`, temporary git repos, plain shell fixers such as `sed`, `touch`, `test`): `test_req684_…` (changes in the commit, `gate_setup` applies, unset or empty key, defect path, resolution ticket, failed result) and `test_req685_…` (non-zero exit, failing `gate_setup`: logged, committed, attempt gate decides, no counted attempt).
4. **Doctor** — `src/beads_orch/doctor.py`: `fix_command` in `_GATE_FIELDS`; integration test `test_req686_…` that `orch doctor --gate` covers it.
5. **Docs** — `docs/guide/how/fix-command.md` (new, within the ADR-0095 4 KB limit), a sentence in `docs/guide/how/gate.md`, `docs/extending.md`, `docs/architecture.md` (the run sequence and the security model), `docs/reference/configuration.md`, and an `added` changelog fragment.

Error paths:

- Key missing, `""` → no process; behaviour as today.
- Key not a string → config load fails naming the repo and `fix_command`.
- Non-zero exit, timeout, failing `gate_setup` → log line and history entry, then `commit_all` and the attempt gate as usual.
- `process_work` result `failed` or unfinished → `run_fix` is not called.

Tickets of steps 2 and 3 run a subprocess and touch the commit path before the gate; they are `security-sensitive`.
