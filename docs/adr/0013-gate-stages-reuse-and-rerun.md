# ADR-0013: Gate stages, gate reuse on the same tree and one gate rerun

Status: Accepted · Date: 2026-10-11 · Amends ADR-0011 Decision 4 (merge gate) by one sentence · Builds on ADR-0006 (environment failures), ADR-0007 (agent confinement), ADR-0011 (gate setup, gate shell, merge gate)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0018](0018-send-back-integrity.md) (D2, D4): unchanged tree after send-back neither gated nor reused; flaky entries name test ids; [ADR-0040](0040-type-check.md) (D1): attempt check command prefixed to every attempt gate; [ADR-0061](0061-path-gates.md) (D1): gate_rules choose the attempt command by changed paths; [ADR-0082](0082-gate-command-field.md) (D1): first attempt source is metadata `test`, not the TEST: line; [ADR-0108](0108-gate-runtime.md) (D3): in-place amendment of ADR-0108: rerun stopped past a time bound; [ADR-0180](0180-attempt-pass-reuse.md) (D2, D6).

## Context

The acceptance gate is orch's guarantee that only tested code reaches a base branch. Since ADR-0011 it runs in two stages, and both are slower than they need to be:

- **Attempt gate** (`kinds.process_work`, after a `done` result of a role with `run_tests`): `gitops.test_cmd(i, db)` runs the ticket's `TEST:` line, else the repo's `test_command`. A ticket without a `TEST:` line (mostly document tickets) runs the full suite at every attempt and again at merge.
- **Merge gate** (`gitops.do_merge`, after `sync_with_base`): the repo's `test_command`, else the `TEST:` line. When the merge is refused afterwards because the main checkout is on the wrong branch or dirty (kind `checkout`), the human fixes the checkout and runs `orch approve` again, and the full suite runs again on exactly the same code.
- **Flaky tests** cost an attempt: one spurious failure at the attempt gate is a counted attempt with a rework run, and at merge a send-back. The failure is never recorded anywhere a human would look.
- **Reviewers rerun the gate.** `reviewer.md` says "Run the repo's gate yourself"; the reviewer repeats a full suite orch has just run on the same commit.

`run_gate` returns `(ok, why, gate_kind)`; `gate_kind` is `env` or `code` (`failures.classify_gate`, REQ-6: exit status and the anchored first non-empty line only), and a timeout is `code`. Per-ticket state (`state.tstate`) is a dict in `state.json`; unknown keys survive a save. `hooks.EVENTS` is a fixed set and `hooks.emit` catches every handler error.

This ADR records Decisions 1–5 and 8 of `openspec/changes/gate-efficiency/design.md` (delta spec `acceptance-gate`), with its Risks and Migration Plan. Decisions 6 (this repo's `AGENTS.md`) and 7 (the `e2e` pytest marker) concern only this repo and need no ADR. The security requirements of this change are written by the security-architect ticket of the epic (**pending**); where this ADR names a trust consequence, that ticket owns the requirement text.

## Decision

### 1. Attempt gate order: `TEST:` line, `attempt_test_command`, `test_command`

- New optional per-repo string key **`attempt_test_command`** (default `""`). `config.py` validates it as a string at load and on reload, with the same check and message shape as `gate_setup` (`orch.toml: [repos.<db>] attempt_test_command must be a string, got <value!r>`).
- `gitops.test_cmd(i, db, merge=False)`:
  - `merge=False` (attempt): the ticket's `TEST:` line → `attempt_test_command` when non-empty → `test_command` → `""` (no gate, passes, as today).
  - `merge=True`: unchanged (`test_command`, else the `TEST:` line, else `""`). `attempt_test_command` never narrows the merge gate.
- A role with `run_tests = false` still skips the attempt gate.

For this repo the value is `ruff check . && ruff format --check . && python -m pytest -q -m "not e2e"` (Migration).

### 2. A record of the last green gate, keyed by tree and fingerprint

**Record.** Per ticket, `st["gate_ok"]` holds the last gate that passed **without** a rerun:

```python
{
    "tree": str,  # git tree id of the checked code
    "fingerprint": str,  # sha256 hex of what orch passes to the shell
    "command": str,  # the gate command (log line, $GATE_RESULT)
    "commit": str,  # full sha: HEAD after commit_all (attempt) or worktree HEAD (merge)
    "rerun": False,  # always False for a written record; kept for readers of state.json
}
```

**Tree.** Before anything runs, `run_gate` computes `git add -A` then `git write-tree` in the worktree. At an attempt this stages exactly what `commit_all` commits right afterwards. At merge, after `sync_with_base`, the worktree is clean, so the tree is the tree of the merged `HEAD`.

**Fingerprint.** `hashlib.sha256(json.dumps([*C.gate_shell, gate_setup, command]).encode()).hexdigest()` with `gate_setup` `""` when unset. Any change to the shell, the setup or the command changes it.

**Rules.**

- **Skip:** when the repo's `reuse_gate_results` is not `false` and `st["gate_ok"]` is a dict whose `tree` and `fingerprint` equal the current ones, `run_gate` logs `<tid>: gate skipped, passed on <commit> with the same tree and command` and returns `(True, "", "code")` without starting the shell.
- **Write:** after a green run **without** a rerun, `run_gate` writes the record (`commit` filled as below).
- **Fail:** a failed run leaves an older record in place. It cannot match the new tree unless the code was reverted to a tree that passed, and then skipping is correct.
- **Unusable:** a missing record, a record that is not a dict or lacks a key, or a failing `git add`/`git write-tree` means "no match": the gate runs, and with a failing tree computation no record is written.

Amended by ADR-0018 (Decision 6, 2026-10-14): an attempt that leaves the tree and the base unchanged after a send-back fails as "no change after send-back" before the gate, so that tree is neither gated nor reused.

**Switch.** New optional per-repo boolean **`reuse_gate_results`**, default `true`, validated at load and on reload (`... reuse_gate_results must be a boolean, got <value!r>`). With `false`, every attempt and merge gate of the repo runs (today's behaviour); the record is still written so that turning the switch back on needs no warm-up.

**Why skipping is safe (trust argument).**

- The tree id covers every tracked and every untracked, non-ignored file the gate can read in the worktree.
- The fingerprint covers everything orch passes to the shell.
- What neither covers lies outside the repo: the venv, installed tools, the network, the machine, and git-ignored files such as `.pytest_cache`. The gate already treats those as environment; `reuse_gate_results = false` is the switch for workspaces where they change between two gates of one ticket.
- `state.json` lives in `.orchestra/` of the system repo and is written only by orch. Agents run in their worktree under agent confinement (ADR-0007) and have no orch command that writes ticket state, so an agent cannot plant a matching record through orch. A process that can write `state.json` directly can already forge every other piece of orch's state; the record adds no new capability to it.

### 3. `gate_rerun`: one rerun of a code failure, with the operator's command

New optional per-repo string key **`gate_rerun`** (default `""`), validated as a string at load and on reload.

`run_gate` reruns **once** when all of these hold:

1. the first run exited non-zero,
2. it did not time out,
3. the setup did not fail (`_setup_failed(status)` is false),
4. `classify_gate(...)` returned `code`,
5. `gate_rerun` is non-empty.

The rerun is `gate_script(gate_setup, gate_rerun)` through `[*C.gate_shell, script]`, in the same worktree, with the same `timeout_s`, `group=True`, and a fresh `ORCH_GATE_STATUS` temp file handled as in the first run. Its outcome:

- **exit 0:** the gate counts as passed: `(True, "", "code")` with the rerun flag set (Decision 4). `process_work` commits and creates the review ticket; `do_merge` merges. No attempt is counted, nothing is sent back.
- **non-zero, setup failed or classified `env`:** `(False, "gate setup failed (exit N)\n<tail>" | "Acceptance gate failed (<gate_rerun>):\n<tail>", "env")`, exactly as a first-run environment failure.
- **timeout:** `(False, "Acceptance gate failed (<cmd>):\n<tail1>\nRerun timed out (<gate_rerun>)", "code")`.
- **non-zero, `code`:** `(False, "Acceptance gate failed (<cmd>):\n<tail1>\nRerun failed (<gate_rerun>):\n<tail2>", "code")` with `tail1 = out1[-1200:]` and `tail2 = out2[-1200:]`, so both tails stay within today's 2500-character budget.

**Why the operator writes the command (REQ-6 argument).** orch decides gate outcomes only from the exit status and the anchored first non-empty line (REQ-6). Selecting "the tests that failed" would mean parsing test ids out of untrusted gate output and passing them on as arguments, which REQ-6 and the rule "agent output is untrusted data" exclude. The test runner already knows what failed; only the operator knows the runner. So orch runs a fixed operator-written command and reads only its exit status.

**Recommended value** for pytest repos (documented in `docs/extending.md`):

```
ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none
```

The linters are deterministic, so a lint failure fails again. `--lf` reruns only the tests the first run recorded as failed; `--lfnf=none` selects nothing when nothing was recorded, and pytest then exits 5, a failure. So a gate that failed in `ruff` or at collection can never pass on a rerun. **The trap:** a bare `pytest --lf` runs the whole suite when nothing was recorded (default `--lfnf=all`) and skips the lint step, so a lint failure would "pass on rerun".

### 4. Flaky passes are recorded, not hidden

When a gate passes only through its rerun, `run_gate`, before returning, does all of:

- **Log:** `<tid>: gate flaky — failed, passed on rerun (<command>)` (`<command>` is the first run's command).
- **Hook:** `emit("gate_flaky", db=db, ticket=i, command=cmd, output=tail1)`. `"gate_flaky"` is added to `hooks.EVENTS`; `hooks.emit` catches and logs a raising handler as for every event, so a hook cannot change the outcome.
- **Backlog ticket:** `beads.flaky_note(db, tid, cmd, tail1)`:
  - looks up the one open issue titled `Flaky tests in the <db> gate` with label `backlog` through `beads.find_backlog(db, title)`;
  - creates it when absent: `bd_create(db, title, desc, ["backlog"], 3, itype="bug")`, `desc` saying that orch appends one entry per flaky gate pass and that the ticket is for a human or agent to fix the tests;
  - appends `bd update <id> --append-notes <text>` with `text = f"{date.today().isoformat()} {tid} {cmd}\n```\n{tail[-2000:]}\n```"`.
  - Any exception from `flaky_note` is caught in `run_gate` and logged as `<tid>: could not record flaky gate: <error>`; the gate still counts as passed.
- **No record:** a rerun pass writes no `gate_ok` (Decision 2), so the next gate of the ticket on the same tree runs again. Flaky code does not get a free pass twice.

`beads.find_backlog(db, title)` is the title-and-`backlog`-label lookup factored out of `cli.cmd_backlog`; `cmd_backlog` keeps its marker check on top of it and behaves as before.

**Trust.** The tail is gate output, i.e. untrusted text. It reaches `bd` as one list argument (no shell), lands only in ticket notes as data, inside a fence, and never becomes an argument, an option or code. That is the trust orch already gives the failure history it writes into tickets. The command comes from `orch.toml` or the ticket's `TEST:` line (the one documented exception), never from output.

### 5. Reviewers get `$GATE_RESULT` and stop running the full gate

**State.** `process_work` writes `st["last_gate"]` on **every** attempt-gate outcome, including a skip, a rerun pass and a role with `run_tests = false`:

```python
{
    "command": str,  # "" when no gate ran (run_tests false or no command)
    "commit": str,  # full sha after commit_all; "" when the gate failed
    "passed": bool,
    "rerun": bool,
}
```

**Rendering.** `kinds.process_review` passes `GATE_RESULT=gitops.gate_result(st_impl)` to `render`. Exactly three wordings, built only from `last_gate` (config and git output):

- passed directly: ``Acceptance gate: `<command>` passed on <commit[:7]>.``
- passed on rerun: ``Acceptance gate: `<command>` passed on rerun after a failure on <commit[:7]> (see the flaky-tests ticket).``
- no gate ran (`last_gate` missing or `command == ""`): `No acceptance gate ran for this ticket (role without tests or repo without a gate).`

A review is only created after a green attempt gate, so no "failed" wording is needed. Ticket text never flows into the value; the command may come from the ticket's `TEST:` line, which the reviewer reads in the ticket anyway.

**Prompts.** In `reviewer.md`, "Run the repo's gate yourself; a red gate is a blocking finding." becomes "$GATE_RESULT Do not run the full suite again. Run single tests only when you need evidence for a finding; a test you can make fail is a blocking finding." `security-review.md` gets the same sentence under its check list. First lines stay unchanged (the fake agent's role detection). A custom prompt without `$GATE_RESULT` renders as before; `docs/extending.md` lists the placeholder.

### 6. Amendment to ADR-0011 Decision 4

ADR-0011 Decision 4 ("the merge gate runs the repo's full gate") gains one sentence: **the merge gate may be skipped when the ticket's `gate_ok` record matches the merge tree and fingerprint (Decision 2).** ADR-0011 stays as written otherwise; its gate selection, setup composition and gate shell are unchanged.

## Rejected alternatives

- **A `merge_test_command` key** (the name in `beads-orch-1zt`). Since 0.4.0 `test_command` already is the merge gate; a second merge key would leave `test_command` meaning "the attempt fallback" and break every workspace's reading of it.
- **Keying the record on the commit sha.** The attempt gate runs before its commit exists, and two commits can hold the same tree. The tree is what the gate tested.
- **Skipping the merge gate when the base has not moved since the attempt gate.** It misses the case where the attempt gate ran a narrower command (`TEST:` line, `attempt_test_command`); the fingerprint catches it.
- **Rerunning the identical gate command.** Runner-agnostic, but a full suite per failure, the cost this change removes.
- **Parsing failed test ids from the output.** Breaks REQ-6 (decide from exit status and anchored first lines only) and turns untrusted output into arguments.
- **A boolean `gate_rerun_failed` with a built-in `--lf`.** Ties orch to pytest; the operator's command works for any runner.

## Consequences and risks

- **Contract (additive):** three optional per-repo keys (`attempt_test_command`, `reuse_gate_results`, `gate_rerun`), one prompt placeholder (`$GATE_RESULT`), one hook event (`gate_flaky`, kwargs `db`, `ticket`, `command`, `output`), and two optional state fields (`gate_ok`, `last_gate`) that older versions ignore. No result-file field, kind or role changes; nothing is removed.
- **Behaviour change (default on):** with `reuse_gate_results` defaulting to `true`, a gate on an identical tree and fingerprint is skipped. It is logged every time with the earlier commit; `reuse_gate_results = false` restores today's behaviour. The implementation adds a `changed` fragment (`changelog.d/+gate-efficiency-reuse.changed.md`). The bundled review prompts change too (`changelog.d/+gate-efficiency-review-prompt.changed.md`, for owners of custom review prompts).
- **Risk: the environment changes between two gates on the same tree** (venv upgrade, tool update). A skip then hides a failure the new environment would show. Mitigation: the skip is logged with the earlier commit, `reuse_gate_results = false` turns it off, and the next ticket's merge gate runs in the new environment anyway.
- **Risk: gate artefacts.** A gate that writes untracked, non-ignored files changes the tree `commit_all` commits after the record was taken; the merge tree then differs and the merge gate runs. Conservative, never a false skip.
- **Risk: a flaky test keeps passing on rerun.** Every rerun pass lands in one visible backlog ticket per repo and emits `gate_flaky`; the ticket grows with each occurrence.
- **Risk: `--lf` and the first run's cache.** If the shell or setup clears `.pytest_cache`, `--lfnf=none` selects nothing and the rerun fails: a conservative failure, never a false pass.
- **Risk: real failures run once more.** A real failure costs one rerun of the failed tests before the attempt counts; cheap next to a saved attempt.
- **Risk: reviewers see less evidence.** They no longer watch a green run; orch's gate is the same command on the same commit and they may run any single test. A selection that misses a test is caught by the merge gate, as since 0.4.0. Tickets already in review when a workspace upgrades have no `last_gate` and render the no-gate wording; harmless, the reviewer may run tests.
- **Security:** the skip trusts `state.json`, which only orch writes (Decision 2); the rerun command is operator configuration and is run only through the gate shell (the one documented `bash -lc`-style exception, unchanged); gate output reaches only ticket notes and a hook kwarg as data (Decision 4); `$GATE_RESULT` is built from config and git output. Requirement text: the epic's security-architect ticket (pending).
- **Hooks:** `gate_flaky` keeps the guarantee that a plugin hook can never stop the loop.
- **Affected docs and files** (by the implementation, not this ticket): `docs/architecture.md` (gate stages, record and skip log line, rerun, flaky-tests ticket, `gate_flaky` in the event list), `docs/extending.md` (the three keys, the recommended `gate_rerun` value and the bare `--lf` trap, `$GATE_RESULT`, `gate_flaky`), the template `src/beads_orch/templates/orch.toml` (three commented lines), `AGENTS.md` must-do 2 and `docs/agents/implementer.md`, `docs/agents/reviewer.md` (design Decision 6), `src/beads_orch/prompts/reviewer.md` and `security-review.md`, both fake `bd`s (`tests/fakes/bd`, `tests/fakes/bd-go/main.go`: `update --append-notes`, rebuilt binaries per ADR-0005).
- **No new dependency** (ADR-0004): `hashlib`, `json` and `datetime` are standard library.

## Implementation guidance

Work packages map to `openspec/changes/gate-efficiency/tasks.md`. Packages 3.1, 4.1, 5.1, 5.2 and 5.3 are `security-sensitive` (subprocesses, the gate, untrusted gate output); 6.1 and 6.2 change prompts; 3.2, 4.2, 5.4 and 7.1 are docs-only.

**3.1 — `attempt_test_command`** (`config.py`, `gitops.test_cmd`): extend the string check that covers `gate_setup` to `attempt_test_command` and `gate_rerun` (one loop over the key names, run at load and in `reload_if_changed`); add a boolean check for `reuse_gate_results` (`isinstance(v, bool)`).

```python
def test_cmd(i: dict, db: str, merge: bool = False) -> str:
    """Merge: test_command, else TEST: line. Attempt: TEST: line, attempt_test_command, test_command."""
```

Tests: `tests/test_gitops.py` (or the existing `test_cmd` tests) for the three attempt scenarios and `merge=True` with `attempt_test_command` set; `tests/test_config.py`: `attempt_test_command = ["pytest"]`, `gate_rerun = 1` and `reuse_gate_results = "yes"` each make `orch status` exit non-zero naming the key.

**4.1 — record and skip** (`src/beads_orch/gitops.py`):

```python
def gate_tree(path: str) -> str | None:
    """`git add -A` + `git write-tree` in path; None when either fails."""


def gate_fingerprint(setup: str, command: str) -> str:
    """sha256 hex of json.dumps([*C.gate_shell, setup, command])."""


def run_gate(
    db: str, i: dict, path: str, merge: bool = False, st: dict | None = None
) -> tuple[bool, str, str]:
    """(ok, why, gate_kind) as before; with st: skip on a matching st["gate_ok"],
    write it after a green run without rerun, and at an attempt write st["last_gate"]."""


def note_gate_commit(st: dict, path: str) -> None:
    """Fill the commit of a fresh gate_ok record and of last_gate from `git rev-parse HEAD`."""
```

`run_gate` without `st` behaves exactly as today (no tree, no skip, no record), so other callers and tests keep working. With `st` and `merge=False` it writes `st["last_gate"] = {"command": cmd, "commit": "", "passed": ok, "rerun": bool}` on every outcome (a skip is `passed: True, rerun: False`); with `merge=True` it never touches `last_gate`. At merge, `run_gate` fills `gate_ok["commit"]` itself from the worktree `HEAD` (clean after `sync_with_base`); at an attempt, `process_work` calls `note_gate_commit(st, path)` right after `commit_all`. `process_work` passes `st` (it already holds it); `do_merge` passes its `st`. The state save that follows each pass persists the record; nothing new is locked.

Flow tests in `tests/test_flow.py` (the fake gate appends a line to a counter file per run): checkout hold then `orch approve` merges with one merge-gate run and the skip line in the log; a base-branch commit between the approves makes it run; a changed `gate_setup` makes it run; `reuse_gate_results = false` runs both; a state file without `gate_ok` loads and the gate runs.

**5.1 — fakes:** `bd update <id> --append-notes <text>` appends `"\n" + text` to existing notes (or sets them when empty), in both fakes; rebuild with `tests/fakes/bd-go/build.py`. Test `tests/test_fake_bd.py`: two appends give identical notes in both fakes.

**5.2 — rerun** (`gitops.run_gate`): factor the existing single run into

```python
def _gate_once(
    db: str, path: str, setup: str, command: str, timeout: int
) -> tuple[int | None, str, bool]:
    """(returncode or None on timeout, stdout+stderr, setup_failed); temp status file created and removed."""
```

and call it for the first run and, under the five conditions of Decision 3, for the rerun. Build the reasons exactly as in Decision 3. Flow and unit tests: fail-then-pass fake gate at attempt (no attempt counted, committed, review created) and at merge (merged); fail twice (attempt counted, reason contains both tails and `Rerun failed`); no `gate_rerun` (one run); setup failure, a `command not found` first line and a timeout (no rerun); rerun pass writes no `gate_ok`.

**5.3 — flaky** (`hooks.py`, `beads.py`, `cli.py`, `gitops.py`):

```python
EVENTS = {"merged", "answered", "needs_human", "delegated", "notify", "ticket_done", "gate_flaky"}


def find_backlog(db: str, title: str) -> list[dict]:
    """Open issues of db with exactly this title and the `backlog` label."""


def flaky_note(db: str, tid: str, cmd: str, tail: str) -> str:
    """Create or reuse `Flaky tests in the <db> gate` (P3, bug, backlog); append one entry; return its id."""
```

`cmd_backlog` iterates `find_backlog(db, title)` and keeps its marker check. `flaky_note` picks the lowest id when several match (a human may have created duplicates). Flow tests: two tickets passing on rerun leave one open flaky-tests ticket with both ids in its notes; a raising `gate_flaky` handler is logged and the ticket still passes; existing `orch backlog` tests pass unchanged.

**6.1 — `$GATE_RESULT`** (`kinds.py`, `gitops.py`):

```python
def gate_result(st: dict) -> str:
    """One of the three wordings of ADR-0013 Decision 5 from st.get("last_gate")."""
```

`process_work` writes `last_gate = {"command": "", "commit": "", "passed": True, "rerun": False}` when `run_tests` is false (`run_gate` writes the same when `test_cmd` is empty); otherwise `run_gate` has written it; `note_gate_commit` fills `commit` after `commit_all`. Tests `tests/test_prompts.py`: rendered review prompt contains the command, the short commit and "passed"; `run_tests = false` gives the no-gate wording; a custom prompt without the placeholder is unchanged. 6.2 changes the two prompts (Decision 5) and keeps first lines; `tests/test_flow.py` passes unchanged with the fake agent.

**Error paths:** a failing tree computation runs the gate and writes no record; a malformed record is "no match"; a rerun environment failure is `env` (held for a human, no attempt); a `flaky_note` or hook failure is logged, never raised; a timeout is never rerun; `run_gate` never raises for gate output.

## Migration

1. Release with all three keys unset; `reuse_gate_results` defaults to `true`, so the skip takes effect at once and nothing else changes. Workspaces that want today's behaviour set `reuse_gate_results = false` per repo.
2. **Manual step for this workspace** after release and reinstall: add to `[repos.beads-orch]` in `orch.toml` (not part of the change's commits):
   - `attempt_test_command = 'ruff check . && ruff format --check . && python -m pytest -q -m "not e2e"'`
   - `gate_rerun = 'ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none'`
3. Close candidates `beads-orch-1zt`, `beads-orch-74p` and `beads-orch-gz4` with a pointer to the change.
4. Owners of custom review prompts may add `$GATE_RESULT` and drop their full-gate instruction.

Rollback: unset `attempt_test_command` and `gate_rerun` and set `reuse_gate_results = false`. An older orch ignores the three keys (`config.py` does not reject unknown repo keys) and the `gate_ok` and `last_gate` fields in `state.json`.
