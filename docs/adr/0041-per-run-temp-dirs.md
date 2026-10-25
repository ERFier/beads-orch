# ADR-0041: A temp dir per gate and agent run, under a workspace-owned root

Status: Accepted · Date: 2026-10-25 · Ticket `beads-orch-12f6` (P1 bug) · Builds on ADR-0011 (gate script, `ORCH_GATE_STATUS`), ADR-0013 (gate reuse, REQ-46), ADR-0028 (gate data files), ADR-0007 (agent environment), ADR-0023 (`orch doctor`) · Amends REQ-27, REQ-170 (d) and REQ-172 (c) (location of orch's gate files)

## Context

On 2026-10-25 the devcontainer's `/tmp` held 464 entries, about 4.3 GB and 500,000 files; per the user it caused the container crash of the night before. Three sources:

1. **pytest basetemps of killed gates.** pytest keeps three `pytest-of-<user>/pytest-N` dirs but never removes one whose `.lock` is younger than its `LOCK_TIMEOUT` of three days. Every gate pytest that orch kills at its deadline, on a hang or a restart, and every crashed one, leaves a locked dir with one `popen-gwN` tree (git repos per test) per xdist worker: 3.2 GB and 331,000 files.
2. **The fake agent's session store.** `tests/fakes/agent` wrote one file per run into `gettempdir()/orch-fake-sessions` and nothing removed them: 818 MB, 167,000 files.
3. **orch's own gate files** (`orch-gate-changed-*`, `orch-gate-report-*`, `orch-gate-status-*`, `orch-gate-index-*`) are removed in a `finally`, but stay when orch itself is killed.

Parallel ticket runs are planned and would multiply all three. A gate or an agent is arbitrary code; orch cannot make its tools clean up, but it owns the environment they start in.

## Decision

### 1. Every gate run and every agent run gets its own temp dir, passed only through the environment

`util.make_run_temp(root, label)` creates `<root>/<label>-<16 hex>/` (mode 0700) with a child `tmp/`. The child process gets `TMPDIR`, `TEMP` and `TMP` set to that `tmp/` (`util.temp_env`), through `extra_env` only; the command text, the gate script, `gate_setup` and the argv are unchanged. `util.remove_run_temp` removes the directory in a `finally`, so also after a timeout (`sh` has already ended the process group), an interrupt or an exception. A removal error is logged (`temp dir not removed: <path>: <error>`), never raised; a read-only tree (git objects, Windows) gets one retry after giving the owner write access (links are never followed or changed).

- **Gates:** each `_gate_once` call (attempt, merge and release gates, each rerun, pipeline `command:` steps through `run_command`, the doctor's `probe_gate`) has its own `gate-*` dir. A rerun therefore gets a fresh, empty temp dir.
- **Agents:** `agents.run_agent` wraps one call in an `agent-*` dir, shared by the run and its free continuation run (ADR-0015 Decision 3) so a tool that keeps session data in its temp dir can resume. The variables are applied after the strategy's own environment, so orch's value wins. An agent's own `TEST:`-line runs inherit them.
- **Labels** are `gate`, `agent`, `files` and `index`; they are for people reading the directory, nothing depends on them.

A failing creation (for example an unwritable root) is logged and the run goes on with orch's own temp dir, as before this ADR; `orch doctor` reports the unwritable root (Decision 4). A gate must not fail because housekeeping failed.

### 2. orch's own run files live in the run's directory

`gate_files` creates one `files-*` dir and puts `orch-gate-changed-*` (`mkstemp`, 0600) and `orch-gate-report-*` (`mkdtemp`) into it; `GateFiles` gains `run_dir` and `remove_gate_files` removes the files as before (same log lines) and then the directory. `_gate_once` puts `orch-gate-status-*` into its `gate-*` dir, next to `tmp/`, not inside it. `gate_tree` puts `orch-gate-index-*` into an `index-*` dir. Names, modes, the `O_EXCL` creation, the `ORCH_GATE_*` variables and their semantics are unchanged; only the parent directory changes from the system temp dir to the run's directory. An `OSError` from `mkstemp`/`mkdtemp` behaves as before (REQ-27 (e), REQ-170 (f)).

### 3. The root is `[workspace] temp_root`, default `.orch-tmp` beside the worktree root

The new optional key `[workspace] temp_root` (relative to `[workspace] root`, like `worktree_root` and `snapshot_root`; default `.orch-tmp`) gives `Config.tmp_root = <root>/.orch-tmp`. It is a sibling of `.orch-worktrees`, not inside it: worktrees live at `<worktree_root>/<db>/<tid>` and repo names are not validated, so a directory inside the worktree root could collide with a repo named `.orch-tmp`. Nothing in orch iterates `worktree_root` or `root`. Before `Config.load` (only in tests), `gitops.run_root()` falls back to `tempfile.gettempdir()`; per-run dirs are still created and removed there, but never swept.

**Why not inside the worktree:** gate reuse (REQ-46) compares the tree id from `git add -A` on a temporary index and `gate_fingerprint([*gate_shell, gate_setup, command])`. A temp dir in the worktree would enter the tree (and a run would never match the last), and a path in the command text or in `gate_setup` would change the fingerprint every run. With the path outside the worktree and only in the environment, both stay equal across runs. The temp dir is fresh and empty for every run, so it is environment, not input, like the venv.

### 4. A sweep at `orch run` start; `orch doctor` reports

`loop.run` calls `util.sweep_run_temps(C.tmp_root)` after it holds the workspace lock, after the git excludes and before crash recovery: every entry of the root that no run of this process uses is removed (a link is removed, never followed), logged as `removed <n> stale temp dir(s) under <root>[, <m> left]`. At that point no run of this process exists, so everything there was left by a killed or crashed run. The sweep reads only `temp_root`, never the system temp dir: the test suite starts its own orch processes in parallel, each in its own workspace, and they can never touch another workspace's dirs, nor the dispatcher's. The restart of ADR-0026 Decision 7 re-executes `orch run`, which sweeps again.

The new host check `temp` of `orch doctor` (read-only) fails when the root is not writable (hint: fix the permissions or set `[workspace] temp_root`) and otherwise reports `temp root <path>: <n> entries, <x> MiB` (counting stops at 200,000 files, shown as `or more`), with a note that the entries belong to a running orch or are removed at the next start.

### 5. The test suite keeps the fake agent's sessions in its own basetemp

`tests/fakes/agent` reads its session store from `ORCH_TEST_FAKE_SESSIONS` (falling back to `gettempdir()/orch-fake-sessions`, which inside an orch run is the run's own temp dir). The session-scoped fixture `_fake_session_store` in `tests/conftest.py` points it at a `fake-sessions` dir of the session's basetemp, which pytest removes with its old runs; every orch process and fake agent the suite starts inherits it (`ORCH_TEST_*` survive `_scrub_orch_env`). `tests/integration/test_fake_agent.py` reads the same variable. The fake agent's role recognition by the first prompt line is unchanged.

## Consequences

- A killed gate's pytest basetemp, tool caches and orch's own gate files are removed with the run's directory; what a killed **orch** leaves is removed at its next start. `/tmp` no longer grows with the number of gates, independent of parallel runs.
- Gate reuse is unchanged (REQ-252 test: two runs on the same tree see different temp dirs, record equal tree ids and fingerprints, and the third run is reused).
- `secrets.RESERVED_ENV` keeps `TMPDIR`, `TEMP` and `TMP`, so no secret reference can claim them.
- Windows: `TEMP` and `TMP` are the names Windows tools read; paths come from `pathlib`, no shell is involved.
- Paths below `TMPDIR` get longer (the workspace root plus about 40 characters instead of `/tmp`). That matters for Unix socket paths (108 bytes) and Windows `MAX_PATH`; a shorter `temp_root` (an absolute path is allowed, one per workspace) is the remedy.
- Agent tools that sandbox writes outside the worktree must allow `$TMPDIR` (codex's workspace-write sandbox does by design; the bundled templates run without a sandbox, ADR-0016).
- Not covered: a process that escapes the process group and keeps writing after the kill can make the removal fail once (logged); the next start removes it. A second orch process started without the loop (for example `orch doctor --gate` with `probe_gate`) at the exact moment a loop starts can lose its directory to the sweep; the probe then fails and can be repeated (accepted).

### Requirements

| REQ | Requirement |
|---|---|
| **REQ-251** | Every gate run and agent run gets a fresh directory under `temp_root` as `TMPDIR`, `TEMP` and `TMP`, through the environment only; orch's run files go into it; it is removed after the run, also after a timeout or interrupt, and a removal error is logged, never raised. |
| **REQ-252** | The per-run directory changes neither the gate's tree id nor its fingerprint: reuse works as before. |
| **REQ-253** | `orch run` removes every entry of `temp_root` that no run of its own uses at startup, never follows a link and never reads the system temp dir; `orch doctor` reports the root's writability, entries and size and removes nothing. |
| **REQ-254** | The test suite keeps the fake agent's session store in its own basetemp. |

Amended: REQ-27 (status file: in the run's directory instead of `tempfile.gettempdir()`), REQ-170 (d) and REQ-172 (c) (changed-paths file and report dir: in the gate's `files-*` directory instead of the system temp dir). Every other rule of these requirements is unchanged.

## Rejected alternatives

- **Setting `TMPDIR` in `gate_setup`** (`export TMPDIR="$(mktemp -d)"; trap … EXIT`): changes the fingerprint of every existing record once, does not cover agents, and a killed shell runs no trap.
- **A root inside the worktree root** (`<worktree_root>/.orch-tmp`): collides with a repo of that name, see Decision 3.
- **A root in the system temp dir with a sweep there:** parallel orch processes of the test suite (and of other workspaces) would remove each other's live dirs.
- **Owner PIDs or lock files per directory** so the sweep could run while other orch processes work: more code for a case the workspace lock already covers; revisit with parallel runs in one process tree if needed.
- **Cleaning up pytest's basetemp specially** (`--basetemp`, `-p no:tmpdir`): ties orch to one test runner; the temp dir covers every tool.
