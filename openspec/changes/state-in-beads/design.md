# Design

## Context

The decisions rely on these facts (`src/beads_orch/state.py`, `beads.py`, `kinds.py`, `agents.py`, `loop.py`, `doctor.py`; ADR-0004, ADR-0006, ADR-0012, ADR-0041, ADR-0046):

- **One file holds all state.** `state.load_state` reads `.orchestra/state.json` of the system repo. `save_state` merges per entry against the copy loaded (`_State._base`) under `state.lock` and replaces the file. The sections are listed in `_DICT_SECTIONS`.
- **The ticket record.** `state.tstate(s, db, tid)` returns `s["tickets"]["<db>:<tid>"]`, created with `attempts`, `review_rounds`, `sendbacks`, `replans`, `history`, `findings` and `branch`. Other fields are added on the way: `session`, `last_gate`, `gate_ok`, `review_tool`, `questions_at_replan`, `flaky_gates`, `had_defect`, `decision`, `sent_back`, `approval`, `approval_summary`, `human_approval`, `policy_labels_seen`. Measured on 2026-10-30: 649 records, median 205 bytes, largest 7.5 KB, at most 8 history entries.
- **The review mapping.** `kinds` writes `s["reviews"]["<db>:<review>"] = <ticket>` when it creates a review ticket and `process_review` sends a review without a mapping to `needs-human` ("review without a known ticket"). Since ADR-0041, `create_child` creates a review below its ticket, so the review id is `<ticket>.<n>`. Only a refused parent falls back to a `related` link.
- **Ownership.** Seven places set a ticket to `in_progress` with `beads.set_status` (`kinds.py`, `archive.py`). The job is recorded in `s["runs"]` (ADR-0046). Recovery at start resets every recorded ticket and lists other `in_progress` tickets with a role as "possibly orphaned".
- **The guard.** `agents.guarded_state` records status, assignee and orch-owned labels of the run's ticket; `restore_ticket` puts back what differs (REQ-20).
- **bd 1.3.1** has `bd update --set-metadata key=value`, `--unset-metadata key`, `bd show --json` with a `metadata` object, `bd list --has-metadata-key`, `bd update --claim` (assignee = actor, status `in_progress`; refused when another actor holds the claim) and the actor from `BEADS_ACTOR`. `bd batch` does not support metadata. Each write is one Dolt commit with auto-commit on.
- **Agents can call `bd`** on their run's database (threat model, flow F9). Today they cannot write `state.json`; after this change they can write the `orch` metadata of any ticket of that database.

Goals:
- Every key of `state.json` is classified as shared or local.
- The shared per-ticket record and the review mapping are readable from Beads by any node.
- Beads records which orch instance owns an `in_progress` ticket.
- Nothing an agent writes to Beads lets orch do more than today's `state.json` allows.

Non-goals:
- Moving the other shared sections, approval data, hold labels as `set-state`, leases, several loops per workspace, handover, remote, SQLite (proposal, Out of scope).

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. `orch-agent ids` reserved REQ-409 to REQ-415 (class `spec`), ADR-0081 and the risk R-179. The MODIFIED requirements keep their names, so their mapping rows and test names stay valid.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-409 | State is classified as shared or local | shared-state | ADDED |
| REQ-410 | The shared ticket record lives in Beads | shared-state | ADDED |
| REQ-411 | orch reads the shared ticket record back with checks | shared-state | ADDED |
| REQ-412 | The review mapping comes from Beads when the local one is missing | shared-state | ADDED |
| REQ-413 | orch claims the tickets it runs | shared-state | ADDED |
| REQ-414 | Ticket records migrate to Beads once | shared-state | ADDED |
| REQ-415 | Doctor checks that bd supports metadata and claims | workspace-doctor | ADDED |
| — | orch restores the run's ticket after an agent run | ticket-lifecycle-guard | MODIFIED |
| — | Recovery of an interrupted ticket | dispatcher-lifecycle | MODIFIED |

## Decisions

### Decision 1: Two kinds of state, moved one area at a time

Every key and file of `.orchestra/` is *shared* or *local* (the user's input of 2026-10-20):

| Kind | Keys and files | Where after this change |
|---|---|---|
| shared, moved now | ticket fields `attempts`, `review_rounds`, `sendbacks`, `replans`, `history`, `findings`, `branch`, `sent_back`, `questions_at_replan`; `reviews`; the owner of an `in_progress` ticket | Beads (Decisions 2, 5, 6); `state.json` keeps a copy |
| shared, later | `specs`, `wps`, `candidates`, `expedited`, `pipeline`, `pipeline_requests`, `decisions`, `ids`, `gate_debt`, question files, pending decisions | `state.json` and files, unchanged |
| shared, needs integrity first | `approvals`, ticket fields `approval`, `human_approval`, `policy_labels_seen`, `approval_summary`, `review_tool`, `flaky_gates`, `had_defect`, `decision` | `state.json`, unchanged |
| local | `runs`, `running`, `index`, `notified`, `paused`, `dispatch_pause`, `beads_migrated`, ticket fields `session`, `last_gate`, `gate_ok`; `orch.lock`, `state.lock`, `instance`, `runs.jsonl`, logs, `bin/` | the machine, never git or Beads |

`last_gate` and `gate_ok` are local because gate reuse (ADR-0013) depends on this machine's gate environment. `index` is a cache that `find_db` rebuilds. Paused providers stay local here; whether they are per account is left to a later change.

*Rejected:*
- **Moving every shared section in one change.** It touches the pipeline, the ranking, specs, decisions and ids at once, each with its own merge rules in `save_state`. The ticket record is the part the graph and handover need first, and it has the simplest shape.
- **A separate Dolt database or SQLite for shared state.** Dolt needs a driver or the `dolt` CLI; SQLite does not travel with the Beads database. Beads is already Dolt-backed and already the CLI orch uses.

### Decision 2: The record is one metadata key `orch` holding JSON text

orch writes `bd update <id> --set-metadata orch=<json>`. `<json>` is `json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)` of:

```
{"v": 1, "attempts": int, "review_rounds": int, "sendbacks": int, "replans": int,
 "history": [..last 20..], "findings": str|null, "branch": str|null,
 "sent_back": {...}|absent, "questions_at_replan": int|absent, "review_of": str|absent}
```

A field orch does not have for the ticket is left out. `history` keeps the last 20 entries (today's largest is 8); the local copy keeps all. When the text is over 16 KiB, the oldest history entries are dropped from the Beads copy until it fits, and then `findings` is cut to fit. orch never writes another metadata key and never removes one.

On read, `metadata["orch"]` may be a string (parsed with `json.loads`) or an object (bd may return parsed JSON). Anything else, a parse error, `v != 1`, or a field of the wrong type makes that field absent; the whole record is absent when `v` is wrong.

*Rejected:*
- **One metadata key per field** (`--set-metadata attempts=1`). It mixes orch's fields with the user's own metadata keys, needs one flag per field and has no version.
- **`--metadata <json>`**, which sets the whole metadata object. It would overwrite metadata that people or other tools set.
- **`bd kv`.** It is per database, not per issue, so the record does not travel with its issue and the graph cannot read it from the issue.
- **Comments.** They are append-only text, not a structured record.

### Decision 3: `state.json` stays the local copy; Beads wins under checks

`tstate` and every reader keep working on `s["tickets"]`. The Beads record is read only where orch already holds a fresh row of the ticket, so it costs no extra `bd` call:

- in `loop` when it dispatches a ticket (the `issue()` row of the run),
- in `process_review` for the reviewed ticket (its `issue()` row).

`shared.adopt(s, db, row)` merges a valid record into the local copy:

- `attempts`, `review_rounds`, `sendbacks`, `replans`, `questions_at_replan`: the larger of Beads and local. A Beads value below the local one is logged once per ticket and field: `state: <tid> <field> in Beads (<b>) below local (<l>); kept <l>`.
- `branch`: taken from Beads only if it equals the local value, or the local value is null and the Beads value contains the ticket id and passes `git check-ref-format --branch` (the check `gitops` already uses). Otherwise it is ignored with a log line.
- `history`, `findings`, `sent_back`: taken from Beads when the local record is missing or has no history; otherwise local wins. They stay untrusted data, as today.

A ticket with no Beads record keeps the local copy, which is written to Beads at the next save that changes it, or by the migration (Decision 7).

*Rejected:*
- **Dropping the local copy.** Every `tstate` would need a `bd show`, `orch status` would call `bd` per ticket, and an older orch could not run after a downgrade.
- **Beads wins without checks.** An agent of another ticket could lower the counters of a ticket and evade the loop safeguards (ADR-0006), or set `branch` to another ticket's branch, so orch would review and merge the wrong branch.

### Decision 4: Writes after the save, outside the lock, never fatal

`save_state` already computes which `tickets` entries changed against `_base`. After it has written the file and released `state.lock`, it hands those keys to `shared.write(changed)`, which runs one `bd update <id> --set-metadata orch=<json>` per changed record whose shared fields differ from the last record written in this process.

- The write runs under the database's bd lock only (ADR-0046 lock order: the state lock is not held).
- A failing write is logged `state: <tid> not written to Beads: <reason>` and the key goes into the in-memory retry set of the process; the next save retries it. A write never raises into the loop.
- When `bd` rejects the flag (exit code non-zero and `unknown flag` in its error), the database is marked unsupported for the process, logged once (`state: bd in <db> has no --set-metadata; shared state stays local`), and no further write is tried. That is today's behaviour.
- The review mapping is written as `review_of` in the review ticket's record when `kinds` creates the review.

No saving is claimed: this adds one `bd update` per changed record and save. The Workflow follow-up counts them.

*Rejected:*
- **Writing inside the state lock.** A slow `bd` would hold every other job's save.
- **`bd batch`.** It does not support metadata in bd 1.3.1.
- **Writing at every save regardless of change.** It would add a Dolt commit per save even when nothing changed.

### Decision 5: The review mapping from Beads

`process_review` reads `s["reviews"]` first. When it has no entry, it reads `review_of` of the review ticket's own record (from its dispatch row) and uses it only if `review_of` is the dotted parent of the review id (`<review> == <review_of>.<n>`, ADR-0012). Any other value is ignored with `<review>: review_of <value> is not its parent; ignored`, and the review goes to `needs-human` as today.

*Rejected:*
- **A `related` or new dependency type for the mapping.** The parent link already exists for reviews created since ADR-0041; the record adds the explicit statement that the ticket is a review of its parent and not some other child.
- **Trusting any `review_of`.** An agent could make a review of ticket A approve ticket B.

### Decision 6: Claims by instance id

- **Instance id.** `<data>/instance` holds `orch-<12 lowercase hex>` (from `secrets.token_hex(6)`), created with `O_EXCL` on first need and read on every start. A file with any other content is replaced and logged. It is local: a new node gets a new id.
- **Actor.** `beads.bd_env` adds `BEADS_ACTOR=<instance id>` to orch's own `bd` calls. The agents' environment does not get it.
- **Claim.** `beads.claim(db, tid)` runs `bd update <tid> --claim`. It replaces the seven `set_status(..., "in_progress")` calls. A non-zero exit means the ticket is held by another actor: orch logs `<tid>: claimed by <assignee>, skipped` once per ticket and assignee, counts no attempt and ends the job as "retry" with the ticket unchanged. The stall rule of the pass (architecture.md, Flow 6) keeps it from spinning.
- **Release.** `beads.set_status` clears the assignee in the same `bd update` (`--assignee ""`) when it moves a ticket out of `in_progress` and the row's assignee is the instance id. A person's assignee is never cleared.
- The guard (REQ-20) records the assignee after the claim, so it restores the instance id.

*Rejected:*
- **Leases (`bd heartbeat`, `bd reclaim`).** They need a heartbeat per job and a TTL, and they only matter with several loops per workspace, which `orch.lock` still forbids. They belong with handover and remote.
- **Keeping the git user as assignee.** Then Beads cannot tell orch's claim from a person's.
- **Dispatching over a person's claim.** A person who claimed a ticket is working on it.

### Decision 7: Recovery and migration at start

**Recovery.** After today's recovery of `runs` entries, orch lists `in_progress` tickets whose assignee is its instance id and that no running job of this process owns. At start no job runs, so each is set back to `open` (assignee cleared, no attempt counted) and logged `recovered interrupted run: <tid> (claim)`. An `in_progress` ticket whose assignee starts with `orch-` but is another id is listed as `claimed by another orch instance <id>` with the possibly-orphaned tickets and not changed.

**Migration.** At the first `orch run` start of this version, per database without `beads_migrated[<db>]`:

1. read the issues once (`open_issues` plus `closed_with_labels`, two `bd list` calls already in use);
2. for each `s["tickets"]` entry of that database whose ticket is in that list and whose row has no valid `orch` record, write the record (Decision 4);
3. when every write succeeded, set `beads_migrated[<db>]` to the ISO 8601 UTC time and log `state: <n> ticket records of <db> written to Beads`.

A failed write leaves `beads_migrated[<db>]` unset, so the next start tries again; a written record is skipped then, so it is idempotent. Closed tickets without hold labels are not migrated: they are not worked again unless a person reopens them, and then the next save writes the record.

**Downgrade.** `state.json` keeps every ticket record and is written as before, so an older orch reads it unchanged. It ignores `beads_migrated` and the `orch` metadata. It sets `in_progress` without a claim, so the instance id stays as assignee until a person or the next new orch clears it.

*Rejected:*
- **Migrating every record including closed tickets.** On this repo that is 649 `bd update` calls (Dolt commits) for tickets that are done.
- **Moving the records out of `state.json`.** It breaks the downgrade and every local reader (Decision 3).

### Decision 8: The guard covers the record

`guarded_state` returns the `orch` metadata text of the run's ticket as a fourth element (the raw text or `""`). `restore_ticket` writes the old text back with `--set-metadata orch=<old>` when it differs, or `--unset-metadata orch` when there was none, and reports `orch metadata changed` (without the values, which may be long). Only snapshot values reach `bd`.

*Rejected:*
- **Guarding every ticket's record.** It would need a snapshot of the whole database per run. The counter rule of Decision 3 covers other tickets as far as the counters go; the rest is R-179.

### Decision 9: Doctor and the fakes

`doctor._bd` also runs `bd update --help` and fails with `bd lacks --set-metadata` or `bd lacks --claim` (fix: `install bd 1.3.1 or later`) when the text does not list the flag. orch itself does not refuse to start: without the flags it logs once and keeps today's behaviour (Decision 4, and `claim` falls back to `set_status` with the same once-only log).

Both fake `bd`s (`tests/fakes/bd`, `tests/fakes/bd-go/main.go`) learn `--set-metadata`, `--unset-metadata`, a `metadata` object in `show`/`list` JSON, `--claim` with the actor from `BEADS_ACTOR` (default `fake`, today's value) and refusal with exit 1 when another actor holds an `in_progress` claim, and `--assignee ""`. The Go binaries are rebuilt with `build.py` and the manifest is updated (ADR-0005).

## Invariants

- **No push, tag or branch move is added.** Each `bd update` is a local Dolt commit; syncing Beads (`refs/dolt/data`) stays the person's push.
- **Branch moves only through `merge_into`.** `branch` from Beads only names which branch orch reviews and merges, and only when it passes Decision 3's check.
- **Hooks never stop the loop.** No hook event is added. `bd` write failures are logged and retried, never raised.
- **Agent output is data.** The record is parsed with `json.loads`, checked field by field, and no value becomes a `bd` or git option: `branch` must pass `check-ref-format` and name the ticket, ids must equal the dotted parent.

## Risks

| Risk | Mitigation |
|---|---|
| An agent rewrites the `orch` record of another ticket (R-179): lower counters on a node without a local copy, another branch, findings text | counters never go below the local copy; `branch` must name the ticket and pass the ref check; `review_of` must be the parent; findings and history are untrusted text as today; the run's own ticket is guarded (Decision 8) |
| More `bd` writes slow the loop or grow the Dolt history | one write per changed record and save, outside the state lock; the Workflow follow-up counts them per merged ticket |
| A person's claim now holds a ticket against orch | logged once per ticket; changed fragment; `bd update <id> --assignee ""` frees it |
| An older orch after a downgrade leaves the instance id as assignee | it does not read the assignee; documented in the ADR |

## Migration

Automatic at the first start (Decision 7). Nothing to do for a workspace except a `bd` with `--set-metadata` and `--claim` (bd 1.3.1); `orch doctor` reports it.
