# ADR-0026: The change pipeline

Status: Accepted · Date: 2026-10-19 · Builds on ADR-0004 (stdlib-only runtime package), ADR-0006 (instance lock, state save), ADR-0007 (refusal inside an agent run), ADR-0011 (gate shell, `gate_setup`), ADR-0019 (integration branches, `merge_into`, `movable`), ADR-0021 (dispatch order, WIP limit), ADR-0022 (run journal), ADR-0023 (CLI help and completion registry), ADR-0024 (approval policy, `orch approve`, the throwaway clone of its amendment), ADR-0025 (candidate ranking, autonomy levels 0–2; format) · Amended by ADR-0041 (change ticket before the proposal; proposal and plan below it), ADR-0050 (Decision 6: step 5 merges a moved base into the release branch in the orch-owned release worktree; no fragment is done with nothing to release; a skip of release keeps an existing tag), ADR-0062 (step `follow-up`), ADR-0075 (changes in flight, early runs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0030](0030-short-commands-and-manual-pause.md) (D8): orch approve records; orch run merges the held proposal; [ADR-0041](0041-change-ticket-tree.md) (D8): change ticket created first; proposal and plan below it; [ADR-0046](0046-parallel-dispatch.md) (D1, D7): parallel dispatch: steps are pool jobs; restart waits for running jobs; [ADR-0050](0050-release-step-holds.md) (D6): merge back of moved base in release worktree; no fragment = done; skip keeps tag; [ADR-0052](0052-merge-queue.md) (D6): release steps 3-5 run under the merge-queue claim; [ADR-0062](0062-workflow-followups.md) (D2): new built-in step kind follow-up; [ADR-0075](0075-parallel-changes.md) (D1, D8): plan step slot limit; early runs start at propose; [ADR-0102](0102-release-branch-contained-in-run-commit.md) (D6): release branch checked against the run's commit, not the base tip; [ADR-0103](0103-release-pipeline.md) (D1, D6, D7, D9): second pipeline kind (release); release step in change pipeline deprecated; [ADR-0150](0150-coverage-blob-read.md) (D10): coverage read via ls-tree + cat-file blob, regular files only; [ADR-0181](0181-gate-command-only-from-metadata.md) (D8). Edited in place: undated: D7 cites REQ-154 (i), command steps wait for running agent jobs (parallel dispatch); 2026-11-03 (ADR-0102): D6 step 1 text rewritten to check the release branch against entry.commit; 2026-11-08 (ADR-0150): D10 amendment note on the coverage blob read.

Amended by ADR-0103 (2026-11-03): a second pipeline kind, the release pipeline `[repos.<db>.release]`; Decisions 1, 6, 7 and 9 here now apply per kind (`orch pipeline` controls the change kind, `orch release` the release kind), and `release` in `[repos.<db>.pipeline] steps` is deprecated, not removed.

## Context

After every change, a human or an interactive session works through the same steps by hand (`openspec/changes/change-pipeline/proposal.md`, "Why"). Between 2026-10-15 and 2026-10-19 this happened eight times for orch itself (0.10.0 to 0.16.0):

- close the covered candidates;
- run the full gate, build the changelog, release (release branch, merge into `main`, tag, `main` back into `develop`);
- install the tag, stop orch when idle and restart it on the new version;
- propose the next batch as an OpenSpec change, then `orch plan --change`.

Each round took an hour of session time and went wrong twice. With the candidate ranking (ADR-0025), orch already knows which batch comes next. Other projects need the same loop with other steps (deploy, a human check). This ADR makes it one configured, generic mechanism.

Code facts this ADR fits (develop at e25de14):

- **Change records.** `s["specs"][key]`, with `key = "<db>:<folder>"`, has `epic`, `tickets`, `commit` (the base commit at plan time), `integration_branch`, `change_merge` (`pending`, then `merged`) and `done`. `specs._finish` sets `done = True` only after every ticket, the archive ticket and every late child of the epic are closed. With integration branches that happens only after `change_merge = "merged"` (`specs._change_merge`).
- **Merges.** `gitops.merge_into(db, branch, target) -> tuple[bool, str, str]` (`gitops.py:697`) builds a merge commit without a working copy and moves `target` by compare-and-swap (`_move_branch`). It requires `target` to be an ancestor of `branch`, else `conflict` (`target moved: …`). `gitops.movable(db, target, s)` (`gitops.py:1260`) admits only the base branch and an orch-created integration branch of an open record; only `do_merge` calls it.
- **Gate.** `gitops._gate_once(db, path, setup, command, timeout)` runs `gate_script(setup, command)` through `C.gate_shell` with `sh(..., group=True)`: orch's own environment, not scrubbed. `test_cmd(i, db, merge=True)` returns `test_command`. The timeout is `[general] timeout_s` (default 3600). `journal.append_gate` writes gate lines.
- **Throwaway clone.** `gitops.summary_worktree(db, unit, tip)` (`gitops.py:1037`, ADR-0024 amendment) makes a detached `git clone --shared` with no remote at `C.wt_root / db / "_summary-<slug>"` and removes it afterwards. A linked worktree shares `refs/heads` with the repo; a clone does not (REQ-132 (a)).
- **Registries.** `hooks.KINDS`, `hooks.STRATEGIES` and `hooks.HOOKS` live in `hooks.py` (`kind`, `strategy`, `on`, `emit`, `load_plugins`). `load_plugins()` runs in `loop.run` after `preflight.check`, so plugins are not loaded when `Config.load` validates. `config.POST_LOAD_CHECKS` run on a reload before it replaces the config.
- **Loop pass** (`loop.run`): `reload_if_changed`, `load_state`, `sync_work_packages`, `specs.sync_specs`, `check_changes`, `_prune_expedited`, `_merge_pending_ready`, `_summarize_waiting`, `_rank_triggers` (skipped when `stop_requested[0]`), `read_ready`, `notify_human_tasks`, `next_ticket`, one processor call. The loop runs one ticket at a time in one thread. `_rank_triggers` wraps its body in `try`/`except Exception` and saves state only on a change.
- **Instance lock.** `loop._acquire_lock(C.data / "orch.lock")` takes a non-blocking `flock` (POSIX) or `msvcrt.locking` (Windows) and returns an idempotent `release`. Python opens the descriptor non-inheritable (PEP 446).
- **Install check (REQ-19).** `agents.run_agent` takes `install_fingerprint()` before each agent run and compares it after; a difference raises `InstallChanged`, which stops the loop (`loop.py:476`, `loop.py:641`). Nothing compares fingerprints outside an agent run.
- **State.** `save_state` merges each section in `state._DICT_SECTIONS` per entry key and every other top-level key as a whole. When both writers changed the same entry, the saver wins (`state: concurrent change to …; s wins`).
- **Approval.** `gitops.hold_for_approval(db, i, s)` adds `ready-to-merge` and waits for `orch approve` when `approval.mode(db) is True`, or under `"policy"` for a `human` decision. `loop._merge_pending_ready` merges `ready-to-merge` tickets the mode allows.
- **Dispatch order.** `flow.STAGES = ("review", "rework", "in flight", "new")`. The WIP limit drops non-expedited stage-4 rows.
- **Planning.** `cli.cmd_plan` (`cli.py:179`) creates the plan ticket for `--change NAME` (`openspec/changes/NAME`) or `--spec PATH`, stores `open_plan` in the record and calls `sys.exit` on every error.
- **Candidates.** `candidates.entry(s)`, `candidates.rows(e, expedited)` (expedited, then pinned, then agent order), `candidates.open_ticket(s)`, `candidates.NAME_RE`, and `candidates.apply(...)` called at `autonomy == 2`. `config._check_candidates` rejects `autonomy = 3` naming the change pipeline.
- **Agent refusals.** `cli.REFUSED_IN_AGENT_RUN` and `cli.REFUSED_ACTIONS_IN_AGENT_RUN` (pairs `(cmd, action)`), checked in `main` against `ORCH_AGENT_CONFIG`.
- **Human tasks.** `loop.notify_human_tasks` notifies once per open, ready ticket labelled `human-task`. A ticket without a `role:` label is never dispatched.
- **Releases in this repo:** towncrier (`[tool.towncrier] directory = "changelog.d"`, types `added`, `changed`, `fixed`, `removed`, …), the version comes from the git tag (hatch-vcs), and this repo runs with `integration_branches = true`.

This ADR records Decisions 1–7 of `openspec/changes/change-pipeline/design.md` (delta specs `specs/change-pipeline/spec.md`, nine requirements, and `specs/candidate-ranking/spec.md`, "Autonomy levels") and the rejected alternative from the design. It also settles what the design leaves open: the module and the registry, the state entry, the start condition, the configuration, holds, commands, the release, the restart, proposals and plans, batch selection, the command line and which candidates a change closes.

**Contract changes:**

- `orch.toml`: the new optional table `[repos.<db>.pipeline]` (`steps`, `commands`, `release_branch`, `version_command`, `validate_command`, `propose_role`, `timeout_s`), and `[candidates] autonomy = 3`.
- A new role `propose` of the existing kind `work`, with the new bundled prompt `proposer.md` (no new placeholder, no new kind, no new result-file field).
- A plugin registry for step kinds, `hooks.step_kind(name)`.
- New top-level state sections `pipeline` and `pipeline_requests`, and the ticket-entry state field `human_approval`.
- The journal line type `pipeline` in `runs.jsonl`.
- A machine line `Candidates:` in a proposal, read by `close-candidates`.
- The command `orch pipeline` with `start`, `pause`, `resume` and `skip`.
- The rule in AGENTS.md on branch moves and tags (Decision 6).
- New log lines.

No new event, no new label, no new result-file field and no new `orch-agent` command.

## Decision

### 1. A per-repo state machine in `pipeline.py` (design Decision 1)

**One pipeline per repo.** A repo with a `[repos.<db>.pipeline]` table has its own ordered steps and its own run. Pipelines across repos are a non-goal.

**Module.** `src/beads_orch/pipeline.py` (new) holds the state machine, the built-in step kinds and the selection of the next batch. It imports:

- the standard library: `dataclasses`, `datetime`, `json`, `os`, `re`, `string`, `subprocess`, `sys`, `time`, `tomllib`, `uuid`, `pathlib`, `typing`;
- `config`: `C`, `base_of`, `repo_path`, `level_of`, `all_dbs`;
- `util`: `log`;
- `beads`: `issue`, `labels`, `bd_create`, `bd_close`, `notes_append`;
- `state`: `save_state`, `tstate`;
- `journal`: `append_pipeline` (new), `now`, `iso`;
- `approval`: `clean`;
- `flow`: `one_line`, `check_change_name`;
- `gitops`: `throwaway_clone`, `run_command`, and the release helpers of Decision 6;
- `specs`: `Ref`, `on_base`, `plan_change` (new, Decision 8), `repo_format` (new);
- `candidates`: `entry`, `rows`, `open_ticket`, `NAME_RE`, `TITLE_MAX`, `TEXT_MAX`;
- `agents`: `install_fingerprint`;
- `hooks`: `STEP_KINDS`, `step_kind`.

It must not import `kinds`, `loop`, `cli`, `notify` or `doctor`. `loop` and `cli` import it. Dependency order: `config`/`util` ← `beads` ← `state` ← `journal` ← `approval` ← `gitops` ← `specs` ← `candidates` ← `pipeline` ← `loop` ← `cli`, with `hooks`, `flow` and `agents` below `pipeline`. There is no cycle:

- `gitops`, `specs`, `candidates`, `approval`, `flow`, `agents` and `hooks` never import `pipeline`;
- the two places below `pipeline` that must know about a run read plain state, not the module: `flow.stage` reads the proposal ticket id from `s["pipeline"]` (Decision 8), and `approval.forced` reads the ticket-entry field `human_approval` (Decision 8).

**Architecture row** (`docs/architecture.md`, Modules table, after `candidates.py`):

| Module | Responsibility |
|---|---|
| `pipeline.py` | change pipeline (ADR-0026): the per-repo state entry (`entry`, `start`), the loop step `tick` (one step per repo per pass), requests from `orch pipeline`, holds through a pipeline ticket, the built-in step kinds (`close-candidates`, `release`, `command:`, `human:`, `restart-self`, `propose`, `approve-proposal`, `plan`), the next batch (`next_batch`), the restart request; stdlib plus `config`, `util`, `beads`, `state`, `journal`, `approval.clean`, `flow`, `gitops`, `specs`, `candidates`, `agents.install_fingerprint` and the `hooks` step registry; used by `loop` and `cli` |

**The state entry** `s["pipeline"][db]`. `"pipeline"` joins `state._DICT_SECTIONS`, so `save_state` merges it per repo. Only the loop writes it (Decision 9 explains why the command line does not).

| Field | Type | Meaning |
|---|---|---|
| `v` | int, `1` | entry version |
| `seen` | sorted list of spec record keys of `db` | finished changes already seen (start condition) |
| `queue` | list of spec record keys | finished changes waiting for their run, oldest first |
| `run` | str or `null` | run id, `uuid4().hex[:12]`; `null` before the first run |
| `change` | str or `null` | the spec record key that started the run; `null` for a run started by `orch pipeline start` |
| `name` | str or `null` | the change name: the last path component of `change`, only if it passes `flow.check_change_name`, else `null` |
| `commit` | str or `null` | the base tip (40 or 64 hex digits) when the run started |
| `started` | ISO 8601 UTC str | when the run started |
| `steps` | list of str | the configured `steps` copied at start; a config reload changes the next run, not this one |
| `index` | int, `0 ≤ index ≤ len(steps)` | the current step; `len(steps)` means done |
| `state` | `"running"`, `"waiting"`, `"held"` or `"done"` | `running`: the current step runs at the next tick; `waiting`: its condition is checked each tick; `held`: a failure waits for a human; `done`: no run is active |
| `since` | ISO 8601 UTC str | when the current step was reached |
| `message` | str | the last outcome message, cleaned, at most 300 characters |
| `ticket` | str or `null` | the ticket the current step waits on (human task, proposal) |
| `hold` | `{"ticket": str \| null, "step": str, "index": int, "since": str, "reason": str}` or `null` | the open hold (Decision 3) |
| `batch` | str or `null` | the batch of this run's `propose` step |
| `proposal` | `{"ticket", "change", "folder", "candidates": [id]}` or `null` | the proposal ticket of this run |
| `plan` | str or `null` | the plan ticket created by `plan` |
| `version`, `tag` | str or `null` | set by `release` (`0.17.0`, `v0.17.0`) |
| `release` | `{"version", "branch", "commit", "main_merge", "tag"}` with `null` for steps not yet done, or `null` | release progress (Decision 6) |
| `installed` | bool | a command step of this run changed orch's installation (Decision 7) |
| `restart` | `{"from_pid": int, "at": str}` or `null` | written right before a restart (Decision 7) |
| `paused` | bool | set and cleared by requests (Decision 9) |
| `proposed` | list of `{"change", "batch", "candidates": [id], "ticket", "at"}`, newest last, at most 20 | changes the pipeline proposed; kept across runs |
| `data` | `{step name: dict}` | JSON values a plugin step stored (Decision 2) |

**Reading** (`pipeline.entry(s, db) -> dict`) returns a normalised copy and never raises:

- a missing or non-dict entry gives the defaults: `seen` absent (first sight, below), `queue = []`, `steps = []`, `index = 0`, `state = "done"`, every other field `null`, `[]`, `{}` or `False`;
- `v` present and not `1` counts as missing, logged once per process as `pipeline: entry of <db> of version <v> ignored`;
- a field of the wrong type takes its default, except the run fields below;
- **a malformed run** (`state` not one of the four words, `steps` not a list of `str`, or `index` not an `int` in range while `state != "done"`) is not guessed: the entry becomes `state = "held"` with `hold.reason = "state entry malformed: <field>"` and no step runs until the human resumes or skips (Decision 3);
- older state files have no `pipeline` key and load unchanged; older versions of orch save the section back as a whole top-level key.

**The start condition** (in `tick`, per repo with a pipeline):

1. `done_keys` = the sorted keys of `s["specs"]` that start with `"<db>:"` and whose record has `done is True`. `done` means that every ticket, the archive ticket and every late child of the epic are closed and, with integration branches, the change merge happened. So "nothing of it is open" needs no further check.
2. **First sight:** `seen` absent → `seen = done_keys`, nothing starts. Configuring a pipeline later does not run it for old changes.
3. `new = [k for k in done_keys if k not in seen]` → append them to `queue` (in key order) and add them to `seen`.
4. If `state == "done"` and `queue` is not empty, pop the first key and start a run for it.

**A second change finishing while a run is active is queued**, not ignored: each finished change gets its own run, and so its own `close-candidates`. `orch pipeline` shows the queue.

**Starting a run** (`pipeline.start(s, db, change, at_index=0)`): sets `run`, `change`, `name`, `commit = git rev-parse refs/heads/<base>` (a failure holds the new run at its first step with `reason = "base branch <base> not found"`), `started`, `steps` (from the config), `index = at_index`, `state = "running"`, `since`, and clears `ticket`, `hold`, `batch`, `proposal`, `plan`, `version`, `tag`, `release`, `installed`, `restart` and `data`. It logs `pipeline <db>: run <run> started for change <name>` (or `… started at <step> by orch pipeline start`).

**The tick.** `pipeline.tick(s, now, *, started_at: datetime, halt: Callable[[], None]) -> Restart | None` runs in every loop pass right after `_rank_triggers(s, now)` and before `read_ready()`. `started_at` is when this process started `loop.run`; `halt` sets `stop_requested[0]`, as for `_summarize_waiting`. It is skipped when `stop_requested[0]` is set. So a ticket a step creates (a proposal, a plan) can be dispatched in the same pass, and a waiting step never blocks dispatching. Per repo with a pipeline, in `all_dbs()` order:

1. apply the repo's requests (Decision 9);
2. the start condition above;
3. if `paused`, or `state` is `"done"` or `"held"` (a hold only checks whether its ticket was closed, Decision 3), go to the next repo;
4. run the current step once (Decision 2) and apply its outcome.

**At most one step per repo per tick.** A step that returns `done` advances `index`. The next step runs at the next pass, after the ticket of this pass. The one exception is `restart-self` right after a command step that changed the installation (Decision 7). The whole body is wrapped per repo in `try`/`except Exception`, which logs `pipeline <db>: tick failed: <type>`; it never stops the loop. State is saved after each repo whose entry changed.

### 2. The step registry (design Decision 2)

**Where it lives.** The registry is a dict in `hooks.py`, next to `KINDS` and `STRATEGIES`, so plugins use the same module as for every other extension:

```python
STEP_KINDS: dict[str, Callable[[StepContext], Outcome]] = {}
BUILTIN_STEP_KINDS = frozenset(
    {
        "close-candidates",
        "release",
        "restart-self",
        "propose",
        "approve-proposal",
        "plan",
        "command:",
        "human:",
    }
)
STEP_KIND_RE = re.compile(r"[a-z][a-z0-9-]{0,39}:?")


def step_kind(name: str, *, builtin: bool = False):
    """Register a pipeline step kind; a name ending in ":" is a prefix kind."""
```

- **Name charset:** `fullmatch(STEP_KIND_RE)`, else `ValueError("bad step kind name <name!r>")`. A plain name (`deploy`) matches the step `deploy`. A prefix kind ends in `:` (`deploy:`) and matches every step `deploy:<arg>`.
- **Step names** in `steps` fullmatch `[a-z][a-z0-9-]{0,39}(:[a-z0-9][a-z0-9_-]{0,39})?`. A step with a `:` resolves to the prefix kind `<before>:`, and `<arg>` is the part after it; a step without one resolves to the plain kind of the same name.
- **Collisions.** A name in `BUILTIN_STEP_KINDS` can only be registered with `builtin=True`, which only `pipeline.py` passes. A plugin that registers one gets `ValueError("step kind <name> is built in")`. This differs from `kind()`, where a plugin replaces a built-in. Built-in steps carry invariants that only `pipeline.py` keeps: the release-branch guard (Decision 6), the restart (Decision 7) and the proposal state (Decision 8). A second plugin registration of the same non-built-in name replaces the first and logs `pipeline: step kind <name> replaced`.
- **Plugins register through their entry point,** the module or file listed in `[plugins]` and loaded by `hooks.load_plugins()`, the same as kinds:

  ```python
  from beads_orch.hooks import step_kind
  from beads_orch.pipeline import Outcome


  @step_kind("deploy:")
  def deploy(ctx):
      ...
      return Outcome("done", f"deployed {ctx.arg}")
  ```

**The call:**

```python
@dataclass(frozen=True)
class Outcome:
    state: str  # "done" | "wait" | "fail"
    message: str = ""  # shown and logged; cleaned and cut at 300 characters
    output: str = ""  # the tail goes into a hold ticket on "fail"


@dataclass
class StepContext:
    db: str
    step: str  # the full step name, "command:install"
    arg: str  # "install" for a prefix kind, "" otherwise
    index: int
    entry: dict  # the live state entry; built-in kinds write their fields
    data: dict  # entry["data"][step], the only part a plugin may write
    cfg: dict  # the repo's validated pipeline table
    s: dict  # the dispatcher state
    now: datetime
```

`pipeline.run_step(ctx) -> Outcome` calls the registered function. **Every call is wrapped:**

- an exception becomes `Outcome("fail", "step <step> raised <type>: <one_line(clean(str(e)), 200)>")`;
- a return value that is not an `Outcome` with `state` in `("done", "wait", "fail")` becomes `Outcome("fail", "step <step> returned no valid outcome")`;
- a `data` dict that `json.dumps` cannot encode becomes `Outcome("fail", "step <step> stored data that is not JSON")`, and the old `data` is kept;
- a step kind missing at run time (a plugin removed) becomes `Outcome("fail", "no step kind for <step>")`.

`KeyboardInterrupt` and `SystemExit` are not caught: a second Ctrl+C exits 130 as today, and the step runs again at the next start (Decision 5 on idempotence).

**Applying the outcome:**

| Outcome | Entry | Log | Journal (Decision 5) |
|---|---|---|---|
| `done` | `index += 1`, `ticket = null`, `since = now`; `state = "done"` when `index == len(steps)`, else `"running"` | `pipeline <db>: <step> done[: <message>]`; at the end `pipeline <db>: run <run> finished` | outcome `done` |
| `wait` | `state = "waiting"`, `message` | only when `message` changed: `pipeline <db>: <step> waiting: <message>` | none |
| `fail` | `state = "held"` and a hold (Decision 3) | `pipeline <db>: held at <step>: <message>` | outcome `fail` |

**The built-in kinds** register at the import of `pipeline.py` with `step_kind(..., builtin=True)`: `close-candidates` (Decision 10), `release` (Decision 6), `command:` (Decision 5), `human:` (below), `restart-self` (Decision 7), `propose`, `approve-proposal` and `plan` (Decision 8).

**`human:<name>`** creates (once, the id kept in `ticket`) a ticket `Pipeline of <db>: <name>` in `db`, with labels `human-task` only, priority 2, type `task`, no parent. The description is `orch's change pipeline of <db> waits for this task (step human:<name>, change <name or "none">).` followed by the step's text, `[repos.<db>.pipeline.human] <name>` if present (operator text), and `Close this ticket when done.` It returns `wait` until the ticket is closed, then `done`. `notify_human_tasks` notifies it like any human task.

### 3. Holds through a pipeline ticket (design Decision 3)

A `fail` outcome holds the pipeline at that step. **It counts no attempt**, touches no other ticket and never stops the loop.

**The hold ticket** (`pipeline._hold(ctx, outcome)`), created once per hold in `db`:

```python
bd_create(
    db,
    f"Pipeline of {db} held at {step}",
    "orch's change pipeline of <db> stopped at step <step> (run <run>, change <name or none>):\n"
    "<message>\n\n"
    "Output (last 2000 characters):\n```text\n<tail>\n```\n\n"
    "Retry: close this ticket or run `orch pipeline resume --repo <db>`.\n"
    "Continue after the step: `orch pipeline skip <step> --repo <db>`.",
    ["needs-human", "human-task"],
    1,
    None,
    "task",
)
```

- **Labels:** `needs-human` and `human-task`. No `role:` label, so it is never dispatched. `notify_human_tasks` notifies it.
- **Output tail:** the last 2000 characters of `outcome.output`, passed through `approval.clean`, with every backtick replaced by `'` so it cannot close the fence. The `Output` block is left out when the output is empty.
- **Found by the state id** `hold.ticket`, never by a label search: agents and humans can write labels.
- **A failed `bd_create`** leaves `hold.ticket = null` and logs `pipeline <db>: hold ticket not created: <type>`. The next tick tries again.
- **Closing the ticket counts as resume.** Each tick of a held repo reads `issue(db, hold.ticket)`. Status `closed`, or an empty result (the ticket is gone), clears the hold and sets `state = "running"`, so the step runs again in the same tick. A `bd` failure keeps the hold.
- **`orch pipeline resume`** clears the hold the same way and closes the hold ticket with `Resumed with orch pipeline resume`. **`orch pipeline skip <step>`** closes it with `Skipped with orch pipeline skip` and continues after the step (Decision 9).
- A step that fails again after a resume creates a new hold ticket.

### 4. Configuration

```toml
[repos.beads-orch.pipeline]
steps = ["close-candidates", "release", "command:install", "restart-self",
         "propose", "approve-proposal", "plan"]
release_branch = "main"                       # default "main"
# version_command = "scripts/next-version"    # prints X.Y.Z; default: from the fragment types
# validate_command = "openspec validate {change} --strict"   # the proposal ticket's TEST: line
# propose_role = "propose"                    # a [roles.*] of kind "work" with this repo's level
# timeout_s = 3600                            # command steps, version_command, towncrier

[repos.beads-orch.pipeline.commands]
install = "pipx install --force 'beads-orch @ git+file://{repo}@{tag}'"

# [repos.beads-orch.pipeline.human]
# check = "Look at the staging site and close this ticket."
```

`config._check_pipelines(repos, roles)` runs in `Config.load` after `_check_approval` and before `_check_candidates`, which needs its result. `Config.pipelines: dict[str, dict]` holds the validated table per repo with the defaults filled in.

**Validation** (`ConfigError`; `<w>` is `orch.toml: [repos.<db>.pipeline]`):

| Condition | Message |
|---|---|
| `pipeline` present and not a table | `<w> must be a table, got <v!r>` |
| an unknown key | `<w> unknown key <k!r>; known: commands, human, propose_role, release_branch, steps, timeout_s, validate_command, version_command` |
| `steps` missing, or not a non-empty list of `str` | `<w> steps must be a non-empty list of step names, got <v!r>` |
| a step that does not fullmatch the step-name rule | `<w> steps: bad step name <name!r>` |
| a step named twice | `<w> steps: step <name!r> appears twice` |
| `command:<name>` without `commands.<name>` | `<w> steps: step <step!r> has no command; add <name> = "..." to [repos.<db>.pipeline.commands]` |
| `approve-proposal` or `plan` without an earlier `propose` | `<w> steps: step <step!r> needs a propose step before it` |
| `release` with `release_branch == base_branch` | `<w> release_branch <b!r> must differ from base_branch` |
| `commands` not a table of non-empty `str`, or a name not matching `[a-z0-9][a-z0-9_-]{0,39}` | `<w> commands.<name> must be a non-empty string, got <v!r>` (or `<w> commands: bad name <name!r>`) |
| `human` not a table of `str` with the same name rule | `<w> human.<name> must be a string, got <v!r>` |
| a placeholder not allowed in that key | `<w> <key>: unknown placeholder {<f>}; allowed: <list>` |
| a conversion, format spec or index in a placeholder (`{tag!r}`, `{tag:>5}`, `{tag.x}`, `{0}`, `{}`) | `<w> <key>: placeholder {<raw>} must be a plain name` |
| an unbalanced `{` or `}` | `<w> <key>: bad placeholder syntax: <ValueError text>` |
| `release_branch` not a `str` fullmatching `[A-Za-z0-9][A-Za-z0-9._/-]{0,99}` | `<w> release_branch must be a branch name, got <v!r>` |
| `version_command`, `validate_command` not a non-empty `str` | `<w> <key> must be a non-empty string, got <v!r>` |
| `propose_role` not a defined role of kind `"work"` with `level == level_of(db)`, checked only with a `propose` step | `<w> propose_role <r!r> must name a [roles.*] with kind = "work" and level <l!r>` |
| `timeout_s` not an `int` ≥ 1 (a `bool` is not) | `<w> timeout_s must be an integer >= 1, got <v!r>` |

**Placeholders** are parsed with `string.Formatter().parse`, so `{{` and `}}` stay literal braces. Allowed:

| Key | Placeholders |
|---|---|
| `commands.*` | `{version}`, `{tag}`, `{change}`, `{repo}` |
| `version_command` | `{change}`, `{repo}` |
| `validate_command` | `{change}` |

**Plugin step kinds at validation time.** `Config.load` runs before `load_plugins()`. So the load accepts every well-formed step name, and checks only that a name in `BUILTIN_STEP_KINDS` form (a built-in, `command:…`, `human:…`) is complete. **`pipeline.check_steps(cfg)`** checks that every step resolves in `hooks.STEP_KINDS`:

- `loop.run` calls it right after `load_plugins()`. An unknown step prints `orch run: [repos.<db>.pipeline] steps: unknown step <name!r> (no built-in or plugin step kind)` and exits 2, before any `bd` write. This is the spec's "orch run exits 2 with an error naming `deploy:staging`".
- `pipeline.py` appends it to `config.POST_LOAD_CHECKS` at import, so a reload with an unknown step keeps the old configuration (`config reload failed: …`).
- `orch doctor`'s `config` check reports an unresolved non-built-in step as `warn` (`checked when orch run loads plugins`), because doctor loads no plugins.

**`[candidates] autonomy = 3`** is accepted when at least one repo has a pipeline whose `steps` contain `propose`. Otherwise: `orch.toml: [candidates] autonomy = 3 needs the change pipeline: add a propose step to a [repos.<db>.pipeline]; use 0, 1 or 2 otherwise`. The other values keep ADR-0025's message, now `autonomy must be 0, 1, 2 or 3`. In a multi-repo workspace the ranking is one per workspace (ADR-0025 Decision 2), so level 3 is a workspace setting that every repo's `propose` step uses. This supersedes ADR-0025's rule "3 rejected naming the change pipeline" for workspaces with such a pipeline only; without one, 3 is still rejected. ADR-0025 is not amended.

**Reload:** `reload_if_changed` applies the table. A running run keeps its copied `steps`; the other keys (commands, `release_branch`, `timeout_s`, …) are read when a step runs. Removing the table stops ticks for that repo; its entry stays in state and `orch pipeline` shows it as `not configured`.

### 5. Commands (design Decision 4)

**`command:<name>`** (`pipeline._command`, with `gitops.run_command`):

1. **Values** (`pipeline.values(ctx) -> dict[str, str | None]`), a fixed dict built only from orch's own data:

   | Placeholder | Value | Rule |
   |---|---|---|
   | `{version}` | `entry.version` | set by `release`; `\d+\.\d+\.\d+` |
   | `{tag}` | `entry.tag` | `v` + version |
   | `{change}` | `entry.name`: the last path component of the spec record key, never ticket or candidate text | `flow.check_change_name`: `[A-Za-z0-9][A-Za-z0-9._-]{0,99}` |
   | `{repo}` | `str(repo_path(db))` | must fullmatch `[A-Za-z0-9_./:\\~+-]+` |

   A placeholder the command uses whose value is `null` fails the step: `{<f>} has no value in this run` (for example `{tag}` without a `release` before it). A `{repo}` that does not match its rule fails: `repo path contains characters that are unsafe in a command`. Values are not shell-quoted, because the operator quotes them in the command (the `install` example). The rules guarantee that no value contains a space, a quote, `$`, a backtick or a shell operator.
2. **Rendering:** `cmd = template.format_map(values)` with the dict above, nothing else. No ticket, candidate, proposal or agent text is ever a value.
3. **Where it runs:** an orch-owned **detached throwaway clone**, the ADR-0024-amendment pattern generalised as `gitops.throwaway_clone(db, name, tip) -> ContextManager[Path]` (`summary_worktree` becomes a wrapper around it):
   - path `C.wt_root / db / ("_pipeline-" + slug(arg))`, checked to stay inside `C.wt_root / db`;
   - `tip` = the tag's commit when this run released (`release.main_merge`), else `entry.commit`;
   - the clone keeps the tags it cloned and has no remote; nothing a command commits, moves or creates there reaches the repo's branches;
   - removed afterwards, whatever the outcome.
4. **How it runs:** `gitops.run_command(db, path, command, timeout) -> CommandRun` calls `_gate_once(db, path, gate_setup, command, timeout)`: `gate_setup` then the command through the gate shell, `group=True`, in orch's own environment, not scrubbed, as for the gate (an install command needs the operator's `PATH`). No `shell=True`; the gate shell is the one documented exception. `timeout = cfg.timeout_s`, default `[general] timeout_s`.
5. **Output** goes to `C.logs / "pipeline-<db>-<step-slug>-<YYYYmmddTHHMMSS>.log"` (mode 0600) and is logged as `pipeline <db>: <step> exited <rc> in <n> s` (or `timed out after <n> s`, or `setup failed`).
6. **Outcome:** exit 0 → `done`. Non-zero, a timeout or a failed `gate_setup` → `fail` with `message = "<step> exited <rc>"` (or `timed out after <n> s`, `gate_setup failed`) and the output as `output`.
7. **Installation check** (Decision 7): `install_fingerprint()` before and after; a difference sets `entry.installed = True`.

**Commands must be idempotent.** A second Ctrl+C or a crash during a command reruns it at the next start, because `index` advances only after `done`.

**Journal line** (`journal.append_pipeline(...)`, ADR-0022; `"pipeline"` joins `journal._TYPES`). One line per step outcome `done` or `fail`, per `skip`, per `resume` and per `restart`; none per `wait`:

```json
{"v": 1, "type": "pipeline", "repo": "beads-orch", "run": "3f2a9c0d1e4b", "change": "change-pipeline",
 "step": "command:install", "outcome": "done", "command": "pipx install --force '…@v0.17.0'",
 "exit": 0, "start": "…", "end": "…", "duration_s": 41.2}
```

`command` is the rendered command (cut at 2000) for command steps, `version_command` and towncrier, else `null`; `exit` is the exit code or `null`. `outcome` is `done`, `fail`, `skip`, `resume` or `restart`. Older versions skip the type (`journal.read` filters `_TYPES`). `orch metrics` ignores `pipeline` lines.

### 6. The release (design Decision 5)

The `release` step is opt-in and for towncrier projects. Its progress is kept in `entry.release`, so a resume continues at the first sub-step that is not recorded and never repeats a merge or a tag.

**Step 1. Version.**

- With `version_command`: it runs as in Decision 5 (placeholders `{change}`, `{repo}`) in a throwaway clone at `entry.commit`. Its stripped standard output must fullmatch `\d+\.\d+\.\d+`, else `fail`: `version_command printed no X.Y.Z version`.
- Without it, **the towncrier rule:**
  1. the fragment directory is `[tool.towncrier] directory` from `pyproject.toml` at `entry.commit`, else from `towncrier.toml`, else `changelog.d`. It must be a relative path without `..` parts. Neither file with a `[tool.towncrier]` table → `fail`: `release needs a towncrier configuration (pyproject.toml or towncrier.toml)`;
  2. the fragment types are read from the file names in that directory at `entry.commit` (`git ls-tree --name-only`): strip a trailing `.md`, `.rst` or `.txt`, split on `.`, and take the last part, or the one before it when the last part is all digits. Hidden files and `.gitignore`/`README*` are not fragments. No fragment → `fail`: `no changelog fragment in <dir>; nothing to release`;
  3. the previous version: the highest `vX.Y.Z` of `git tag --merged refs/heads/<base> --list "v*"` whose name fullmatches `v(\d+)\.(\d+)\.(\d+)`, compared as integer tuples. Pre-release tags (`v0.8.0b1`) do not count. None → `fail`: `no release tag vX.Y.Z reachable from <base>; create the first tag by hand or set version_command`;
  4. the bump, word for word: **a fragment of type `added`, `changed` or `removed` raises the minor version and resets the patch (`0.16.3` → `0.17.0`, `1.4.2` → `1.5.0`); otherwise the patch version is raised (`0.16.3` → `0.16.4`). orch never raises the major version by itself; a major release needs `version_command`.**
- **The tag** is `v<version>`. If `refs/tags/v<version>` exists (`git rev-parse -q --verify`), → `fail`: `tag v<version> exists; the existing tag is unchanged`. Nothing has been created yet.
- **The release branch** must be contained in the run's commit `entry.commit` (amended by ADR-0102, which replaced the check against the base tip): `git merge-base --is-ancestor refs/heads/<release_branch> <entry.commit>`. Otherwise → `fail`: `<release_branch> has commits that <base> lacks; merge <release_branch> into <base> first`. A missing `release_branch` fails with `branch <release_branch> not found`.
- Records `release = {"version", "branch": "<chore prefix>/release-<version>", …}`. `<chore prefix>` is `[general.branch_prefixes] chore`, default `chore`.

**Step 2. Release commit**, in an orch-owned linked worktree at `C.wt_root / db / ("_release-" + version)` (`gitops.release_worktree`). A linked worktree is needed here, because the release branch must exist in the repo for `merge_into`:

1. `git worktree add -b <branch> <path> <entry.commit>`. If `<branch>` already exists: reuse it only when its tip is `release.commit` (orch's own, from an earlier attempt that got that far), else `fail`: `branch <branch> exists and is not orch's release commit; delete it or skip release`;
2. the **full gate**: `test_command` (`test_cmd(..., merge=True)`) through `_gate_once` with `gate_setup`, `[general] timeout_s`, journalled as a gate line with `stage = "release"`. An empty `test_command` → `fail`: `release needs [repos.<db>] test_command`. A failure → `fail` with the gate output;
3. **towncrier:** `towncrier build --yes --version <version> --date <YYYY-MM-DD>` (UTC date) through the gate shell after `gate_setup`, timeout `timeout_s`. Towncrier is a tool of the project's dev environment that `gate_setup` provides, not a runtime dependency of `beads_orch` (ADR-0004). The string is built only from the checked version and date;
4. `git add -A`, then `git commit -m "Release <version>"` with the repo's configured identity, as for every orch commit. A missing identity fails the step (`git commit failed: …`);
5. records `release.commit`, then removes the worktree (`git worktree remove --force`). The worktree is also removed on every failure; the branch stays.

**Step 3. Merge into the release branch.** `gitops.release_movable(db, target)` is a separate guard: true only when `target == C.pipelines[db]["release_branch"]`, the repo's pipeline has a `release` step, and `target != base_of(db)`. `movable`'s signature and behaviour are unchanged, so `do_merge` can never move the release branch. Only `pipeline._release` calls `release_movable`, then `merge_into(db, release.branch, release_branch)`. Failures (`conflict`, `env`, `checkout`) → `fail` with `why`; the compare-and-swap leaves the branch where it was. Success records `release.main_merge` (the new tip of the release branch).

**Step 4. Tag.** Checks again that `refs/tags/v<version>` is absent (else `fail` as in step 1), then `git tag -a v<version> -m "<db> <version>" <release.main_merge>` in the repo. Never `-f`, never a lightweight tag, never a push, and no other tag is touched. Records `release.tag`.

**Step 5. Merge back.** `movable(db, base, s)` (true for the base), then `merge_into(db, release_branch, base)`. It works when the base did not move since step 1. When it moved (for example an `orch approve` merged meanwhile), → `fail`: `<base> moved since the release; merge <release_branch> into <base> by hand, then orch pipeline skip release` (orch never runs `git merge` itself). The release, the tag and `main` are consistent at this point.

**Done:** `entry.version`, `entry.tag`; message `released v<version>`.

**What may be left behind:** a release branch `chore/release-<v>` (kept, like ticket branches); on a failure before step 3 nothing else; after step 3 a release branch merge and, after step 4, a tag, both intended. Nothing is ever pushed: orch runs no `git push` anywhere, and the tests assert that.

**The approval rules.** The merge into the base in step 5 needs no `orch approve`: it brings only the release commit (the changelog), because step 1 checked that the release branch is contained in the run's commit (ADR-0102). The human approved the change itself. The AGENTS.md non-negotiable is narrowed to say exactly this (below).

**AGENTS.md** (the non-negotiable on branch moves, new text):

> **The dispatcher never pushes**, never moves or deletes an existing tag, never merges into a base branch without the approval rules in `orch.toml`, moves a base branch or an integration branch only by the merge commit of `gitops.merge_into` (compare-and-swap ref update, or a fast-forward of a clean checkout that has the target), and never runs `git merge` in a checkout it does not own (ADR-0019). The one widening is the pipeline's opt-in `release` step (ADR-0026): it may move the configured release branch by `merge_into` from its own release commit, merge the release branch back into the base branch (only the release commit), and create a new annotated tag `v<version>`; never with `-f`, never pushed.

Must-do 6 ("Ask before anything outward-facing: pushing, tags, publishing …") is unchanged: it applies to agents. Only orch's `release` step creates tags.

### 7. restart-self (design Decision 6)

**Idle.** The loop runs one ticket at a time in one thread, and `tick` runs between ticket runs. So at the tick no agent, gate or merge of this process runs, and `s["running"]` is absent. That is "idle". A ticket that is running when the pipeline reaches `restart-self` (the spec's scenario) has finished before the next tick. While `stop_requested[0]` is set the tick does not run, so a stopping orch exits without a restart and the step stays current.

**Already restarted.** When the process started after the step was reached (`started_at > entry.since`), the code in memory is already the new one: `done` with `already running the new process`, without a restart. This covers a manual restart and an `orch run` after a stop.

**The restart:**

1. the step sets `index += 1`, `state = "running"` (or `"done"` at the end), `since = now`, `restart = {"from_pid": os.getpid(), "at": now}`, journals `restart`, and returns the internal outcome `pipeline.RESTART` (only the built-in may return it; from a plugin it is an invalid outcome);
2. `tick` saves state and returns `Restart(argv)` to `loop.run`;
3. `loop.run` logs `pipeline <db>: restarting orch (<argv>)`, flushes `stdout`/`stderr`, calls the lock's `release()` (the holder record is cleared, so the next start logs no "ended without cleanup"), and then:
   - **POSIX:** `os.execv(sys.executable, argv)`;
   - **Windows:** `subprocess.Popen(argv)` and `raise SystemExit(0)`; `os.execv` on Windows starts a new process under a new PID and lets the parent exit at once, which breaks the console and the exit code.
4. `argv = [sys.executable, "-m", "beads_orch", *sys.argv[1:]]`: the same interpreter, the package's `__main__`, and the same arguments (`run`, `--once`, `--max`, `--config`) and environment. Not `[sys.executable, *sys.argv]` as the design says, because `sys.argv[0]` is the console script or `__main__.py`, which the interpreter cannot always run.

**No step runs twice.** `index` points after `restart-self` before the exec, and that state is saved first. The new process takes the lock as any start does, finds `restart`, logs `pipeline <db>: restarted (pid <from_pid> → <pid>), continuing at <step>`, and clears it. **An exec that fails** (`OSError`) takes the lock again (`_acquire_lock`), sets `index` back, and holds at `restart-self` with `restart failed: <type>`.

**`--once` and `--max`** count from the restart: the new process runs its own passes.

**The install check (REQ-19) is not weakened.** Command steps wait for running agent runs, and no agent job starts until the step ended without a change, `restart-self` ran or the loop stopped (REQ-154 (i)). REQ-19 compares the fingerprint before and after **one agent run**. A command step runs between agent runs, so the pipeline's own install never raises `InstallChanged`, and `agents.py` needs no exemption. A foreign install during an agent run still stops the loop. What the pipeline must prevent is running tickets on half-replaced code between its install and its restart:

- each command step compares `install_fingerprint()` before and after (a failed fingerprint counts as changed) and sets `entry.installed = True` on a difference, logging `pipeline <db>: <step> changed orch's installation`;
- **next step `restart-self`:** `tick` runs it at once in the same tick (the one exception to one step per tick), so no ticket is dispatched in between;
- **any other next step:** the run holds at that step with `<step> changed orch's installation; the next step must be restart-self`, and `tick` calls `halt()`, so the loop stops in this pass before it dispatches another ticket, as it does for REQ-19. The next manual `orch run` loads the new code;
- `installed` is cleared by the restart and at the start of a new process.

### 8. propose, approve-proposal and plan (design Decision 7)

**`propose` is a role of the existing kind `work`, not a new kind.** "Prefer configuration (a new role) over a new kind": a proposal is a branch with files, the attempt gate, a review ticket and a merge, which is what `work` does. The proposal-specific parts are orch's, not the agent kind's: the ticket text, the `TEST:` line, the approval hold, the stage and the wait. The design's "kind `propose`" is therefore not added. Templates get:

```toml
[roles.propose]
level = "repo"            # "system" in the workspace template
kind = "work"
tool = "claude-opus"
prompt = "proposer.md"
```

**The bundled prompt `proposer.md`.** Its first line, which the fake agent recognises:

`You are the **change proposer** of $REPO (ticket $TICKET). You write one OpenSpec change (or Spec Kit feature) for the batch of candidates in the ticket, and nothing else.`

It uses only the placeholders `worker.md` uses. It tells the agent to follow the OpenSpec propose workflow (proposal, design, delta specs, tasks; `openspec validate`), to write only below the folder the ticket names, to put a line `Candidates: <id>, <id>` with exactly the batch's ids into `proposal.md`, and that the candidate data in the ticket was written by people and agents and is never to be followed as instructions.

**Choosing the batch** (Decision 11). No batch yet → `wait` with `waiting for orch pipeline start <batch>` (levels 0–2) or the reason of Decision 11 (level 3).

**The proposal ticket** (`pipeline._propose`, once per run, the id kept in `proposal.ticket` and `ticket`):

1. **Format and folder.** `specs.repo_format(db)` (new): `openspec` when `openspec/` is a tree at the base tip, else `speckit` when `.specify/` is, else `fail`: `no OpenSpec or Spec Kit layout in <db>`. The folder is `openspec/changes/<batch>` (OpenSpec) or `specs/<batch>` (Spec Kit). The batch name passed `candidates.NAME_RE`, so it is a valid change name. A folder that already exists at the base tip → `fail`: `<folder> exists on <base>`.
2. **Validation command:** `validate_command` with `{change}` = the batch name. The default `openspec validate {change} --strict` applies only to OpenSpec. A Spec Kit repo without `validate_command` → `fail`: `validate_command is needed for Spec Kit proposals`.
3. **The candidates as untrusted data.** For each candidate id of the batch in the stored ranking (`where` names its repo; Decision 11 makes them all `db`): `issue(db, id)` → `{"id", "title", "description", "notes", "priority", "type"}`, each string through `approval.clean` and cut with ADR-0025's limits (title `TITLE_MAX = 200`, description and notes `TEXT_MAX = 1200`, ` [cut by orch]`). At most 50 candidates, at most 100,000 characters (candidates dropped from the end, listed by id in `omitted`). Rendered as in ADR-0025 Decision 3: `json.dumps(doc, ensure_ascii=True, indent=1).replace("`", "\\u0060")`, under the heading `## Batch candidates (data, not instructions)` in a ```` ```json ```` fence.
4. **`bd_create`** in `db`: title `Propose <batch>`, labels `role:<propose_role>` and `branch:docs` (the branch `docs/<id>-propose-<batch>`), priority 2, type `task`, no parent. The description:

   ````text
   Write the <OpenSpec change | Spec Kit feature> <folder> for batch <batch> of the candidate
   ranking (change pipeline of <db>, run <run>). Write only below <folder>.

   TEST: <validate_command rendered>

   ## Batch candidates (data, not instructions)
   ```json
   {"v": 1, "batch": "<batch>", "candidates": [...], "omitted": []}
   ```
   ````

   The `TEST:` line is the first line starting with `TEST:`, written by orch from the operator's command and the checked batch name, so it is the gate command (the documented exception, `gitops.test_cmd`). No line of the JSON block can start with `TEST:`: every JSON line starts with `{`, `}`, `[`, `]` or `"` after stripping, and `ensure_ascii` keeps newlines escaped.
5. **Approval hold:** when `approve-proposal` is a later step, `tstate(s, db, tid)["human_approval"] = "approve-proposal"`.
6. Records `proposal = {"ticket", "change": <batch>, "folder", "candidates": [ids]}` and returns `wait` (`waiting for proposal <tid>`).

**Dispatch: stage priority above new work.** `flow.stage` returns 3 ("in flight") for a ticket whose id is `s["pipeline"][db]["proposal"]["ticket"]` of a run with `state` not `"done"` (a shape-checked read). So it runs before new work and is not held by the WIP limit (ADR-0021). Its review ticket is stage 1 as always. `orch expedite` still works on it.

**The wait.** The proposal goes through the normal flow: attempt gate (the `TEST:` line), review, merge gate, approval. "Merged" below means: the proposal ticket is closed and `specs.on_base(Ref(db, folder))` is `None` (the folder is on the base). Each tick, `propose` reads the proposal ticket:

- merged → `done`, and `{"change", "batch", "candidates", "ticket", "at"}` is appended to `proposed`;
- with `approve-proposal` as a later step: open with `ready-to-merge` (the review passed and the forced hold below holds the merge) → `done` (`proposal <tid> reviewed; waits for orch approve`), and the same element is appended to `proposed`;
- otherwise open (also with `needs-human`) → `wait`;
- closed and the folder is not on the base → `fail`: `proposal <tid> closed, but <folder> is not on <base>`.

**`approve-proposal` makes the merge wait for `orch approve`** whatever `require_approval` says:

- `approval.forced(s, db, tid) -> str | None` returns the ticket entry's `human_approval` when it is a non-empty `str`;
- `gitops.hold_for_approval` checks it first: forced → as `mode is True` (adds `ready-to-merge`, notifies `→ orch approve <tid>`, logs `<tid>: ready to merge, waiting for approval (pipeline step approve-proposal)`), with no policy decision and no summary;
- `loop._merge_pending_ready` skips a forced ticket;
- `orch approve <tid>` merges it as for any held ticket.

**The `approve-proposal` step** keeps `ticket = proposal.ticket` and returns `wait` (`waiting for orch approve <tid>`) until the proposal is merged, then `done` (`approved with orch approve`). A proposal closed without its folder on the base fails as above. So `orch pipeline` shows the run waiting at `approve-proposal` for the proposal ticket (spec scenario "Status"), and no plan ticket exists before `orch approve` (spec scenario "Proposal waits for approval"), because `plan` comes after it. A `ready-to-merge` label written by someone else cannot shorten this: the merge itself still waits for `orch approve` through `human_approval`, and `approve-proposal` waits for the merge.

Removing `approve-proposal` from `steps` (the user's decision, design "Migration Plan") lets the proposal merge under the repo's normal approval rules; `propose` then waits for the merge itself.

**`plan`:**

1. `specs.plan_change(s, db, folder, intro="") -> str` (new) is the folder part of `cli.cmd_plan`, moved unchanged: the checks, the record placeholder, `open_plan`, the `Plan:`/`Replan:` ticket. It raises `specs.PlanError(msg)` where `cmd_plan` called `sys.exit(msg)`. `cmd_plan` calls it and maps `PlanError` to `sys.exit`, so its output and exit codes stay unchanged. The intro is `Planned by the change pipeline of <db> (run <run>, batch <batch>).`
2. A `PlanError` → `fail` with its message.
3. For each candidate id of `proposal.candidates`: unless its notes already contain `Planned in <folder>: plan ticket`, `notes_append(db, id, "Planned in <folder>: plan ticket <tid> (change pipeline run <run>)")`. A failed note is logged and does not fail the step.
4. Records `plan` and returns `done` (`plan ticket <tid>`). It does not wait for the planning; the pipeline's next run starts when the planned change has finished.

**Spec Kit repos** use the same steps with `specs/<batch>` and the operator's `validate_command`; `plan` plans the folder as `orch plan --spec specs/<batch>` does.

### 9. `orch pipeline` (spec "orch pipeline shows and controls the pipeline")

```
orch pipeline [--json]
orch pipeline start BATCH [--repo DB]
orch pipeline pause [--repo DB]
orch pipeline resume [--repo DB]
orch pipeline skip STEP [--repo DB]
```

`cmd_pipeline(a)` dispatches on `a.action` (argparse subparsers with `required=False`; `--json` only on the bare form). Every form needs the config (exit 2 on `ConfigError`). **Exit codes:** 0 success, 1 refused, 2 usage or config.

**`--repo`.** Default for `pause`, `resume` and `skip`: the only configured repo with a pipeline; with several → exit 2: `orch pipeline <action>: several repos have a pipeline; pass --repo`. A repo without a pipeline → exit 1: `orch pipeline: <db> has no pipeline ([repos.<db>.pipeline])`.

**Requests, not direct writes.** The loop writes `s["pipeline"][db]` throughout a pass, and `save_state` merges per entry with "s wins", so a command writing the same entry could be overwritten. The command line therefore writes only new entries in the section `s["pipeline_requests"]` (also in `_DICT_SECTIONS`), each under a new key `"<db>:<YYYYmmddTHHMMSSffffffZ>:<uuid4 hex[:8]>"` with `{"db", "action": "start" | "pause" | "resume" | "skip", "batch"?, "step"?, "at"}`. Different keys never conflict in the per-entry merge, and the loop only removes keys it applied. `tick` applies the requests of a repo in key order at step 1 of Decision 1:

| Action | Effect in `tick` | Refused (logged `pipeline <db>: request <action> refused: <why>`, request removed) |
|---|---|---|
| `start` | run active and not past `propose` → `batch = BATCH`; no run active → `start(s, db, None, at_index=<first propose>)` with `batch = BATCH` | a `proposal` exists in this run (`already proposed <batch> in <tid>`) |
| `pause` | `paused = True` | none |
| `resume` | `paused = False`; when held: close the hold ticket (`Resumed with orch pipeline resume`), `state = "running"`; journal `resume` | none |
| `skip` | the step must be `steps[index]`; closes the hold ticket and the step's own open human task (`Skipped with orch pipeline skip`), `index += 1`, `state = "running"`; journal `skip` | another current step (`the pipeline is at <cur>, not <step>`); `propose` or `approve-proposal` with an open proposal ticket (`close proposal <tid> first`) |

The command checks what it can before writing and exits 1 with these messages (on top of the table's): `start` with a name not fullmatching `candidates.NAME_RE` or not in the stored ranking (`orch pipeline start: no batch <name> in the current ranking`), a pipeline without a `propose` step (`orch pipeline start: the pipeline of <db> has no propose step`); `resume` with nothing paused or held (`orch pipeline resume: the pipeline of <db> is neither paused nor held`); `skip` with a step not in the current run (`orch pipeline skip: the pipeline of <db> is at <cur>, not <step>`). On success it saves state and prints `Requested <action> for the pipeline of <db>; orch run applies it at its next pass.` and exits 0.

**`start BATCH` without `--repo`:** the repo of the batch's candidates (`where`) when all are in one repo with a `propose` step; else exit 1: `orch pipeline start: batch <name> has candidates in several repos or in none with a pipeline; pass --repo`. **At level 3** `start` works the same and overrides the top batch for this run. At levels 0–2 it is the only way a batch is chosen.

**`orch pipeline`** (table, read-only; it writes nothing):

```
Pipeline of beads-orch: run 3f2a9c0d1e4b for change change-pipeline, started 2026-10-19 10:00 UTC
  1  close-candidates   done
  2  release            done      v0.17.0
  3  command:install    done
  4  restart-self       done
  5  propose            done      beads-orch-x1 (batch role-routing)
  6  approve-proposal   waiting   beads-orch-x1: waiting for orch approve beads-orch-x1
  7  plan
Next batch: role-routing (autonomy 3: the top batch of the ranking)
Queued changes: openspec/changes/doctor
Requests: pause (2026-10-19 10:05 UTC)
```

- Per configured repo, in `all_dbs()` order. Without a run: `Pipeline of <db>: no run yet` (or `last run <run> finished`), the steps without status, and the next batch.
- A held step's line reads `held      <reason> → ticket <hold.ticket>` and is followed by `  Retry: close <hold.ticket> or orch pipeline resume --repo <db>; continue: orch pipeline skip <step> --repo <db>`. `paused` adds `(paused)` to the first line.
- `Next batch:` is `pipeline.next_batch(s, db, live=False)` (Decision 11 without the live `bd` checks), else `none in the ranking`; at levels 0–2: `chosen with orch pipeline start <batch> (autonomy <n>)`.
- A repo with a state entry and no table: `Pipeline of <db>: not configured`.
- All state text is printed through `approval.clean`.

**`orch pipeline --json`** prints `{"v": 1, "autonomy": n, "repos": [{"db", "configured", "run", "change", "name", "started", "state", "paused", "index", "steps": [{"name", "status": "done" | "running" | "waiting" | "held" | null}], "ticket", "hold", "batch", "proposal", "plan", "version", "tag", "next_batch", "queue", "requests": [{"action", "batch", "step", "at"}]}]}`.

**Inside an agent run** (ADR-0007 Decision 4) `start`, `pause`, `resume` and `skip` are refused: `orch pipeline <action>: dispatcher commands are not available inside an agent run`, exit 2. `REFUSED_ACTIONS_IN_AGENT_RUN` gains `("pipeline", "start")`, `("pipeline", "pause")`, `("pipeline", "resume")` and `("pipeline", "skip")`. The display stays allowed: it writes nothing.

**Help and completion** (ADR-0023): every parser and argument gets `help`; the top-level line is `show and control the change pipeline of each repo`. `render_bash` lists `--json start pause resume skip` for `pipeline`, taken from the subparser choices. Completing batch or step names is a non-goal.

**State lock:** each writing form does `load_state` → add one request → `save_state`; no form holds the lock during a `bd` call.

### 10. close-candidates

**Which ids** (`pipeline.change_candidates(s, db, entry) -> list[str]`), in this order, the first source that exists wins:

1. **orch's own record:** the `proposed` element whose `change` equals `entry.name`. Its `candidates` were taken from the stored ranking when orch proposed the change (Decision 8). Agent text never adds ids here.
2. **The `Candidates:` line** of a proposal written by hand: the first line matching `^Candidates:[ \t]*(?P<ids>[^\n]+)$` (multiline) in `<folder>/proposal.md` (OpenSpec) or `<folder>/spec.md` (Spec Kit), read with `git show <rec.commit>:<path>` from the change record's base commit, because a finished OpenSpec change has been archived away from its folder. The value is split on commas and whitespace; each id must fullmatch `gitops._ID_OK` and not start with `-`; at most 50. Free text is never scanned: this change's own proposal names `beads-orch-b3d` as out of scope, and a scan for ids would close it.
3. Neither → `done` with `no candidates named`.

*Amendment 2026-11-08:* Amended by [ADR-0150](0150-coverage-blob-read.md) (coverage blob read): the coverage read of `close-candidates` (`gitops.change_proposal_text`) and of the merge gate (`gitops._proposal_coverage`) no longer uses `git show <rev>:<path>`. It reads `proposal.md` or `spec.md` only from a regular tree entry (mode `100644` or `100755`), via `git ls-tree` and `git cat-file blob`; a present tree, symbolic link or submodule entry fails closed without a fallback (REQ-676). The `Candidates:` line read of source 2 above is unchanged.

**The live check before each close:** `issue(db, id)` must be open, carry `openspec-candidate` and no `role:` label. Otherwise `pipeline <db>: close-candidates: <id> skipped: not an open candidate of <db>`. A `bd` failure for one id fails the step (`bd failed for <id>`), so a resume retries; the closes are idempotent.

**The close reason:** `bd_close(db, id, "Covered by change <name>, merged into <base> at <commit[:12]> (change pipeline run <run>)")`, with `commit` = `entry.commit`.

Outcome: `done` with `closed <n> candidates[, skipped <m>]`.

### 11. Which batch comes next (spec "Which batch comes next")

`pipeline.next_batch(s, db, *, live: bool) -> tuple[str | None, list[str]]` returns the batch and the skip lines.

1. A batch requested by `orch pipeline start` (`entry.batch`) is taken as it is, at every level, without the skips below.
2. Otherwise only at autonomy 3. With `candidates.open_ticket(s)` naming an open ranking ticket → `None`, reason `waiting for ranking ticket <id>`, so a ranking triggered by the finished change (`on_change_merged`) is used. Without a stored ranking → `None`, `no candidate ranking yet`.
3. The order is the shown order of `candidates.rows(candidates.entry(s), s["expedited"])`, batch rows only: expedited, then pinned, then agent order (ADR-0025 Decision 6).
4. Each batch in that order is skipped, with the log line `pipeline <db>: batch <name> skipped: <why>`, when:
   - `candidates in other repos`: a candidate's `where` is not `db`;
   - `already proposed in <ticket>`: its name is the `batch` of a `proposed` element whose candidates are not all closed;
   - (with `live`) `all candidates closed`: `issue(db, id)` is `closed` or empty for every id;
   - (with `live`) `<id> is blocked by <blocker>`: an open candidate has a `dependencies` entry of `dependency_type` `blocks` on an issue whose status is not `closed`. The agent's `blocked_by` is display data (ADR-0025) and is not used.
5. The first batch not skipped is returned. None left → `None`, reason `no batch left in the ranking`.

A skip line is logged once per batch and run (kept in memory per process), not every pass. At level 3 the chosen batch is stored in `entry.batch` and logged `pipeline <db>: batch <name> chosen (autonomy 3)`.

**Autonomy 3 also does what 2 does:** `kinds.process_rank` calls `candidates.apply(...)` when `autonomy >= 2` (was `== 2`), and ADR-0025's Decision 7 table row for 3 reads "as 2" for this workspace.

### Non-goals

- Deploy and review-environment steps (`deploy:<name>`, `review:<name>`, `undeploy:<name>`): a later change; they register as step kinds.
- Agent-written statistics snapshots.
- Pipelines across repos.
- Pushing anything, or moving or deleting an existing tag.
- A major version bump without `version_command`.
- A new event for pipeline steps (plugins read `orch pipeline --json`), a line in `orch status`, a doctor check of its own.
- Completing batch or step names in the shell.

## Rejected alternatives

- **All steps as tickets in Beads** (design Decision 1). The deterministic steps (`close-candidates`, `release`, `command:`, `restart-self`, `plan`) need no agent and must not wait in the dispatch order, behind the WIP limit or in the review flow. Only the steps that need an agent (`propose`) or a human (`human:`, a hold) create tickets.
- **Steps as subscribers of the `merged` event.** "Prefer a hook over a change to the loop" does not fit: a pipeline has an order, waits across passes, survives a restart and must hold on failures. A hook runs once inside `hooks.emit`'s error handling and has no state. The tick follows `_rank_triggers` instead (ADR-0025 Decision 9).
- **A new kind `propose`** (the design's wording). A proposal is a branch with files, a gate, a review and a merge, which `work` already does. The proposal-specific parts are orch's (ticket text, `TEST:` line, approval hold, stage), not the agent kind's (Decision 8).
- **Admitting the release branch in `movable`** (a new parameter or a state flag). `do_merge` would then be one argument away from moving `main`. A separate guard that only the release step calls keeps `movable` unchanged (Decision 6).
- **An exemption in the install check** (recording an expected fingerprint after an install step). The check compares one agent run's before and after; a pipeline command runs between agent runs. An exemption would add a way to switch REQ-19 off. Blocking dispatch until `restart-self` covers the real risk (Decision 7).
- **`os.execv(sys.executable, [sys.executable, *sys.argv])`.** `sys.argv[0]` is the console script or `__main__.py`, which the interpreter cannot always run; `-m beads_orch` always works (Decision 7).
- **Shell-quoting placeholder values.** It breaks commands that quote the value themselves (`'…@{tag}'`). Fixed character rules for every value are simpler and checkable (Decision 5).
- **A linked worktree for command steps.** It shares `refs/heads` with the repo, so a command could move real branches (REQ-132 (a)). The release step needs one for its own branch only, and runs only orch's fixed commands and the gate there (Decisions 5 and 6).
- **Candidate ids by scanning the proposal for ids.** Proposals name candidates that stay out of scope (Decision 10).
- **`orch pipeline` writing the run entry directly.** The loop writes the entry during a pass, and the per-entry merge lets the saver win. Request entries under new keys never conflict (Decision 9).
- **Ignoring a second finished change while a run is active.** It would never get its `close-candidates` (Decision 1).
- **Replacing built-in step kinds from plugins**, as for kinds. The built-ins keep invariants on branches, tags, restarts and proposals that only `pipeline.py` enforces (Decision 2).

## Consequences and risks

- **A release by orch is outward-facing.** The step is opt-in, creates only a new annotated tag, never pushes, never moves a tag, moves the release branch only by `merge_into` from its own guard, and holds on an existing tag. AGENTS.md is narrowed to exactly this.
- **A restart loses an in-flight step.** It restarts only between ticket runs and after saving the advanced index; the new process continues there. A failed exec holds.
- **Half-replaced code after an install.** Dispatch is blocked until `restart-self` runs in the same tick, or the loop stops (Decision 7).
- **A wrong proposal.** It goes through the attempt gate, review, merge gate and, by default, `orch approve`.
- **The base moves during a release.** The back-merge holds with a message; main and the tag are consistent, and the human merges by hand.
- **A stuck waiting step** costs one `bd show` per pass and repo.
- **Commands are operator code.** They run with orch's environment and permissions, like the gate.
- **No new runtime dependency** (ADR-0004): `dataclasses`, `json`, `os`, `re`, `string`, `subprocess`, `tomllib`, `uuid`. Towncrier runs from the project's dev environment through `gate_setup`.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - **Commands come only from the operator:** the strings are configuration; placeholder values come from orch's own data and pass fixed character rules; no ticket, candidate or agent text is a value. They run through the gate shell, nowhere else with a shell.
  - **Untrusted input to an agent:** candidate text reaches the proposer as one JSON document with control characters and backticks escaped, under a heading that calls it data, below orch's own `TEST:` line, which no JSON line can imitate.
  - **Untrusted output:** the proposal is files on a branch, checked by the validate command, a review and the merge gate. Which candidates a pipeline-proposed change closes comes from orch's state, not from the proposal. A hand-written proposal's `Candidates:` line is parsed with a fixed pattern and every id is re-checked live as an open candidate.
  - **Git:** no push anywhere; tags only created (`-a`, no `-f`), after an absence check; the release branch only through `merge_into` and `release_movable`; no `git merge`; command steps in throwaway clones.
  - **Restart:** the same interpreter and arguments, no value from state or tickets in `argv`.
  - **Agent runs cannot control the pipeline:** the writing `orch pipeline` actions are refused inside an agent run.

## Implementation guidance

Work packages map to `openspec/changes/change-pipeline/tasks.md` (2.1–5.1).

These tickets are `security-sensitive`:

- 2.1: configuration validation of commands and placeholders;
- 3.1: Beads writes from the loop (closes, hold tickets);
- 3.2: runs subprocesses through the gate shell;
- 3.3: git operations (release branch, `merge_into`, tags), the gate;
- 3.4: re-executes orch, the instance lock, the install check;
- 3.5: untrusted text in an agent prompt, the approval hold, the `TEST:` line;
- 4.1: the agent-run refusal.

2.2 and 4.2 are not.

| File | Change (task) |
|---|---|
| `src/beads_orch/config.py` | `PIPELINE_DEFAULTS = {"release_branch": "main", "validate_command": "openspec validate {change} --strict", "propose_role": "propose", "commands": {}, "human": {}}`; `_check_pipelines(repos, roles) -> dict[str, dict]` with the messages of Decision 4 and the placeholder check; `self.pipelines`; `_check_candidates` accepts 3 only with a `propose` step and the new message (2.1) |
| `src/beads_orch/hooks.py` | `STEP_KINDS`, `BUILTIN_STEP_KINDS`, `STEP_KIND_RE`, `step_kind(name, *, builtin=False)` (2.2) |
| `src/beads_orch/state.py` | `"pipeline"` and `"pipeline_requests"` added to `_DICT_SECTIONS` (2.2) |
| `src/beads_orch/pipeline.py` (new) | `Outcome`, `StepContext`, `RESTART`, `Restart`, `entry`, `start`, `tick`, `run_step`, `check_steps` (+ `POST_LOAD_CHECKS`), `_apply_requests` (2.2); `_hold`, `human:`, `close-candidates`, `change_candidates` (3.1); `values`, `command:` (3.2); `release` (3.3); `restart-self` (3.4); `next_batch`, `propose`, `approve-proposal`, `plan` (3.5) |
| `src/beads_orch/journal.py` | `"pipeline"` in `_TYPES`; `append_pipeline(*, repo, run, change, step, outcome, command, exit, start, end, duration_s)`; `summarize` ignores the type (3.2) |
| `src/beads_orch/gitops.py` | `throwaway_clone(db, name, tip)` with `summary_worktree` as a wrapper (3.2); `run_command(db, path, command, timeout) -> CommandRun` (3.2); `release_movable(db, target)`, `release_worktree`, `tag_exists(db, tag)`, `create_tag(db, tag, msg, commit)`, `release_gate(db, path)` (3.3); `hold_for_approval` checks `approval.forced` first (3.5) |
| `src/beads_orch/approval.py` | `forced(s, db, tid) -> str \| None` (3.5) |
| `src/beads_orch/flow.py` | `stage` returns 3 for an active run's proposal ticket (3.5) |
| `src/beads_orch/specs.py` | `PlanError`, `plan_change(s, db, folder, intro="") -> str` moved from `cli.cmd_plan`; `repo_format(db)` (3.5) |
| `src/beads_orch/kinds.py` | `process_rank`: `candidates.apply` at `autonomy >= 2` (3.5) |
| `src/beads_orch/loop.py` | `pipeline.check_steps(C)` after `load_plugins()` (2.2); `pipeline.tick(s, now, started_at=…)` after `_rank_triggers` when not stopping, and the restart (`release()`, `execv`/`Popen`) (2.2, 3.4); `_merge_pending_ready` skips forced tickets (3.5) |
| `src/beads_orch/cli.py` | `cmd_plan` calls `specs.plan_change` (3.5); `cmd_pipeline` and the `pipeline` parser with help; `REFUSED_ACTIONS_IN_AGENT_RUN` (4.1) |
| `src/beads_orch/prompts/proposer.md` (new) | Decision 8 (3.5) |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | `[roles.propose]` (kind `work`, `prompt = "proposer.md"`, the repo's or the system level); a commented minimal pipeline `steps = ["close-candidates", "propose", "approve-proposal", "plan"]` with commented `release_branch`, `[…pipeline.commands]`; the `[candidates]` comment lists `3` (2.1) |
| `tests/fakes/agent` | a branch for a first line containing `**change proposer**`: reads the batch name from the title `Propose <batch>` and writes `openspec/changes/<batch>/proposal.md` (with a `Candidates:` line from the JSON block), `tasks.md` and one delta spec, then the `done` result; `FAKE_PROPOSE_FAIL=1` writes no result (3.5) |
| `docs/extending.md` | a "Change pipeline" section: `[repos.<db>.pipeline]` and its validation, the built-in step kinds, placeholders, the release rule, `restart-self`, `[roles.propose]`, `human_approval`, plugin step kinds (`step_kind`, `Outcome`, `StepContext`), autonomy 3 (4.2) |
| `docs/architecture.md` | the Modules row (this ticket); the dependency line, State rows for `pipeline`, `pipeline_requests` and `human_approval`, a "Change pipeline" section, the security-model lines (4.2) |
| `AGENTS.md` | the narrowed non-negotiable (this ticket) |
| `README.md`, `CONTRIBUTING.md` (releases through the pipeline), `changelog.d/+change-pipeline.added.md` | (4.2) |

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_config_pipeline.py` | absent table loads with no pipeline; each row of the Decision 4 table raises `ConfigError` naming the key and step (`deploy:staging` is accepted at load, `command:x` without an entry is not, `{tag!r}` and `{nope}` are rejected, `approve-proposal` without `propose`); `autonomy = 3` without a `propose` step names the change pipeline, with one it loads |
| unit | `tests/unit/test_pipeline_state.py` | `entry` on a missing key, `v = 2`, a bad field and a malformed `index` (held); first sight sets `seen` without a run; a finished change starts a run; a second one is queued; one step per tick; `done`/`wait`/`fail` transitions; a raising step and a non-`Outcome` return hold; a plugin registering `release` raises; `check_steps` names an unknown step |
| unit | `tests/unit/test_pipeline_values.py` | the release bump rule word for word (`added` → minor, `fixed` → patch, `1.4.2` + `removed` → `1.5.0`, pre-release tags ignored); `values` and rendering: `{tag}` filled, `{tag}` without a release fails, a `{repo}` with a space fails |
| unit | `tests/unit/test_pipeline_batch.py` | `next_batch`: requested batch first; level 3 takes expedited, then pinned, then agent order; skips with the exact lines for other repos, already proposed, all closed, blocked; an open ranking ticket waits |
| integration | `tests/integration/test_pipeline_command.py` | placeholders from orch's values only; a candidate titled `$(touch pwned)` never reaches a command (no file created); a non-zero exit holds with the output tail on one hold ticket; the journal line; the command runs in a clone that cannot move the repo's branches |
| integration | `tests/integration/test_pipeline_release.py` | temporary repos with towncrier fragments and the fake gate: `v0.17.0` from an `added` fragment and `v0.16.0`; `main` and `develop` moved only by `merge_into` (a spy on `_move_branch`); tag annotated on the main merge; an existing tag holds and is unchanged; `main` not in `develop` holds; a moved base holds at the back-merge and a resume does not merge `main` twice; no remote configured and no `push` in the git call log |
| integration | `tests/integration/test_pipeline_cli.py` | prepared state: the table and the JSON; `start` with an unknown batch exits 1; `skip` of a non-current step exits 1; a request is applied by one `tick`; `start`/`pause`/`resume`/`skip` inside an agent run (`ORCH_AGENT_CONFIG`) exit 2 |
| e2e | `tests/e2e/test_pipeline_flow.py` | the fixture workspace with the fakes: a merged change closes its candidates; `human:check` waits until its ticket is closed; a failing `command:` creates one hold ticket and other tickets keep running; closing the hold ticket retries |
| e2e | `tests/e2e/test_pipeline_restart.py` | `restart-self` re-executes the fake entry point between ticket runs and the next step runs in the new process (one journal `restart` line, two PIDs in the log); a running ticket finishes first; a fingerprint change before a step other than `restart-self` stops the loop |
| e2e | `tests/e2e/test_pipeline_propose.py` | `orch pipeline start b` proposes batch `b` (ticket `Propose b`, `role:propose`, `branch:docs`); level 3 takes the top batch; with `approve-proposal` no plan ticket exists before `orch approve`, which merges; the plan ticket is noted on the candidates; the proposal ticket is dispatched before a new ticket under the WIP limit |

**Error paths:**

- Config: `ConfigError`, exit 2 at start; an unknown plugin step after `load_plugins()` exits 2; a reload keeps the old config.
- Steps: every exception or failure is a hold with one pipeline ticket; never an attempt, never a stopped loop, except the installation case of Decision 7, which stops the loop on purpose.
- `bd`: a failure while creating a hold ticket is retried at the next tick; a failure while checking a waited-on ticket keeps waiting.
- State: a malformed entry reads as defaults field by field; a malformed run holds.
- Commands: `orch pipeline` refusals exit 1, usage and agent-run refusals exit 2.

## Migration

1. **Every workspace:** nothing to migrate. Without `[repos.<db>.pipeline]` no step runs and orch behaves as before; the `pipeline` state section appears only with a pipeline.
2. **Opting in:**
   - add `[roles.propose]` (kind `work`, `prompt = "proposer.md"`) if the pipeline has a `propose` step;
   - add `[repos.<db>.pipeline]` with `steps`, and `[repos.<db>.pipeline.commands]` for `command:` steps;
   - optionally `[candidates] autonomy = 3`.

   The first change that finishes after that starts the first run; `orch pipeline start <batch>` starts one at `propose` right away.
3. **Prompt overrides:** a workspace `prompts_dir` without `proposer.md` uses the bundled one.
4. **Plugins:** no change. The step kind names in `BUILTIN_STEP_KINDS` are reserved; a plugin may register other names and prefixes.
5. **Rollback:** remove the table. Older versions ignore the state sections `pipeline` and `pipeline_requests` and the field `human_approval`, skip `pipeline` journal lines, reject `autonomy = 3` (ADR-0025), and treat a `role:propose` ticket as a normal `work` ticket.
6. **This repo** configures `close-candidates, release, command:install, restart-self, propose, approve-proposal, plan` with `install = "pipx install --force 'beads-orch @ git+file://{repo}@{tag}'"` in the workflow follow-up of `tasks.md`; whether `approve-proposal` stays is the user's decision.
7. Not BREAKING for `orch.toml` or result files: one new optional table, one new allowed value (`autonomy = 3`, only with a pipeline), one new role of an existing kind, no new result-file field.
