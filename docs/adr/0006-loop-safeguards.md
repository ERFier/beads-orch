# ADR-0006: Loop safeguards — bounded escalation, failure classification and dispatcher lifecycle

Status: Accepted · Date: 2026-10-07 · Builds on ADR-0001, ADR-0004

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0011](0011-gate-setup-and-gate-shell.md) (D3, D4): classifier and preflight use the configured gate_shell; setup failure is env; [ADR-0015](0015-agent-strategies-and-failure-classes.md) (D3): agent failure classes extended: protocol, unfinished, quota, network; [ADR-0018](0018-send-back-integrity.md) (D2): fourth bound max_sendbacks with a sendbacks counter; [ADR-0046](0046-parallel-dispatch.md) (D5): running marker no longer written; job records in runs; [ADR-0168](0168-legacy-dissolution.md) (D1): failures/preflight placement and dependency line replaced by layer map. Edited in place: 2026-10 os-instance-lock (D5): presence lock orch.lock replaced by an OS file lock; 2026-10 loop-safeguards task 4.5 (D5): util.sh(group=True) polls with drain threads instead of communicate.

## Context

Running `orch` on its own repo over two days (proposal.md) showed three ways the loop cannot yet be left alone:

- **Unbounded escalation.** A successful replan resets the attempt counter and nothing counts replans, so `impl-complex → replan → impl-complex` can cycle indefinitely (`beads-orch-6rs.1`: ~5 hours, 15 replans, ~45 agent runs) without ever reaching `needs_human`.
- **Environment faults counted as agent failures.** A gate that cannot start (wrong bash, `~` in MSYS2, missing `uname`, venv absent), a tool with a broken command line (`codex --full-auto`), and a command `orch` cannot find (`openspec` is `openspec.cmd` on Windows) were all counted as failed attempts and escalated, and at `orch approve` sent finished tickets back to the implementer. A missing program raised `FileNotFoundError`, which `loop.run` did not catch, killing the loop and leaving the ticket `in_progress`.
- **Interruptions and concurrency left debris.** Ctrl+C left tickets `in_progress` (blocking dependents); two `orch` processes overwrote each other's `state.json` (the archive ticket `beads-orch-7gh.33` was lost and duplicated); a running loop kept a stale `orch.toml` until restart.

The full technical design is `openspec/changes/loop-safeguards/design.md` (Decisions 1–9); the touched functions are listed in that change's proposal.md Impact. This ADR records only the durable boundaries so the work can be planned against decided module placement, contracts and data formats. It does **not** decide security requirements: the threat model and REQ-* for this change are the dependent `role:security-arch` ticket, which reviews the decisions below under the new capabilities `environment-failures` and `dispatcher-lifecycle` (and `escalation`).

The role rule "prefer a hook over a change to the loop" applies. These safeguards are lifecycle and safety — instance locking, signal handling, crash recovery, counting and classification that decide whether a ticket advances — so they cannot be a plugin hook: a hook can never stop the loop (that guarantee is a non-negotiable), and lifecycle decisions must run even when no plugin is loaded. They therefore edit the loop and its collaborators directly, which this ADR scopes and bounds.

## Decision

### 1. Two new stdlib-only modules: `failures.py` and `preflight.py`

Add two modules to `src/beads_orch/`, both standard-library only (ADR-0004; no new runtime dependency):

- **`failures.py`** — the single failure classifier (Decision 3). Low-level: it imports only the standard library and is used by `gitops` (`run_gate`, `do_merge`), `agents` (`run_agent`) and `kinds` (the work, replan and review paths). It sits beside `config`/`util` at the base of the dependency order.
- **`preflight.py`** — the start-of-run checks (Decision 4). It depends on `config` and `util` only, and is called by `cli` (`cmd_run` before the loop, and its shell check by `cmd_approve`). It sits between `config`/`util` and `cli`.

Both get a row in the `docs/architecture.md` Modules table, and the dependency-direction line is extended to place them. The direction `config`/`util` ← `beads` ← `state` ← `gitops` ← `agents` ← `kinds` ← `loop` ← `cli` is kept; neither new module introduces a back-edge.

Rejected: folding classification and preflight into the existing modules, or expressing them as a plugin hook. Classification must be callable from three modules without duplicating rules, and preflight/lifecycle must run unconditionally; a hook cannot provide either (see Context).

### 2. Bounded replans: `[general] max_replans` and a per-ticket `replans` counter

Add an optional config key `[general] max_replans` (integer, default `1`) and a per-ticket `replans` counter in `state.json` (`tstate` default `0`):

- `kinds._process_meta` increments `replans` when a replan completes; no other code resets it (it survives the attempt/review-round reset that `escalate` performs today).
- `kinds.escalate`, before switching to a target role whose `kind` is `replan`, checks `replans >= C.general.get("max_replans", 1)`. If the limit is reached it calls `needs_human(…, "replan limit reached")` and leaves role, `attempts` and `review_rounds` unchanged. Review-round escalation already routes through `escalate`, so it inherits the same bound.

This is an additive, backwards-compatible `orch.toml` contract change and an additive state field.

Amended by ADR-0018 (Decision 5, 2026-10-14): a fourth bound, `[general] max_sendbacks` (default 3) with a per-ticket `sendbacks` counter that neither `escalate` nor a replan resets, joins attempts, review rounds and replans.

Rejected (design Decision 1):
- *Cap the total number of agent runs per ticket.* Mixes cheap and expensive roles and would stop tickets that are legitimately long.
- *Send a replan that created no tickets straight to a human.* That case is legitimate after an answered question (the `beads-orch-6rs.11` decision); the counter bounds the loop without the special case.

### 3. One failure classifier in `failures.py`, used by gate, agent and merge

All three failure paths ask one module so the rules stay in one place. Signatures (stdlib typing):

- `classify_gate(returncode: int, output: str) -> str` → `"env"` when the return code is `126`/`127`, or the first non-empty output line matches the shell's own error format (`^(.*/)?bash(\.exe)?: (line \d+: )?.*: (No such file or directory|command not found|Permission denied)$`), or the output says the command could not be started; otherwise `"code"`.
- `classify_agent(exc, returncode, has_result, stderr, seconds) -> str` → `"tool"` when `exc` is an `OSError` (the program could not be started), or when `returncode != 0` with no result file, `seconds < 60`, and `stderr` matches a usage error (`unexpected argument|unrecognized (option|argument)|unknown (option|flag)|^usage:`, case-insensitive); otherwise `"agent"`.
- `gitops.do_merge(...)` returns `(ok: bool, why: str, kind: str)` where `kind ∈ {conflict, gate, env, checkout, merge}` (`env` via `classify_gate`).

**Treatment** (the boundary this records):
- `env`/`tool` → `needs_human(db, tid, cause)`; status returns to `open`; role, `attempts` and findings are unchanged; one line goes to the run journal/history. A human fixes the environment, removes `needs-human`, and `orch` retries without having spent an attempt. `agents.run_agent` catches `OSError` from starting a tool so a missing program no longer crashes the loop.
- `env`/`checkout` at merge → the ticket keeps `ready-to-merge` **and** gets `needs-human` (both are hold labels). `orch approve` accepts a ticket carrying both and removes `needs-human` on success.
- `conflict`/`gate`(`code`)/`merge` → unchanged: `reopen_after_merge_failure` sends the ticket back.

**Bias rule:** when unsure, the classifier answers `code`/`agent` — today's behaviour. A wrong `env` costs a human a look (not silent acceptance); a wrong `code` costs only what it costs today.

Rejected (design Decision 2): *run the gate's setup separately to tell setup from tests.* That needs setup to be its own config, which is the later `gate-environment` change (`beads-orch-edl`). Once that exists the classifier can additionally use the setup step's exit status; the pattern rules here stay as the fallback for `TEST:` lines.

### 4. Preflight in `preflight.py`, run before the loop

`preflight.check(cfg)` runs in `cmd_run` before the loop (after the instance lock, Decision 5) and resolves every program a configured role needs (agent tools, plus `bd`, `git`, `bash`, and the first word of `openspec_archive`/`openspec_validate` where set) through `util.resolve`, and checks that `bash -lc` starts in the given working directory (by creating `.orch-preflight` in a temp dir and testing for it, so MSYS2 login shells that switch to `$HOME` are caught without comparing POSIX/Windows paths). It logs the resolved bash once. On any failure it prints all failed checks and exits status `2` without dispatching. The shell check is separable and reused by `cmd_approve` (bash and git only), which runs the merge gate. Preflight warns when an agent tool resolves to a `.cmd`/`.bat` file.

Command resolution is `util.resolve(cmd)`: if `cmd[0]` has no path separator it is replaced with `shutil.which(cmd[0])` (which honours `PATHEXT` on Windows, so `openspec.cmd` resolves by bare name); if `which` returns `None` it raises `FileNotFoundError(f"{cmd[0]} not found on PATH")`. Every `util.sh` call goes through it; `orch` still never uses `shell=True`.

Not done (belongs to `orch doctor --live`, `beads-orch-cz3`): per-tool `--version` calls or test prompts.

### 5. Dispatcher lifecycle: `running` marker, `orch.lock`, `state.lock`

New data-directory files and one new top-level state field, all additive:

- **`<data>/orch.lock`** — the instance lock, created by `orch run` with `os.open(…, O_CREAT | O_EXCL)`, holding `{"pid", "host", "start"}` as JSON, removed in a `finally` block and by an `atexit` hook. If it already exists: same host with a dead PID → stale, warn and replace; otherwise exit `2` naming the PID, host and start time. Liveness uses `os.kill(pid, 0)` on POSIX and `OpenProcess`+`GetExitCodeProcess` via `ctypes` on Windows (still stdlib). The lock guards only `orch run`; other commands stay usable (their safety is Decision 6).

  **Amended 2026-10 by os-instance-lock** (OpenSpec change `os-instance-lock`): the `orch.lock` *presence* lock above — and its "same host, dead PID → warn and replace" stale path — are replaced by a non-blocking **OS file lock** held for the life of the run. `orch run` opens `orch.lock` and takes an exclusive advisory lock with `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)` on one byte at offset `1 << 20` on Windows, or `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)` on POSIX (both stdlib). The kernel releases the lock when the process ends — normal exit, crash, or kill — so the stale detection, the `os.kill`/`OpenProcess` PID-liveness check, the replace-on-stale path and the unbounded retry are all removed. The lock file is **not** deleted on exit: deleting a file another process may already have opened would reintroduce a race. The file still carries `{pid, host, start}`, used only to name the holder in the exit-`2` message; a leftover file that is empty, garbled or in the old format never blocks a start (it is just an unlocked file whose lock byte is free). **Assumption:** the data directory must be on a **local filesystem** — advisory file locks on network shares (NFS, SMB) are unreliable. `state.lock` (Decision 6) is unchanged by this amendment.
- **`<data>/state.lock`** — the state write lock (Decision 6): a presence lock (`O_CREAT | O_EXCL`), retried up to 10 s, treated as stale after 30 s.
- **`running` marker** — a top-level `state.json` field `{"db", "tid", "pid", "started"}` (or absent). `loop.run` sets and saves it before calling a kind's processor and clears it in a `finally`. On start, after taking the lock: if the marker's PID is dead and the ticket is neither closed nor holding a hold label, `orch` sets it back to `open`, logs "recovered interrupted run: <tid>", leaves `attempts` unchanged, then clears the marker. Other `in_progress` tickets carrying a `role:` label and no hold label are only **listed** as possibly orphaned (a human or an agent may hold them — `beads-orch-7l7`); `orch status` shows the same list.

Graceful shutdown (design Decision 5) rides on these: children start in their own process group (`start_new_session=True` on POSIX, `CREATE_NEW_PROCESS_GROUP` on Windows) via a new `util.sh(..., group=True)`; the first SIGINT/SIGBREAK sets `stop_requested` and the loop exits after the current ticket; the second raises `KeyboardInterrupt`, stops the child tree, sets the ticket `open` with `attempts` unchanged, clears the marker, saves, and exits `130`.

**Amended 2026-10 (loop-safeguards task 4.5):** the second interrupt can only "stop the child tree" if the loop is still able to run its signal handler while blocked on a child. On Windows a console-ctrl signal (`SIGINT`/`SIGBREAK`) is delivered to the Python handler only at a check point — when the interpreter runs `PyErr_CheckSignals()` — and a blocking `WaitForSingleObject` on the child (what `communicate(timeout=…)` ultimately waits on) releases the GIL and **cannot be interrupted by a console-ctrl signal**; a thread parked there never reaches a check point, so the second interrupt could not abort a running agent. Therefore `util.sh(group=True)` **no longer calls `p.communicate(timeout=…)`**. Instead it starts two daemon threads that drain the child's `stdout` and `stderr`, and polls `p.wait` in slices of **≤ 100 ms** so a check point — and thus the installed handler — runs at every slice boundary while a child runs. `TimeoutExpired` and `KeyboardInterrupt` still `_kill_tree` the whole process group/tree (`os.killpg` → `SIGKILL` after 5 s on POSIX; `taskkill /T /F /PID <pid>` as an argument list, never a shell, on Windows) and return the output captured so far. The drain-thread joins are **bounded to ≤ 5 s**, so a grandchild that daemonised out of the group and still holds an inherited pipe open cannot hang `sh()`. This helper is the central subprocess path and runs the **acceptance gate**, so the change is **security-sensitive**: it preserves REQ-9's **kill-tree** guarantee (a forced stop always takes the whole tree) and adds a **bounded-join** guarantee (the gate runner cannot be wedged open by a leaked pipe). See `docs/security/threat-model.md` (REQ-9, R-5).

### 6. State save merges per entry under a lock, written atomically

`state.load_state()` keeps a deep copy of what it read as the *base*. `state.save_state(s)` then takes `state.lock`, reads the current file as *disk*, computes per-entry what this command changed since its base (the dict sections `tickets`, `reviews`, `wps`, `index`, `specs`; the top-level scalars and `running`; `notified` as a set union), applies those changes to *disk* (added/changed entries written, entries removed since the base deleted), writes `state.json.tmp` and `os.replace`s it onto `state.json`, releases the lock, and makes the result the new base. Two commands changing different entries both survive; a same-entry concurrent change is later-write-wins **for that entry only** and is logged. Every existing `load_state`/`save_state` call site keeps working unchanged.

This is explicitly interim: `state-in-beads` (`beads-orch-1t6`) will replace this locking with atomic claims in Beads and supersede this decision.

Rejected (design Decision 8):
- *Hold the state lock for a whole loop pass.* Would block `orch approve`/`orch answer` for the length of an agent run.
- *SQLite.* Stdlib and transactional, but it changes the storage format just before `state-in-beads` changes it again.

## Rejected alternatives

Consolidated (each notes the decision it belongs to):

- **A hook instead of editing the loop** — Decision 1. A hook can never stop the loop and does not run unconditionally; lifecycle/safety cannot be a hook.
- **Total-agent-run cap instead of a replan counter** — Decision 2.
- **Route an empty replan straight to a human** — Decision 2.
- **Split the gate's setup from its tests in the classifier now** — Decision 3 (deferred to `gate-environment`).
- **Hold the state lock for a whole loop pass** — Decision 6.
- **SQLite for state** — Decision 6 (deferred; `state-in-beads` revisits the format).

## Consequences

- Two modules join the package (`failures.py`, `preflight.py`), both stdlib-only; `docs/architecture.md` gains a row each and the dependency line places them. `pyproject.toml` keeps `dependencies = []`.
- `orch.toml` gains one optional key (`[general] max_replans`); `state.json` gains `replans` and `running`; the data directory gains `orch.lock` and `state.lock`. All additive — see Migration.
- Failure handling moves from "every non-zero is an agent failure" to a three-way classification with one code home; a misclassification is bounded by the `code`/`agent` bias and surfaced by preflight before any ticket runs.
- `orch run` is single-instance per workspace, survives Ctrl+C and crashes without leaving blocked tickets, and concurrent state writers no longer clobber each other (until `state-in-beads` replaces the locking).
- **Planning follow-ups** (separate tickets; implementers name the proving test, which for loop behaviour is end-to-end in `tests/test_flow.py` with the fakes): the matching updates to `docs/extending.md`, the template `src/beads_orch/templates/orch.toml` and `tests/fakes/agent`, and the user-facing changelog fragments, are written by the group 1/2/4/5 implementation tickets, not here. Tickets that run subprocesses, change git operations, parse agent output, touch the gate or change plugin loading are marked `security-sensitive`.
- **Security scope:** this ADR records the boundaries only. The threat model and REQ-* are the dependent `role:security-arch` ticket, which reviews these decisions under `environment-failures` (classification, command resolution, preflight, merge-time treatment) and `dispatcher-lifecycle` (instance lock, shutdown, recovery, state consistency, config reload).

## Migration

All changes are backwards compatible; no `orch.toml` or result-file field is removed or repurposed.

- **State files.** Existing `state.json` loads unchanged: `replans` defaults to `0` and `running` is absent.
- **Config.** `max_replans` is optional; without it `orch` behaves as with `1`. This bounds workspaces that relied on unbounded replans, so the implementation ticket ships a `changed` changelog fragment (`changelog.d/+loop-safeguards-replans.changed.md`).
- **Command resolution.** Workspaces that worked around npm shims by configuring `openspec.cmd` keep working — a name that already carries an extension resolves as before; the bare name `openspec` now also resolves.
- **Rollback.** Revert the change. Older versions ignore the new state fields, and `orch.lock`/`state.lock` are plain files that can be deleted.
