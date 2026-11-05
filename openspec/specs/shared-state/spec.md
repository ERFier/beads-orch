# shared-state Specification

## Purpose
TBD - created by archiving change state-in-beads. Update Purpose after archive.

## Requirements

### Requirement: State is classified as shared or local
The documentation SHALL classify every key of `state.json` and every file of the data directory as shared (meaningful on any node that takes the workspace over) or local (meaningful only on the machine that runs orch). Local state SHALL NOT be written to git or Beads.

#### Scenario: Every key is classified
- **WHEN** a reader looks up a key of `state.json` in the state table of `docs/architecture.md`
- **THEN** the row says whether it is shared or local, and for shared state whether it is in Beads

#### Scenario: Local state stays local
- **WHEN** orch runs a ticket to its merge with the fake `bd`
- **THEN** no `bd` call carries the fields `session`, `last_gate` or `gate_ok`, a provider pause or a `runs` entry

### Requirement: The shared ticket record lives in Beads
After a state save that changed a ticket's shared fields, orch SHALL write them to the ticket's metadata key `orch` as JSON text with `"v": 1`, keeping the last 20 history entries and at most 16 KiB. It SHALL write no metadata key other than `orch` and, for a ticket's gate command, `test` (ADR-0082). A failed write SHALL be logged and retried at the next save and SHALL NOT stop the loop.

#### Scenario: Attempt recorded
- **WHEN** orch counts an attempt on ticket `t`
- **THEN** after the save `bd show t --json` has `metadata.orch` with `"v": 1` and the new `attempts`

#### Scenario: Write fails
- **WHEN** the `bd update` that writes the record of `t` fails
- **THEN** the log has `state: t not written to Beads`, the loop goes on, and the next save writes the record

#### Scenario: Unchanged record
- **WHEN** a save changes no shared field of `t`
- **THEN** no `bd update` with `--set-metadata` runs for `t`

### Requirement: orch reads the shared ticket record back with checks
Where orch holds a fresh row of a ticket, a valid `orch` record SHALL update the local copy. Counters SHALL NOT go below the local copy. A `branch` SHALL be taken only if it equals the local value, or the local value is null and it names the ticket id and passes `git check-ref-format --branch`. A malformed record SHALL be ignored with a log line.

#### Scenario: Local copy lost
- **WHEN** `state.json` has no record of `t` and Beads has `{"v": 1, "attempts": 2, "branch": "feature/t-x"}`
- **THEN** orch dispatches `t` with 2 attempts counted and on branch `feature/t-x`

#### Scenario: Lowered counter
- **WHEN** the local copy of `t` has 3 attempts and Beads has 0
- **THEN** orch keeps 3 and logs `attempts in Beads (0) below local (3)`

#### Scenario: Foreign branch
- **WHEN** the local copy of `t` has no branch and Beads names `feature/u-y`
- **THEN** orch ignores it with a log line and creates the branch of `t` as today

#### Scenario: Malformed record
- **WHEN** `metadata.orch` of `t` is `not json` or has `"v": 2`
- **THEN** orch uses the local copy and logs the record as ignored

### Requirement: The review mapping comes from Beads when the local one is missing
When `state.json` has no ticket for a review ticket, orch SHALL use `review_of` of the review's `orch` record only if it is the review's dotted parent. Otherwise the review SHALL go to `needs-human` as today.

#### Scenario: Mapping from Beads
- **WHEN** review `t.3` has no local mapping and its record has `"review_of": "t"`
- **THEN** orch processes the review for ticket `t`

#### Scenario: Not the parent
- **WHEN** review `t.3` has no local mapping and its record has `"review_of": "u"`
- **THEN** the log says `review_of u is not its parent; ignored` and `t.3` is labelled `needs-human`

### Requirement: orch claims the tickets it runs
orch SHALL keep an instance id `orch-<12 hex>` in `<data>/instance`, pass it as `BEADS_ACTOR` to its own `bd` calls only, and set a ticket to `in_progress` with `bd update --claim`. A ticket held by another actor SHALL be skipped with a log line and no attempt. Leaving `in_progress`, orch SHALL clear only its own assignee.

#### Scenario: Claimed by orch
- **WHEN** orch dispatches ticket `t`
- **THEN** `t` is `in_progress` with the instance id as assignee, and the agent's environment has no `BEADS_ACTOR` of orch

#### Scenario: Claimed by a person
- **WHEN** ticket `t` is `in_progress` with assignee `alice` and is otherwise ready
- **THEN** orch logs `t: claimed by alice, skipped` once and counts no attempt

#### Scenario: Released
- **WHEN** orch labels its claimed ticket `t` `awaiting-review` and sets it to `open`
- **THEN** `t` has no assignee

### Requirement: Ticket records migrate to Beads once
At the first `orch run` start of this version, orch SHALL write the record of each `state.json` ticket that is open, or closed with a hold label, and has no valid `orch` record, then set `beads_migrated[<db>]`. A failed write SHALL leave it unset so the next start retries. `state.json` SHALL keep every record.

#### Scenario: First start
- **WHEN** `state.json` has records of open ticket `a`, closed ticket `b` with `ready-to-merge`, and closed ticket `c`
- **THEN** after the start `a` and `b` have an `orch` record, `c` has none, and `beads_migrated` names the database

#### Scenario: Retry after a failure
- **WHEN** the write for `a` failed at the first start and succeeds at the second
- **THEN** `beads_migrated` is set only after the second start, and `b`'s record is not written twice

#### Scenario: Downgrade
- **WHEN** an older orch starts on the `state.json` the new version wrote
- **THEN** it reads every ticket record unchanged
