# ADR-0103: A release pipeline per repo, started by a human, a step or a flagged merge

Status: Accepted · Date: 2026-11-03 · Candidate `beads-orch-8cs4` · Spec `openspec/changes/release-pipeline` · Amends [ADR-0026](0026-change-pipeline.md) (a second pipeline kind; Decisions 1, 6, 7 and 9 apply per kind; `release` in the change pipeline is deprecated, not removed), [ADR-0050](0050-release-step-holds.md) (its rules apply to the release kind) and [ADR-0073](0073-followup-at-release.md) (follow-ups are versioned by containment) · Builds on [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (`merge_into`), [ADR-0023](0023-orch-doctor-and-check-registry.md) (doctor, help texts and completion), [ADR-0052](0052-merge-queue.md) (target claim; release steps 3–5 run under it), [ADR-0082](0082-gate-command-field.md) (issue metadata helpers), [ADR-0086](0086-layered-config.md) (configuration key catalog) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0118](0118-propose-free-slot.md) (D7): release after propose in the change pipeline no longer accepted (warning, then skip); [ADR-0129](0129-event-reactions.md) (D6): release-trigger subscriber is the one writer of the trigger, after the close; [ADR-0140](0140-merge-service-rest.md) (D4): release sub-steps 3 and 5 run through the merge service; run records merged_back; [ADR-0145](0145-flag-propagation.md) (D6): orch also carries the release flag from candidates and bug-batch members; [ADR-0151](0151-refuse-propose-early.md) (D7): release after propose in the change pipeline refused at load.

## Context

The change pipeline of [ADR-0026](0026-change-pipeline.md) is one state machine per repo in `src/beads_orch/pipeline.py`. The release (`release`, `command:install`, `restart-self`, `follow-up`) is a set of its steps, so a release happens only as part of a change run.

Observations (proposal "Why"):

- **Releases are made by editing `orch.toml` at the right moment.** Since 2026-10-29 (user decision) orch does not release after every change. To release, the supervisor puts `release`, `command:install` and `restart-self` back into `[repos.beads-orch.pipeline] steps` before the chosen change merge and takes them out after that run's release. The `orch.toml` history shows the round trip for each of the last releases:
  - `2eadebe6` / `6f7e76a1` for v0.46.0;
  - `b1e62988` / `17dc212a` for v0.47.0;
  - `1dca44b5` / `83b251e6` for v0.48.0, which was "finished by hand" (comment in `orch.toml`, 2026-11-03).
- **The timing goes wrong.** The candidate reports that 0.47.0 was held for 4 hours at the merge back. **This figure is reported by the candidate and was not measured** for this ADR. Bug `beads-orch-utbq` (2026-10-31): a run started with `command:install` but without `restart-self` held at `follow-up` and stopped `orch run`. A run keeps the step list of its start, so a late edit does not reach a running run.
- **A release cannot be started on its own.** `orch pipeline start <batch>` starts a run at `propose`. There is no way to release what is on `develop` without a change merge.
- **A release hold holds the next change.** One state machine per repo runs the release and the proposal of the next batch one after the other. While `release` is held, `propose` and `plan` wait (the candidate, item 5).
- **User input of 2026-11-02:** a separate release pipeline that can be started at any time. The change pipeline and any merge can trigger it, and a release-after-merge flag on a ticket triggers it. The user expedited the candidate together with `beads-orch-qgqn` (ADR-0097).

**No saving is claimed.** This ADR claims no time saving and no fewer holds. It gives the release its own state machine and triggers. The Workflow follow-up of `openspec/changes/release-pipeline/tasks.md` checks for the next two releases that no `orch.toml` edit was needed, that `orch release` named what requested each run, and that the change pipeline proposed or planned while the release run ran or held.

This ADR takes the candidate `beads-orch-8cs4`.

Code facts the decisions rely on:

- The state entry `s["pipeline"][db]` holds `run`, `commit` (the base tip at run start), `steps` (copied at start), `index`, `state`, `hold`, `version`, `tag`, `release`, `installed`, `restart`, `paused`, `close_check`, `unreleased` and more.
- Requests from `orch pipeline` go into `s["pipeline_requests"]` with keys `<db>:<time>:<hex>`; `_apply_requests` applies them. `_tick_repo` applies the requests, checks the start condition (finished spec records) and the hold, then runs one step. `tick` does this for every repo with a pipeline. A `Restart` makes the loop re-execute orch; `note_start`, `restart_cancelled` and `restart_failed` fix the entry afterwards.
- The step kinds `release`, `command:`, `restart-self` and `follow-up` are registered in `hooks.STEP_KINDS`. They read the run's values from the entry (`values(ctx)`) and the repo's table from `C.pipelines[db]`. A `command:` step waits for running agent runs through a per-repo agent hold (`release_agent_hold(db)`, REQ-154 (i)).
- `follow-up` files an `(unreleased)` ticket in a run without a tag and records it in `e["unreleased"]`; a run with a tag versions every recorded ticket (`_follow_up_version`, ADR-0073).
- `gitops.do_merge` merges a ticket into the base, or into an integration branch for a ticket below a change (`change_epic`). `specs._change_merge` and `specs._finish` finish a change record; the change ticket is the record's `epic` (ADR-0041), and `_finish` closes it. A change merged through its integration branch closes its epic in `gitops._finish_change_merge` → `_after_merge`, not in `_finish`; the release trigger is written in `_after_merge` for both (see Decision 6).
- `beads.set_metadata`, `unset_metadata`, `read_back_metadata` and `metadata_support(db)` exist for the gate command field (ADR-0082).
- `orch.toml` of this repo, 2026-11-03: `[repos.beads-orch.pipeline] steps = ["close-candidates", "follow-up", "propose", "plan"]`.

Goals:
- a release that can be started at any time, needs no `orch.toml` edit, and releases what is on the base branch;
- triggers: a human, a change-pipeline step, and a flag on any ticket;
- a held or paused release does not hold the change pipeline, and the reverse;
- old configurations keep working.

Non-goals: pushes; removing release steps from the change pipeline; schedules or delays; release pipelines across repos.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/release-pipeline`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/release-pipeline). The ADDED requirements have the reserved ids REQ-510..REQ-520, in spec order, each with class `spec` in the Requirement index. No existing requirement changes its text.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-510 | The release pipeline is configured per repo | release-pipeline | ADDED |
| REQ-511 | A release run starts on request | release-pipeline | ADDED |
| REQ-512 | A release run releases the base branch at its start | release-pipeline | ADDED |
| REQ-513 | A release run versions the unreleased follow-ups | release-pipeline | ADDED |
| REQ-514 | The release-after-merge flag | release-pipeline | ADDED |
| REQ-515 | A flagged merge requests a release once | release-pipeline | ADDED |
| REQ-516 | Release holds stay out of the change pipeline | release-pipeline | ADDED |
| REQ-517 | orch release shows the release pipeline | release-pipeline | ADDED |
| REQ-518 | The trigger-release step requests a release | change-pipeline | ADDED |
| REQ-519 | Release steps in the change pipeline are deprecated | change-pipeline | ADDED |
| REQ-520 | A follow-up names the release that already contains its change | change-pipeline | ADDED |

The new risk is R-202 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-510..REQ-520 and adds R-202 to the risk register and the threat model.

## Decision

### Decision 1: A second pipeline kind in the same state machine

`pipeline.py` gets a small descriptor `Kind` with two values, `CHANGE` and `RELEASE`. Each names:

| Field | `CHANGE` | `RELEASE` |
|---|---|---|
| state section | `pipeline` | `release_pipeline` |
| requests section | `pipeline_requests` | `release_requests` |
| config tables | `C.pipelines` | `C.releases` |
| log prefix | `pipeline <db>` | `release <db>` |
| hold ticket title | `Pipeline of <db> held at <step>` | `Release pipeline of <db> held at <step>` |
| journal line type | `pipeline` | `release-pipeline` |

`entry`, `_tick_repo`, `_apply_requests`, `_check_hold`, `_begin`, `note_start`, `restart_cancelled` and `restart_failed` take the kind. `Restart` carries it.

The agent hold of `command:` steps is keyed by `(db, kind)`. Otherwise the change tick of a repo would release the hold a release `command:` step is waiting for.

`tick` runs per repo first the change pipeline, then the release pipeline: at most one step of each per pass, and a `Restart` from either ends the pass. The release kind has no start condition from spec records, no early run, no batch and no `in_flight`. Its start comes from requests and triggers (Decision 3).

Rejected:
- **A separate module with a copy of the state machine:** holds, resume, close checks and the restart would exist twice and drift apart.
- **A second entry key inside `s["pipeline"]`** (for example `"<db>/release"`): `pipeline_repos`, `note_start` and older orch versions iterate that section by repo and would misread it.

### Decision 2: `[repos.<db>.release]` holds the release keys (REQ-510)

The table has these keys:
- `steps`, required: a non-empty list that contains `release`;
- `commands` and `human`, as in the pipeline table;
- `release_branch` (default `main`, must differ from `base_branch`);
- `version_command`;
- `timeout_s`.

Allowed step kinds: `release`, `command:`, `human:`, `restart-self`, `follow-up`, and plugin kinds. `close-candidates`, `propose`, `approve-proposal`, `plan` and `trigger-release` are refused with `<step> is not allowed in the release pipeline`. The change pipeline's order checks apply unchanged: `command:install` directly before `restart-self` (`beads-orch-utbq`), and `follow-up` after `release`. Command placeholders are only `{version}`, `{tag}` and `{repo}`. A release run has no change, so `{change}` is refused at load instead of holding at run time.

The `release` step reads `release_branch`, `version_command` and `timeout_s` from the table of the pipeline kind that runs it. A deprecated in-pipeline `release` keeps reading `[repos.<db>.pipeline]`.

A Feature `release-pipeline` (since the version that ships this change, keys `repos.*.release`) is registered in `pipeline.py`. Its `check` gives the deprecation warning of Decision 7 to `orch doctor`. The new keys get catalog entries in `confkeys.py` (ADR-0086).

Rejected:
- **More keys in `[repos.<db>.pipeline]`** (for example `release_steps`): the release keys would stay mixed with the change keys, and the release pipeline could not exist without a change pipeline.
- **Inferring the release steps from the change steps:** that is the hidden coupling this change removes.

### Decision 3: Requests and triggers, coalesced into at most one pending run (REQ-511, REQ-518)

There are two inputs, both plain state written per key, so `save_state`'s per-entry merge keeps writers in different threads apart (ADR-0026, `state._DICT_SECTIONS`):

- **`release_requests`**, keys `<db>:<time>:<hex>`, written by `orch release start|pause|resume|skip`. Same shape and checks as `pipeline_requests` (`action`, `db`, `step`, `at`).
- **`release_triggers`**, keys `<db>:<source>`. `<source>` is a ticket id, or `run:<change run id>` for `trigger-release`. The value is `{"db", "source", "after": <spec record key> | null, "at"}`. A key that already exists is not written again, so a ticket requests at most once (REQ-515). They are written by `gitops._after_merge` (every merge of a flagged ticket or change epic), `specs._finish` (a change closed without a change merge) and the `trigger-release` step. Those sit below `pipeline` in the import order or inside it, and write plain state, as `flow.stage` reads plain state today.

The new change-pipeline step `trigger-release` writes the trigger `<db>:run:<run>` with `after = null` and is `done` with `release requested`.

The release tick handles them in this order:
1. It applies the requests.
2. It collects the ready triggers: `after` is null, or `s["specs"][after]["done"] is True`. A trigger whose record no longer exists is dropped with a log line. Ready triggers are deleted, and their sources are added to `pending.by` (a sorted, unique list, at most 20; `pending.at` is the first one).
3. With no active run and a pending request, it starts a run (`_begin` with the release kind). The run's `by` is `pending.by`, and `pending` is cleared.

`orch release start` puts the source `orch release start` into `pending`. A request during an active run stays pending until the run is done. A held run keeps its pending request, so a resumed or skipped run is followed by one more run. That run releases nothing when nothing new was merged (REQ-286).

Rejected:
- **A delay** ("wait N minutes for more flags"): a wall-clock knob the specs cannot state, and Decision 4 already makes a second run cheap.
- **Joining a request into an active run before its `release` step:** the run's commit is fixed at its start (Decision 4), so the joined merge would not be released.
- **Counting requests:** two pending requests would give two runs for one set of merges.

### Decision 4: A run releases the base tip at its start (REQ-512)

`_begin` sets `commit = rev-parse refs/heads/<base>` for the release kind, as for the change kind. So the `release` step builds from every fragment merged until the run started, with the existing sub-steps, holds and logs:
1. version;
2. release gate and changelog;
3. merge into the release branch;
4. tag;
5. merge back, following a moved base (REQ-285).

Steps 3–5 still run under the target claim (ADR-0052). "Nothing to release", the skipped `{tag}` commands and the skipped restart (REQ-286), and the kept tag on skip (REQ-287) are unchanged. They now apply to the release kind as well.

*Amendment 2026-11-06:* amended by [ADR-0140](0140-merge-service-rest.md) Decisions 1 and 2: sub-steps 3 and 5 run through the merge service, and the run records the merge-back commit as `merged_back`.

Rejected: **releasing the base tip at the `release` step instead of the run start.** The merge back already handles a moved base, and moving the commit would change REQ-285's tested behaviour for both kinds.

### Decision 5: Follow-up versioning by containment (REQ-513, REQ-520)

A run's `follow-up` step, of either kind, versions a recorded `(unreleased)` ticket only when the record's `commit` is an ancestor of the run's tag (`git merge-base --is-ancestor <commit> <tag>`). A record without `commit` (written before this change) counts as contained, as today. Records that are not contained stay recorded.

The change kind's `follow-up` step, in a run without a tag, looks for the tags `v<x>.<y>.<z>` that contain the run's commit (`git tag --contains`). If there is one, it titles the ticket with the lowest such version and does not record it. Otherwise it files `(unreleased)` and records `{"ticket", "name", "run", "commit"}`.

The records stay in the change entry (`s["pipeline"][db]["unreleased"]`). The release tick updates only that field, through one helper, after the change tick of the same pass.

This is needed because the two pipelines now run at the same time. A change merged after a release run started could otherwise be versioned with a tag that does not contain it. And a change released before its own `follow-up` step ran would stay `(unreleased)` until the next release.

Known limit: the change run's commit is the base tip when the change run starts. When another merge lands between the change merge and that start, and a release is cut exactly between them, the ticket stays `(unreleased)` and is versioned by the next release. The candidate accepts follow-up versioning as bookkeeping; no work is lost.

Rejected:
- **Moving the records into the release entry:** a repo with a deprecated in-pipeline release has no release entry.
- **Ordering the pipelines** (the release waits for the change run's `follow-up`): that is the coupling Goal 3 removes.

### Decision 6: The flag is issue metadata, set only through `orch release after` (REQ-514, REQ-515)

**Amendment (2026-11-06, `beads-orch-s7a3`):** [ADR-0129](0129-event-reactions.md) makes the subscriber `release-trigger` the one writer of the trigger, after the ticket's close (from `UnitMerged`, or `UnitClosed` outcome `finished` for a change closed without a change merge); `gitops._after_merge` and `specs._finish` no longer write it.

**Amendment (2026-11-07, `beads-orch-ajoz`):** [ADR-0145](0145-flag-propagation.md) lets orch carry the flag as well: it is set by `orch release after` or carried by orch to a change ticket from an open candidate of its batch and to a bug batch epic from a member.

`orch release after <id> [--repo R] [--off]` checks four things: the ticket's repo has a release pipeline; the ticket is open; `metadata_support(db)` is true; the command does not run inside an agent run (`REFUSED_ACTIONS_IN_AGENT_RUN` gets `("release", "start")`, `("release", "after")`, `("release", "pause")`, `("release", "resume")` and `("release", "skip")`). Then it runs `set_metadata(db, id, "release_after_merge", "true")` and reads it back, or `unset_metadata` with `--off`.

Evaluation reads only the string `"true"` or the JSON boolean `true` (real bd stores a bare `release_after_merge=true` as a boolean; the read-back after `orch release after` accepts both too); every other value is false:
The trigger is written in one place: `gitops._after_merge`, the epilogue that `do_merge` (ticket path), `finish_merged` (crash recovery) and `_finish_change_merge` (change merge) share. It runs only after `merge_into` succeeded and before the ticket's close, so a failed merge writes nothing. Its `after` is `null` for a merge into `base_of(db)` and the change's spec record key for a merge into an integration branch. The ticket's id is the source in both cases.
- **Direct ticket.** A ticket that is not in a change, merged into `base_of(db)`: `<db>:<id>` with `after = null`.
- **Ticket below a change.** A ticket merged into the integration branch: `after` = the change's spec record key.
- **Change ticket.** The change epic merged into the base through its integration branch: `<db>:<epic>` with `after = null`.
- **Change closed without a change merge.** `specs._finish` writes `<db>:<epic>` with `after = null` only when the record has no `change_merge` state, which a repo with `integration_branches = false` always has; a change merged through its integration branch already got its trigger from `_after_merge`.

The flag's value never becomes an argument. It only selects whether a trigger is written. A trigger in a repo without a release table is dropped by the release tick with `release <db>: flag of <id> ignored: no release pipeline`.

Rejected:
- **A state-only flag** (`orch release after` writes `state.json`): the user asked for ticket metadata, and the flag would not be visible in `bd show`.
- **A label:** labels are read by dispatch and routing (ADR-0021), and a new label is a wider contract than one metadata key.

### Decision 7: Deprecation of `release` in the change pipeline (REQ-519)

`config._pipeline` keeps accepting `release` in `[repos.<db>.pipeline] steps`, with these rules:
- Without `[repos.<db>.release]`, it logs once per process: `[repos.<db>.pipeline] steps: release steps in the change pipeline are deprecated; move them to [repos.<db>.release] and use trigger-release (ADR-0103)`. The Feature check shows the same text in `orch doctor`.
- With `[repos.<db>.release]`, the configuration does not load: `release belongs in only one of [repos.<db>.pipeline] and [repos.<db>.release]`.
- `trigger-release` without the release table does not load.

`command:` and `restart-self` stay allowed in the change pipeline: they are generic step kinds.

Rejected:
- **Migrating the old steps automatically into a release pipeline:** the meaning would change silently (the release would no longer hold the change run), and the operator's step order would be rewritten.
- **Removing `release` from the change pipeline now:** that breaks every workspace that uses it. It needs its own ADR and a `removed` fragment later.

### Decision 8: `orch release` shows and controls (REQ-511, REQ-516, REQ-517)

`orch release [--repo R] [--json]` shows per repo with a release table:
- `run`, `by`, `step`, `state` and `since`;
- the hold ticket;
- `pending` (`by`, `at`);
- `last` (version and tag of the last run that made a tag, kept across runs as `last: {"version", "tag", "run", "at"}`).

`start`, `pause`, `resume` and `skip <step>` write `release_requests`. `after` writes metadata. All five are refused in an agent run. `orch pipeline` is unchanged and shows and controls only the change pipeline. The help and completion registry (ADR-0023) lists the new command.

Rejected: **`orch pipeline start release`.** `start <batch>` already takes a batch name, and `release` is a valid batch name.

### What this amends

- **[ADR-0026](0026-change-pipeline.md):** there are two pipeline kinds. Its Decisions 1 (per-repo state machine), 6 (the release), 7 (`restart-self`) and 9 (`orch pipeline` controls) now apply per kind, with the descriptor of Decision 1 here; `orch pipeline` is the control of the change kind and `orch release` that of the release kind. `release` in `[repos.<db>.pipeline] steps` is deprecated, not removed (Decision 7). ADR-0026 Decision 6's "never pushes, never moves a tag" holds unchanged for both kinds.
- **[ADR-0050](0050-release-step-holds.md):** its rules (the merge back follows a moved base, an empty release passes with `nothing to release`, a skipped release keeps its tag) apply to the release kind as well (Decision 4).
- **[ADR-0073](0073-followup-at-release.md):** Decision 3 there ("a run with a tag versions every recorded ticket") becomes "versions every recorded ticket whose `commit` is contained in the tag"; a change-kind `follow-up` without a tag names an existing tag that contains the change (Decision 5 here).

## Invariants

- **No push, no tag move.** The release step is the same code with the same guarantees (ADR-0026 Decision 6, ADR-0050). The only new writes are state sections and one metadata key.
- **Branch moves only through `merge_into`.** Unchanged; the release kind uses the existing release helpers and the compare-and-swap rules of the release step.
- **Hooks and ticks never stop the loop.** The release tick runs inside the same `try`/`except` per repo as the change tick (REQ-158 (g)). No new hook event.
- **Agent output is untrusted.** The flag is a boolean selector read as the string `"true"` or the JSON boolean `true` (nothing else) and never becomes an argument. Ticket text never becomes a command (Decision 6). The flag only requests a run of steps the operator configured.
- **No runtime dependency** (ADR-0004).

## Consequences and risks

- **New (contract changes):**
  - `orch.toml`: the table `[repos.<db>.release]` with `steps`, `commands`, `human`, `release_branch`, `version_command`, `timeout_s`; the step kind `trigger-release`;
  - state: the sections `release_pipeline`, `release_requests`, `release_triggers`, and the field `commit` of an `unreleased` record;
  - the command `orch release` with `start`, `after`, `pause`, `resume`, `skip`;
  - the issue metadata key `release_after_merge`;
  - the journal line type `release-pipeline`;
  - the Feature `release-pipeline`.

  No new result-file field, hook event, label, role or dependency. Fragments: `added` for the release pipeline, `changed` for the deprecation.
- **Not breaking.** A configuration without `[repos.<db>.release]` behaves as today, including `release` in the change pipeline (with a warning). An old state without the new sections loads unchanged, and an `unreleased` record without `commit` is versioned as today. No step is removed.
- **R-202: an agent sets the flag through its own `bd` access.** Agents have `bd` (the R-9 class), so a run could set `release_after_merge` on its ticket and cause an earlier release. Mitigations:
  - the release only contains what already passed the merge gate and the approval rules;
  - it is never pushed;
  - every run journals and logs what requested it (`by`);
  - the operator opts in by configuring `[repos.<db>.release]`.

  Rated L2 × I1, Accept.
- **Two pipelines in one repo at once.** The release merge back and change merges target the same base. The target claim (ADR-0052) and the merge back that follows a moved base (REQ-285) already cover a moving base. `restart-self` of the release kind waits for running tickets as today.
- **More state sections.** Older orch versions keep unknown top-level sections as whole keys (ADR-0026). A downgrade ignores release runs and triggers.
- **Follow-up known limit** (Decision 5): a follow-up may stay `(unreleased)` for one release longer than needed.
- **No saving claimed** (see Context); the Workflow follow-up checks the next releases.

## Migration

Affected workspaces: every workspace that lists `release` in `[repos.<db>.pipeline] steps` gets a deprecation warning; no workspace must act now.

1. Release the change. Configurations without `[repos.<db>.release]` behave as before; one with `release` in the change pipeline logs the deprecation warning (load and `orch doctor`).
2. Per workspace, move `release`, its commands and `restart-self` (and `follow-up` if it should version at the release) into `[repos.<db>.release]`, together with `release_branch`, `version_command` and `timeout_s`. Then add `trigger-release` to the change pipeline for a release after every change, or use `orch release start` and `orch release after <id>` for releases on demand. Check with `orch doctor --only config` that no deprecation warning is shown.
3. For this repo, the Workflow follow-up does step 2: `[repos.beads-orch.release]` with `steps = ["release", "command:install", "restart-self", "follow-up"]`, `release_branch = "main"` and the `install` command; the change pipeline keeps `["close-candidates", "follow-up", "propose", "plan"]` without `trigger-release` (releases on demand, user decision of 2026-10-29).

Rollback: remove `[repos.<db>.release]` and `trigger-release`. The release triggers in state are dropped with a log line when no release table exists. An older orch version ignores the new state sections.

## Implementation guidance

The tasks of `openspec/changes/release-pipeline/tasks.md` cut the work. No new module; `docs/architecture.md` gets the two kinds in the row of `pipeline.py` and the new state sections (docs ticket).

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/security-requirements.md`, `risk-register.md`, `threat-model.md` (R-202) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Configuration | `config.py`: release-table checker giving `Config.releases: dict[str, dict]` (by repo, like `Config.pipelines`), shared order checks, placeholder check, `trigger-release` needs the table, `release` in both tables refused, deprecation logged once; `confkeys.py` catalog entries; `pipeline.py` Feature `release-pipeline` and `check_steps` resolving `trigger-release` | 2, 7 | `tests/unit/test_config_release.py` (new), `tests/unit/test_config_pipeline.py`, `tests/unit/test_req_layered_catalog.py` (`test_req510_…`, `test_req518_…`, `test_req519_…`) |
| State machine per kind | `pipeline.Kind` (frozen dataclass: `name`, `section`, `requests`, `tables`, `log_prefix`, `hold_title`, `journal_type`), `CHANGE`, `RELEASE`; `entry`, `_tick_repo`, `_apply_requests`, `_check_hold`, `_begin`, `note_start`, `restart_cancelled`, `restart_failed` take `kind: Kind`; `Restart.kind`; agent hold keyed `(db, kind)`; triggers into `pending` (`PENDING_MAX = 20`); `state._DICT_SECTIONS`; `journal` line type; `loop.py` restart passes the kind | 1, 3 | `tests/unit/test_release_pipeline_state.py` (new), `tests/unit/test_pipeline_state.py`, `tests/unit/test_pipeline_agent_hold.py` (`test_req511_…`, `test_req516_…`) |
| Release run | step kinds read the table of their kind; hold title; skip keeps tag | 4 | `tests/integration/test_release_pipeline.py` (new), `tests/integration/test_pipeline_release.py` (`test_req512_…`, `test_req516_…`) |
| Steps between the pipelines | `trigger-release`; `_follow_up_version` containment; change-kind `follow-up` with an existing tag; one helper updating `unreleased` | 3, 5 | `tests/unit/test_pipeline_follow_up.py`, `tests/integration/test_pipeline_follow_up.py` (`test_req513_…`, `test_req518_…`, `test_req520_…`) |
| Flag writes | `gitops._after_merge` (one place), `specs._finish` for a change without a change merge; drop in the release tick without a table | 6 | `tests/integration/test_release_flag.py` (new, `test_req515_…`), `tests/unit/test_gitops.py` (`test_req515_failed_merge_writes_no_release_trigger`) |
| Command | `cli.py` `orch release` and refusals, help and completion; `beads.RELEASE_AFTER_KEY = "release_after_merge"` | 6, 8 | `tests/unit/test_cli_release.py` (new), `tests/integration/test_release_cli.py` (new), `tests/unit/test_cli_help.py` (`test_req511_…`, `test_req514_…`, `test_req517_…`) |
| Flow | a flagged direct ticket merged by the loop starts a release run that tags while the change pipeline proposes | 1–6 | `tests/e2e/test_release_pipeline_flow.py` (new) |

Error paths:
- a bad `[repos.<db>.release]` does not load and names the key (`steps: <step> is not allowed in the release pipeline`, `release belongs in only one of …`, a `{change}` placeholder refused at load);
- a trigger whose spec record no longer exists, or in a repo without a release table, is dropped with a log line;
- `orch release after` exits non-zero naming the failed check (no release pipeline, ticket not open, no metadata support, refused in an agent run) and changes nothing; a failed read back reports the mismatch;
- a failing release step holds only the release pipeline with its own hold ticket; the change pipeline keeps running;
- an exception in the release tick is caught and logged per repo like the change tick (REQ-158 (g)).

Tickets touching `do_merge`, `specs._finish`, the release step, `restart-self`, the agent-run refusals and the metadata read are `security-sensitive`.
