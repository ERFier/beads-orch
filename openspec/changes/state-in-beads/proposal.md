# Proposal

## Why

- **Per-ticket state lives in one machine's file.** On 2026-10-30, `.orchestra/state.json` of this repo has 524 KB. Of that, `tickets` has 438 KB in 649 ticket records (median 205 bytes, largest 7.5 KB, of which 6.4 KB is `history`; at most 8 history entries) and `index` has 23 KB in 652 entries. `reviews` has 1 entry. The rest is spec records (31 KB), candidates (15 KB), the pipeline (6 KB), decisions (5 KB) and ids (4 KB).
- **Nobody else can read it.** The attempt counters, the branch and the last findings of a ticket are only in that file. Another node that takes the workspace over (`beads-orch-vws`, handover), a remote orch (`beads-orch-4bz`) or the graph view (`beads-orch-fep`, which depends on this candidate since 2026-10-19) cannot see them. Losing the file loses the counters and the review mapping (docs/architecture.md, "State").
- **Ownership is guessed.** orch sets a ticket to `in_progress` with `bd update --status` and records the job in `state.json` `runs`. After a crash, recovery trusts that local list (ADR-0046) and lists every other `in_progress` ticket as "possibly orphaned". Beads cannot tell which orch owns a ticket.
- **bd has what is needed.** bd 1.3.1 (checked 2026-10-07 and again 2026-10-30) has `--set-metadata`/`--unset-metadata` (custom JSON per issue, shown in `bd show --json`), `--claim` (atomic: assignee and `in_progress`) and the `BEADS_ACTOR` actor name. Beads is already Dolt-backed and already the only CLI orch calls, so this needs no new dependency (ADR-0004).
- **The user's input of 2026-10-20** (notes of `beads-orch-1t6`): state is either *shared* (meaningful on any node that takes the workspace over; it belongs in Beads) or *local* (meaningful only on the machine that runs orch; it must never go to git or Beads).
- **No saving is claimed; this adds `bd` writes.** Each changed ticket record costs one `bd update` per state save. The Workflow follow-up counts these writes per merged ticket.

This change is the first step of the candidate. It classifies every key of `state.json` as shared or local, moves the shared per-ticket record and the review mapping into Beads, and lets orch claim the tickets it runs. The remaining shared sections stay in `state.json` for later changes (see Out of scope).

Candidates: beads-orch-1t6

## What Changes

- **Shared and local state.** docs/architecture.md and the new ADR classify every key and file of `.orchestra/` as *shared* or *local*. Shared state moves to Beads, one area per change; local state stays on the machine.
- **The shared ticket record in Beads.** The fields `attempts`, `review_rounds`, `sendbacks`, `replans`, `history`, `findings`, `branch`, `sent_back` and `questions_at_replan` of a ticket are written to the issue's metadata key `orch` as JSON text with `"v": 1`. orch writes it with `bd update <id> --set-metadata orch=<json>` after each state save that changed it. In Beads, `history` keeps its last 20 entries.
- **Reading it back.** Where orch already holds a fresh row of a ticket (dispatch, review), a valid record from Beads replaces the local copy. Counters never go below the local copy, and a `branch` from Beads is taken only when it names the ticket's id. A missing or malformed record leaves the local copy in use.
- **Review mapping.** A review ticket's record holds `review_of`, the ticket it reviews. orch uses it when `state.json` has no mapping, and only when `review_of` is the dotted parent of the review id.
- **Claims.** orch gets a local instance id (`orch-<12 hex>` in `<data>/instance`) and passes it to its `bd` calls as `BEADS_ACTOR`. It sets a ticket to `in_progress` with `bd update <id> --claim`. A ticket claimed by someone else is skipped with a log line and no attempt. When orch moves a ticket it claimed out of `in_progress`, it clears the assignee.
- **Recovery by claim.** At start, an `in_progress` ticket claimed by this instance and run by no job is set back to `open` like a recorded job. A ticket claimed by another orch instance is listed, never changed.
- **Guard.** The agent run's ticket guard also restores the ticket's `orch` metadata.
- **Migration.** The first `orch run` of the new version writes the record of every ticket in `state.json` that is open, or closed with a hold label, to Beads when Beads has no valid record. It records the time per database in `state.json` (`beads_migrated`). `state.json` keeps all ticket records, so an older orch still works after a downgrade.
- **Doctor.** `orch doctor` fails when `bd update --help` does not list `--set-metadata` and `--claim`. Without them, orch logs once per database and keeps today's behaviour.
- **Docs:** the new ADR, docs/architecture.md (state table with a Shared/Local column, recovery, module map), docs/beads.md, docs/reference/labels.md (assignee), docs/security/threat-model.md, docs/security/security-requirements.md; an `added` and a `changed` fragment.

New state fields: `beads_migrated` in `state.json` (older versions ignore it). New Beads data: the issue metadata key `orch` and the assignee `orch-<12 hex>`. New file: `<data>/instance`. No new `orch.toml` key, step name, result-file field, journal field, hook event, kind, label, CLI command or option, or dependency. The `bd` environment of orch's own calls gets `BEADS_ACTOR`; the agents' environment is unchanged.

**BREAKING (changed fragment):** orch no longer dispatches a ticket that is already claimed by another actor (a person's `bd update --claim` holds it against orch), and the assignee of a ticket orch runs is its instance id instead of the git user. `state.json` is read and written as before.

Out of scope:
- The other shared sections: `specs`, `wps`, `candidates`, `expedited`, `pipeline`, `pipeline_requests`, `decisions`, `ids`, the question files and pending decisions. They are classified here and move in later changes.
- Approval data (`approvals`, `approval`, `human_approval`, `policy_labels_seen`, `approval_summary`, `review_tool`). An agent can write Beads metadata, and these fields decide merges, so they stay local until a change gives them integrity.
- Hold labels as `bd set-state` dimensions, leases (`bd heartbeat`, `bd reclaim`), several orch processes per workspace, handover (`beads-orch-vws`) and remote (`beads-orch-4bz`). `orch.lock` still allows one loop per workspace.
- A local SQLite store. Local state stays in `state.json` and its files.
- Reading `.beads/issues.jsonl`. orch still reads Beads only through `bd`.

## Capabilities

### New Capabilities

- `shared-state`: shared and local state are classified (REQ-409); the shared ticket record lives in Beads metadata (REQ-410); orch reads it back with checks (REQ-411); the review mapping comes from Beads (REQ-412); orch claims the tickets it runs (REQ-413); `state.json` ticket records migrate to Beads (REQ-414).

### Modified Capabilities

- `ticket-lifecycle-guard`: "orch restores the run's ticket after an agent run" also restores the `orch` metadata (modified).
- `dispatcher-lifecycle`: "Recovery of an interrupted ticket" also recovers tickets claimed by this instance (modified).
- `workspace-doctor`: `orch doctor` checks that `bd` supports metadata and claims (REQ-415, added).

## Impact

- **Code:**
  - `shared.py` (new module): the record format, its check, the write after a save, adopting a record from a row, the instance id and the migration.
  - `state.py`: `save_state` hands the changed shared records to `shared.py` after the file is written and the lock is released.
  - `beads.py`: `bd_env` sets `BEADS_ACTOR`; `claim` and `set_status` clear orch's own assignee when a claimed ticket leaves `in_progress`; `set_metadata`.
  - `kinds.py`, `archive.py`: `claim` instead of `set_status(..., "in_progress")`; `process_review` uses the Beads mapping.
  - `agents.py`: `guarded_state` and `restore_ticket` include the `orch` metadata.
  - `loop.py`: adopting the record at dispatch, recovery by claim, the migration at start.
  - `doctor.py`: the `bd` flag check.
- **Tests:** offline. Both fake `bd`s (Python and Go, binaries rebuilt per ADR-0005) learn `--set-metadata`, `--unset-metadata`, `metadata` in JSON output, and `--claim` with `BEADS_ACTOR` and refusal. `tests/unit` covers the record check, adoption, the review mapping rule and the doctor parse. `tests/integration` covers writes, claims, the guard, recovery and migration with the fake `bd`. One e2e test runs a ticket on, deletes the `tickets` section of `state.json` and shows that the next run continues with the counters from Beads.
- **Invariants:** no push, tag or branch move is added. Merges still go only through `merge_into`. Hooks never stopping the loop is untouched, and a failing `bd` write never stops the loop. Agent-written metadata is data: it is parsed as JSON, checked field by field and never becomes an argument (`branch` must name the ticket's id and pass the existing branch-name check).
