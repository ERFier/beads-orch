# Design

## Context

- **Escalation** lives in `kinds.py`.
  - `fail` counts an attempt, and at `max_attempts` `escalate` switches the role to `escalate_to` and resets `attempts` and `review_rounds`.
  - A successful replan (`_process_meta`, kind `replan`) resets the counters again and switches back to `impl-complex`.
  - Nothing counts replans.
- **Every failure looks the same.**
  - `run_gate` returns `(False, "Acceptance gate failed …")` for any non-zero exit.
  - `run_agent` returns `ok=False` for any non-zero exit.
  - `run_agent` does not catch the `FileNotFoundError` that `subprocess.run` raises for a missing program, and `loop.run` only catches `CalledProcessError`. A missing tool therefore kills the loop and leaves the ticket `in_progress`.
- **Merging.** `do_merge` returns `(ok, why)`. `merge_or_hold` and `cmd_approve` call `reopen_after_merge_failure` for every failure, which:
  - removes `ready-to-merge`;
  - escalates `impl-*` roles to `impl-complex`;
  - stores `why` as a finding for the implementer.
- **Starting processes.** `util.sh` passes `cmd` to `subprocess.run` without a shell. On Windows, `CreateProcess` only appends `.exe`, so npm shims (`openspec.cmd`) are not found by name.
- **The loop holds state across a whole ticket.** `loop.run` loads `state.json` at the start of each pass and saves it twice (after the sync steps and after the ticket). In between, an agent may run for minutes. `cmd_approve` and `cmd_answer` load, change and save the same file, and the loop's later save overwrites their changes. This is how the archive ticket `beads-orch-7gh.33` was lost and duplicated.
- **No interrupt handling.** `loop.run` has none. Agents and gates are started in the console's process group, so Ctrl+C reaches them directly on every platform. `subprocess.run` also kills the child when the parent raises.
- **Config is loaded once.** `C.load` runs once in `cli.main`. A running loop never sees changes to `orch.toml`.

See proposal.md for the motivation.

## Goals / Non-Goals

**Goals:**
- Bounded escalation per ticket.
- No attempt, escalation or reopen caused by the environment.
- Interruptions and crashes leave no blocked tickets and no lost state.
- Everything stays stdlib-only and works on Windows, Linux and macOS.

**Non-Goals:**
- Moving state into Beads (`state-in-beads`, beads-orch-1t6).
- Separating gate setup from test selection (`gate-environment`, beads-orch-edl).
- A human-facing `orch doctor` (beads-orch-cz3). This change provides the checks it will reuse.
- Guarding ticket status against agents (`ticket-lifecycle-guard`, beads-orch-7l7).
- Making the base merge mandatory (`base-sync-enforcement`, beads-orch-52r).
- Parallel dispatch.

## Decisions

### 1. Replan counter beside the attempt counter

`tstate` gains `replans: 0`.
- `_process_meta` increments it when a replan completes.
- No other code resets it.
- `escalate` checks before switching: if the target role's `kind` is `replan` and `replans >= max_replans` (`[general] max_replans`, default 1), it calls `needs_human(…, "replan limit reached")` instead. Role and counters stay as they are.

Review-round escalation already goes through `escalate`, so it gets the same limit for free.

Alternatives considered:
- *Limit the total number of agent runs per ticket.* This mixes up cheap and expensive roles, and it would stop tickets that are legitimately long. Rejected.
- *Send a replan that created no tickets straight to a human.* That case is legitimate after an answered question (the `beads-orch-6rs.11` decision). The counter covers the loop without that special case.

### 2. One failure classifier, used by gate, agent and merge

A new module, `failures.py`, holds the classification. Every path asks it, so the rules stay in one place.

- **`classify_gate(returncode, output)`** returns `"env"` when any of these holds; otherwise `"code"`:
  - `returncode in (126, 127)`;
  - the first non-empty output line matches the shell's own error format, `^(.*/)?bash(\.exe)?: (line \d+: )?.*: (No such file or directory|command not found|Permission denied)$`;
  - the output says the command could not be started.
- **`classify_agent(exc, returncode, has_result, stderr, seconds)`** returns `"tool"` when either holds; otherwise `"agent"`:
  - `exc` is an `OSError` (the program cannot be started);
  - `returncode != 0`, no result file, `seconds < 60`, and stderr matches a usage error (`unexpected argument|unrecognized (option|argument)|unknown (option|flag)|^usage:`, case-insensitive).
- **Merge failure kinds:** `do_merge` returns `(ok, why, kind)`, where `kind` is one of:
  - `conflict` (base merge conflicts);
  - `gate`, or `env` via `classify_gate`;
  - `checkout` (the main checkout is on the wrong branch or dirty);
  - `merge` (the final merge failed).

**Treatment:**
- **`env`, `tool`:** `needs_human(db, tid, cause)`; the ticket stays as it is and the status goes back to `open`. Role, attempts and findings stay unchanged, and the run journal or history gets one line. A human fixes the environment and removes `needs-human`, and orch retries without having used an attempt.
- **`env` and `checkout` at merge:** the ticket keeps `ready-to-merge` and gets `needs-human` (both are hold labels). `orch approve` accepts a ticket that has both labels and removes `needs-human` when it succeeds.
- **`conflict`, `gate`/`code`, `merge`:** unchanged; `reopen_after_merge_failure` sends the ticket back.

When unsure, the classifier answers `code`/`agent`, which is today's behaviour. A wrong `env` answer costs a human a look; a wrong `code` answer costs only what it costs today.

Alternatives considered:
- *Run the gate's setup separately to tell setup from tests.* That needs the setup to be a separate piece of config, which is `gate-environment`'s job. Once that exists, the classifier can additionally use the setup step's exit status. The pattern rules stay as a fallback for `TEST:` lines.

### 3. Resolve program names in `util.sh`

`util.resolve(cmd)`:
- If `cmd[0]` contains no path separator, it is replaced with `shutil.which(cmd[0])`. On Windows that honours `PATHEXT`, so it finds `openspec.cmd`.
- If `which` returns `None`, it raises `FileNotFoundError(f"{cmd[0]} not found on PATH")`.

Every `sh` call goes through it, so `bd`, `git`, `bash`, agent tools and the OpenSpec commands are all covered. Running `.cmd` files through `CreateProcess` without a shell is supported by Python. orch still never uses `shell=True`.

Agent tools receive the prompt as an argument. The prompt goes to the `.cmd` only if a tool itself is a `.cmd` shim; in that case Python's batch-file argument escaping applies (3.11.9+/3.12.3+ reject unsafe arguments). The design documents this, and preflight warns when an agent tool resolves to a `.cmd`/`.bat` file.

### 4. Preflight before the loop

`preflight.check()` runs in `cmd_run` before the loop, after the instance lock (Decision 6).

- **Programs:** it collects `cmd[0]` of every tool used by a configured role, plus `bd`, `git` and `bash`, plus the first word of `openspec_archive`/`openspec_validate` for repos where those are set. Each is resolved as in Decision 3.
- **Shell working directory:** in a temporary directory, it creates the file `.orch-preflight` and runs `bash -lc 'test -f .orch-preflight'` there. This catches MSYS2-style login shells that switch to `$HOME`, without comparing paths across POSIX and Windows notations.
- **Output:** the resolved bash path goes to the log.
- **On failure:** it prints all failed checks and exits with status 2, without dispatching.

`orch approve` runs the shell check (bash and git only), because it runs the merge gate.

Not done: no `--version` calls or test prompts per tool. They differ per tool, can cost tokens, and belong to `orch doctor --live`.

### 5. Graceful shutdown with separate process groups

- **Children are isolated from the console's interrupt.** Agents and gates start in their own process group: `start_new_session=True` on POSIX, and `creationflags=CREATE_NEW_PROCESS_GROUP` on Windows. `util.sh` gets a `group=True` parameter, used by `run_agent`, `run_gate` and the archive commands. Internally it uses `Popen` plus `communicate(timeout=…)` so it can stop a whole process tree.
- **First interrupt:** `loop.run` installs a handler for `SIGINT`, and on Windows also `SIGBREAK`. It sets `stop_requested`, logs "stopping after <ticket>" (or "stopping" when idle), and the loop exits after the current ticket. An idle loop wakes from its poll sleep: `time.sleep` is replaced by an `Event.wait`.
- **Second interrupt:** the handler raises `KeyboardInterrupt` into the main thread. `run` catches it around the ticket's processing and then:
  1. stops the child's process tree: `os.killpg(pgid, SIGTERM)`, then `SIGKILL` after 5 s on POSIX; `taskkill /T /F /PID <pid>` (argument list) on Windows;
  2. sets the ticket back to `open`;
  3. leaves `attempts` unchanged;
  4. clears the running marker (Decision 7) and saves state;
  5. exits with status 130.

  The worktree is kept, and the next attempt reuses it.
- **Testing:** the tests start `orch run` in its own process group too. They send `SIGINT` on POSIX and `CTRL_BREAK_EVENT` on Windows, which reach the handler deterministically.

### 6. Instance lock

`orch run` creates `<data>/orch.lock` with `os.open(…, O_CREAT | O_EXCL)`. The file holds the PID, the host name and the start time as JSON, and is removed in a `finally` block and by an `atexit` hook.

When the file already exists:
- **same host, and the PID is not alive:** stale. orch logs a warning, replaces the file and continues. Liveness is checked with `os.kill(pid, 0)` on POSIX, and with `OpenProcess` via `ctypes` plus `GetExitCodeProcess` on Windows (still stdlib).
- **otherwise:** orch exits with status 2 and names the PID, host and start time.

The lock only guards `orch run`. Other commands stay usable while it runs; their safety comes from Decision 8.

### 7. Running marker and recovery

Before calling a kind's processor, `run` sets `s["running"] = {"db", "tid", "pid", "started"}` and saves. It clears the marker in a `finally` block and saves again.

On start, after taking the lock:
- **The marker exists and its PID is dead** (necessarily so if the lock was stale or absent): if the ticket is not closed and carries no hold label, orch sets it back to `open`, logs "recovered interrupted run: <tid>", and leaves the attempt count unchanged. Then it clears the marker.
- **Other `in_progress` tickets** with a `role:` label, no hold label, and not the marker's ticket are only listed as possibly orphaned. A human may be working on them, and agents may have claimed them (beads-orch-7l7). `orch status` shows the same list.

### 8. State saves merge instead of overwrite

`load_state()` keeps a deep copy of what it read as the *base*. `save_state(s)` then:
1. takes `<data>/state.lock`: `O_CREAT | O_EXCL`, retrying for up to 10 s, and treating a lock older than 30 s as stale;
2. reads the current file as *disk*;
3. computes per entry what this command changed since its base:
   - the dict sections `tickets`, `reviews`, `wps`, `index` and `specs`;
   - the top-level scalars and `running`;
   - `notified`, as a set union;
4. applies those changes to *disk*: added or changed entries are written, and entries removed since the base are deleted;
5. writes to `state.json.tmp`, then `os.replace`s it onto `state.json`;
6. releases the lock and makes the result the new base for later saves.

Two commands that change different tickets therefore both survive. If both change the same entry, the later save wins for that entry only. That's acceptable, because two commands rarely work on the same ticket at once, and `state-in-beads` will later replace this with atomic claims. Every existing `load_state`/`save_state` call site keeps working unchanged.

Alternatives considered:
- *Hold the state lock for a whole loop pass.* That would block `orch approve` and `orch answer` for the length of an agent run. Rejected.
- *SQLite.* It's stdlib and transactional, but it changes the storage format just before `state-in-beads` changes it again. Rejected for now.

### 9. Config reload and pending merges

`Config.load` records the file's `mtime_ns`. At the start of each loop pass, `run` compares it with the file:
- **changed:** it parses and validates into a fresh `Config`, then copies the attributes into the global `C` and logs "config reloaded".
- **parsing or validation fails:** it logs the error and keeps the previous attributes.

Plugins are not reloaded (documented); changing them needs a restart.

After the sync steps of every pass, `run` merges tickets in repos with `require_approval = false` that carry `ready-to-merge` and not `needs-human`, through `do_merge`. This covers both a config change and tickets held before the change.

## Risks / Trade-offs

- **[The classifier calls a real failure "env"]** (e.g. a test that itself prints a bash-style "No such file" line first). → Only the *first* output line and exit statuses 126/127 count; the result is `needs-human`, not silent acceptance; tests cover both directions.
- **[The classifier misses a new tool's usage-error wording.]** → Falls back to today's behaviour (counted attempt). The patterns are in one module and easy to extend; preflight catches missing programs before any ticket.
- **[`taskkill /T` or `killpg` leaves grandchildren running]** (agents that daemonise). → Documented. The agent's worktree is kept, and recovery reopens the ticket in any case.
- **[A stale-lock check is wrong on shared or network data directories]** (same PID on another host). → The host name is part of the lock; a lock from another host is never taken over automatically.
- **[Per-entry merge loses a same-entry concurrent change.]** → Accepted until `state-in-beads`; such a loss is logged when the base and disk versions of an entry both differ from each other.
- **[Reloading config mid-run changes roles or tools under a ticket.]** → Reload happens only between tickets.
- **[`.cmd` tools receive the prompt through `cmd.exe` argument rules.]** → Preflight warns. The recommended tool installs are native executables (claude, codex), and only short fixed arguments go to `openspec.cmd`.

## Migration Plan

- Existing `state.json` files load unchanged. `replans` defaults to 0 and `running` is absent.
- `max_replans` is optional; without it orch behaves as with 1. That is a behaviour change for workspaces that relied on unbounded replans, so it gets a `changed` changelog fragment.
- Workspaces that worked around npm shims with `openspec.cmd` keep working, since names with an extension resolve as before.
- Rollback: revert the change. The new state fields are ignored by older versions, and `orch.lock` and `state.lock` are plain files that can be deleted.
