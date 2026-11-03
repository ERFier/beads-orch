# Design

## Context

The change pipeline (ADR-0026) is one state machine per repo in `src/beads_orch/pipeline.py`:

- The state entry `s["pipeline"][db]` holds `run`, `commit` (the base tip at run start), `steps` (copied at start), `index`, `state`, `hold`, `version`, `tag`, `release`, `installed`, `restart`, `paused`, `close_check`, `unreleased` and more.
- Requests from `orch pipeline` go into `s["pipeline_requests"]` with keys `<db>:<time>:<hex>`. The loop applies them in `_apply_requests`.
- `_tick_repo` applies the requests, checks the start condition (finished spec records) and the hold, and then runs one step.
- `tick` runs this for every repo with a pipeline. A `Restart` makes the loop re-execute orch. `note_start`, `restart_cancelled` and `restart_failed` fix the entry after that.
- The step kinds `release`, `command:`, `restart-self` and `follow-up` are registered in `hooks.STEP_KINDS`. They read the run's values from the entry (`values(ctx)`) and the repo's table from `C.pipelines[db]`.
- A `command:` step waits for running agent runs through a per-repo agent hold (`release_agent_hold(db)`, REQ-154 (i)).
- `follow-up` files an `(unreleased)` ticket in a run without a tag and records it in `e["unreleased"]`. A run with a tag versions every recorded ticket (`_follow_up_version`).

Merges:
- `gitops.do_merge` merges a ticket into its target: the base, or an integration branch for a ticket below a change (`change_epic`).
- `specs._change_merge` and `specs._finish` finish a change record. Since ADR-0041 the change ticket is the record's `epic` (`specs.py`, `rec["epic"] = rec["change_ticket"]`). `_finish` closes it.

Metadata: `beads.set_metadata`, `unset_metadata`, `read_back_metadata` and `metadata_support(db)` exist for the gate command field (ADR-0082).

`orch.toml` of this repo, 2026-11-03: `[repos.beads-orch.pipeline] steps = ["close-candidates", "follow-up", "propose", "plan"]`. The release steps were added and removed by hand for v0.46.0, v0.47.0 and v0.48.0.

Goals:
- A release that can be started at any time, needs no `orch.toml` edit, and releases what is on the base branch.
- Triggers: a human, a change-pipeline step, and a flag on any ticket.
- A held or paused release does not hold the change pipeline, and the reverse.
- Old configurations keep working.

Non-goals: pushes; removing release steps from the change pipeline; schedules or delays; release pipelines across repos.

## Decisions

### Decision 1: A second pipeline kind in the same state machine

`pipeline.py` gets a small descriptor `Kind` with two values, `CHANGE` and `RELEASE`. Each names:
- its state section (`pipeline`, `release_pipeline`);
- its requests section (`pipeline_requests`, `release_requests`);
- its config tables (`C.pipelines`, `C.releases`);
- its log prefix (`pipeline <db>`, `release <db>`);
- its hold ticket title (`Pipeline of <db> held at <step>`, `Release pipeline of <db> held at <step>`);
- its journal line type (`pipeline`, `release-pipeline`).

`entry`, `_tick_repo`, `_apply_requests`, `_check_hold`, `note_start`, `restart_cancelled` and `restart_failed` take the kind. `Restart` carries it.

The agent hold of `command:` steps is keyed by `(db, kind)`. Otherwise the change tick of a repo would release the hold a release `command:` step is waiting for.

`tick` runs per repo first the change pipeline, then the release pipeline. That is at most one step of each per pass, and a `Restart` from either ends the pass. The release kind has no start condition from spec records, no early run, no batch and no `in_flight`. Its start comes from requests and triggers (Decision 3).

Rejected:
- A separate module with a copy of the state machine: holds, resume, close checks and the restart would exist twice and drift apart.
- A second entry key inside `s["pipeline"]` (for example `"<db>/release"`): `pipeline_repos`, `note_start` and older orch versions iterate that section by repo and would misread it.

### Decision 2: `[repos.<db>.release]` holds the release keys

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
- More keys in `[repos.<db>.pipeline]` (for example `release_steps`): the release keys would stay mixed with the change keys, and the release pipeline could not exist without a change pipeline.
- Inferring the release steps from the change steps: that is the hidden coupling this change removes.

### Decision 3: Requests and triggers, coalesced into at most one pending run

There are two inputs, both plain state written per key, so `save_state`'s per-entry merge keeps writers in different threads apart (ADR-0026, `state._DICT_SECTIONS`):

- **`release_requests`**, keys `<db>:<time>:<hex>`, written by `orch release start|pause|resume|skip`. Same shape and checks as `pipeline_requests` (`action`, `db`, `step`, `at`).
- **`release_triggers`**, keys `<db>:<source>`. `<source>` is a ticket id, or `run:<change run id>` for `trigger-release`. The value is `{"db", "source", "after": <spec record key> | null, "at"}`. A key that already exists is not written again, so a ticket requests at most once (REQ-515). These are written by `do_merge`, `specs._finish` and the `trigger-release` step. Those sit below `pipeline` in the import order or inside it, and write plain state, as `flow.stage` reads plain state today.

The release tick handles them in this order:
1. It applies the requests.
2. It collects the ready triggers: `after` is null, or `s["specs"][after]["done"] is True`. A trigger whose record no longer exists is dropped with a log line. Ready triggers are deleted, and their sources are added to `pending.by` (a sorted, unique list, at most 20; `pending.at` is the first one).
3. With no active run and a pending request, it starts a run (`_begin` with the release kind). The run's `by` is `pending.by`, and `pending` is cleared.

`orch release start` puts the source `orch release start` into `pending`. A request during an active run stays pending until the run is done. A held run keeps its pending request, so a resumed or skipped run is followed by one more run. That run releases nothing when nothing new was merged (REQ-286).

Rejected:
- A delay ("wait N minutes for more flags"): it is a wall-clock knob the specs cannot state, and Decision 4 already makes a second run cheap.
- Joining a request into an active run before its `release` step: the run's commit is fixed at its start (Decision 4), so the joined merge would not be released.
- Counting requests: two pending requests would give two runs for one set of merges.

### Decision 4: A run releases the base tip at its start

`_begin` sets `commit = rev-parse refs/heads/<base>` for the release kind, as for the change kind. So the `release` step builds from every fragment merged until the run started, with the existing sub-steps, holds and logs:
- version;
- release gate and changelog;
- merge into the release branch;
- tag;
- merge back, following a moved base (REQ-285).

Steps 3–5 still run under the target claim (ADR-0052). "Nothing to release", the skipped `{tag}` commands and the skipped restart (REQ-286), and the kept tag on skip (REQ-287) are unchanged. They now apply to the release kind as well.

Rejected: releasing the base tip at the `release` step instead of the run start. The merge back already handles a moved base, and moving the commit would change REQ-285's tested behaviour for both kinds.

### Decision 5: Follow-up versioning by containment

A run's `follow-up` step, of either kind, versions a recorded `(unreleased)` ticket only when the record's `commit` is an ancestor of the run's tag (`git merge-base --is-ancestor`). A record without `commit` (written before this change) counts as contained, as today. Records that are not contained stay recorded.

The change kind's `follow-up` step, in a run without a tag, looks for the tags `v<x>.<y>.<z>` that contain the run's commit (`git tag --contains`). If there is one, it titles the ticket with the lowest such version and does not record it. Otherwise it files `(unreleased)` and records `{"ticket", "name", "run", "commit"}`.

The records stay in the change entry (`s["pipeline"][db]["unreleased"]`). The release tick updates only that field, through one helper, after the change tick of the same pass.

This is needed because the two pipelines now run at the same time. A change merged after a release run started could otherwise be versioned with a tag that does not contain it. And a change released before its own `follow-up` step ran would stay `(unreleased)` until the next release.

Known limit: the change run's commit is the base tip when the change run starts. When another merge lands between the change merge and that start, and a release is cut exactly between them, the ticket stays `(unreleased)` and is versioned by the next release. The candidate accepts follow-up versioning as bookkeeping; no work is lost.

Rejected:
- Moving the records into the release entry: a repo with a deprecated in-pipeline release has no release entry.
- Ordering the pipelines (the release waits for the change run's `follow-up`): that is the coupling Goal 3 removes.

### Decision 6: The flag is issue metadata, set only through `orch release after`

`orch release after <id> [--repo R] [--off]` checks four things. The ticket's repo has a release pipeline. The ticket is open. `metadata_support(db)` is true. The command does not run inside an agent run (`REFUSED_ACTIONS_IN_AGENT_RUN` gets `("release", "start")`, `("release", "after")`, `("release", "pause")`, `("release", "resume")` and `("release", "skip")`). Then it runs `set_metadata(db, id, "release_after_merge", "true")` and reads it back, or `unset_metadata` with `--off`.

Evaluation reads only the string value `"true"`:
- **Direct ticket.** `do_merge` writes the trigger `<db>:<id>` with `after = null` after a successful merge into `base_of(db)`, for a ticket that is not in a change. It uses the issue it read for the merge.
- **Ticket below a change.** `do_merge` writes the trigger with `after` = the change's spec record key after a successful merge into the integration branch.
- **Change ticket.** `specs._finish` reads the epic (the change ticket) before it closes it and writes the trigger with `after = null`.

The flag's value never becomes an argument. It only selects whether a trigger is written.

Rejected:
- A state-only flag (`orch release after` writes `state.json`): the user asked for ticket metadata, and the flag would not be visible in `bd show`.
- A label: labels are read by dispatch and routing (ADR-0021), and a new label is a wider contract than one metadata key.

### Decision 7: Deprecation of `release` in the change pipeline

`config._pipeline` keeps accepting `release` in `[repos.<db>.pipeline] steps`, with these rules:
- Without `[repos.<db>.release]`, it logs once per process: `[repos.<db>.pipeline] steps: release steps in the change pipeline are deprecated; move them to [repos.<db>.release] and use trigger-release (ADR-0103)`. The Feature check shows the same text in `orch doctor`.
- With `[repos.<db>.release]`, the configuration does not load: `release belongs in only one of [repos.<db>.pipeline] and [repos.<db>.release]`.
- `trigger-release` without the release table does not load.

`command:` and `restart-self` stay allowed in the change pipeline: they are generic step kinds.

Rejected:
- Migrating the old steps automatically into a release pipeline: the meaning would change silently (the release would no longer hold the change run), and the operator's step order would be rewritten.
- Removing `release` from the change pipeline now: that breaks every workspace that uses it. It needs its own ADR and a `removed` fragment later.

### Decision 8: `orch release` shows and controls

`orch release [--repo R] [--json]` shows per repo with a release table:
- `run`, `by`, `step`, `state` and `since`;
- the hold ticket;
- `pending` (`by`, `at`);
- `last` (version and tag of the last run that made a tag, kept across runs as `last: {"version", "tag", "run", "at"}`).

`start`, `pause`, `resume` and `skip <step>` write `release_requests`. `after` writes metadata. All five are refused in an agent run. `orch pipeline` is unchanged and shows only the change pipeline. The help and completion registry (ADR-0023) lists the new command.

Rejected: `orch pipeline start release`. `start <batch>` already takes a batch name, and `release` is a valid batch name.

## Invariants

- **No push, no tag move.** The release step is the same code with the same guarantees (ADR-0026 Decision 6, ADR-0050). The only new writes are state sections and one metadata key.
- **Branch moves only through `merge_into`.** Unchanged; the release kind uses the existing release helpers.
- **Hooks and ticks never stop the loop.** The release tick runs inside the same `try`/`except` per repo as the change tick (REQ-158 (g)).
- **Agent output is untrusted.** The flag is a boolean selector read as the exact string `"true"`. Ticket text never becomes a command (Decision 6).

## Risks / Trade-offs

- **R-202: an agent sets the flag through its own `bd` access.** Agents have `bd` (the R-9 class), so a run could set `release_after_merge` on its ticket and cause an earlier release. Mitigations:
  - the release only contains what already passed the merge gate and the approval rules;
  - it is never pushed;
  - every run journals and logs what requested it (`by`);
  - the operator opts in by configuring `[repos.<db>.release]`.

  Rated L2 × I1, Accept.
- **Two pipelines in one repo at once.** The release merge back and change merges target the same base. The target claim (ADR-0052) and the merge back that follows a moved base (REQ-285) already cover a moving base. `restart-self` of the release kind waits for running tickets as today.
- **More state sections.** Older orch versions keep unknown top-level sections as whole keys (ADR-0026). A downgrade ignores release runs and triggers.

## Migration Plan

1. Release the change. Configurations without `[repos.<db>.release]` behave as before; one with `release` in the change pipeline logs a deprecation warning.
2. Per workspace, move `release`, its commands and `restart-self` into `[repos.<db>.release]`. Then add `trigger-release` to the change pipeline for a release after every change, or use `orch release start` and `orch release after` for releases on demand.
3. For this repo, the Workflow follow-up does step 2.

Rollback: remove `[repos.<db>.release]` and `trigger-release`. The release triggers in state are dropped with a log line when no release table exists.

## Open Questions

None.
