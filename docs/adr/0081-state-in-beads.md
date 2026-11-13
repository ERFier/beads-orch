# ADR-0081: Shared state in Beads: the ticket record, the review mapping and claims

Status: Accepted · Date: 2026-10-30 · Candidate `beads-orch-1t6` · Spec `openspec/changes/state-in-beads` · Builds on [ADR-0046](0046-parallel-dispatch.md) (job records in `runs`, lock order), [ADR-0041](0041-change-ticket-tree.md) (reviews below their ticket), [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency), [ADR-0006](0006-loop-safeguards.md) (loop safeguards), [ADR-0012](0012-change-label-and-ticket-hierarchy.md) (dotted ids), [ADR-0013](0013-gate-stages-reuse-and-rerun.md) (gate reuse) and [ADR-0005](0005-ci-rebuild-and-compare-of-fake-bd-binaries.md) (fake `bd` binaries); ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0082](0082-gate-command-field.md) (D2): orch writes and unsets a second metadata key `test`, against 'never another key'; [ADR-0179](0179-closed-set-of-beads-metadata-keys.md) (D2).

## Context

- **Per-ticket state lives in one machine's file.** Measured on 2026-10-30, `.orchestra/state.json` of this repo has 524 KB. Of that, `tickets` has 438 KB in 649 ticket records (median 205 bytes, largest 7.5 KB, of which 6.4 KB is `history`; at most 8 history entries) and `index` has 23 KB in 652 entries. `reviews` has 1 entry. The rest is spec records (31 KB), candidates (15 KB), the pipeline (6 KB), decisions (5 KB) and ids (4 KB).
- **Nobody else can read it.** The attempt counters, the branch and the last findings of a ticket are only in that file. Another node that takes the workspace over (`beads-orch-vws`, handover), a remote orch (`beads-orch-4bz`) or the graph view (`beads-orch-fep`, which depends on this candidate since 2026-10-19) cannot see them. Losing the file loses the counters and the review mapping (`docs/architecture.md`, "State").
- **Ownership is guessed.** orch sets a ticket to `in_progress` with `bd update --status` and records the job in `state.json` `runs`. After a crash, recovery trusts that local list (ADR-0046) and lists every other `in_progress` ticket with a role as "possibly orphaned". Beads cannot tell which orch owns a ticket.
- **The user's input of 2026-10-20** (notes of `beads-orch-1t6`): state is either *shared* (meaningful on any node that takes the workspace over; it belongs in Beads) or *local* (meaningful only on the machine that runs orch; it must never go to git or Beads).
- **Code facts the decisions rely on** (`src/beads_orch/state.py`, `beads.py`, `kinds.py`, `archive.py`, `agents.py`, `loop.py`, `doctor.py`):
  - *One file holds all state.* `state.load_state` reads `.orchestra/state.json` of the system repo. `save_state` merges per entry against the copy loaded (`_State._base`) under `state.lock` and replaces the file. The sections are listed in `_DICT_SECTIONS`.
  - *The ticket record.* `state.tstate(s, db, tid)` returns `s["tickets"]["<db>:<tid>"]`, created with `attempts`, `review_rounds`, `sendbacks`, `replans`, `history`, `findings` and `branch`. Other fields are added on the way: `session`, `last_gate`, `gate_ok`, `review_tool`, `questions_at_replan`, `flaky_gates`, `had_defect`, `decision`, `sent_back`, `approval`, `approval_summary`, `human_approval`, `policy_labels_seen`.
  - *The review mapping.* `kinds` writes `s["reviews"]["<db>:<review>"] = <ticket>` when it creates a review ticket, and `process_review` sends a review without a mapping to `needs-human` ("review without a known ticket"). Since ADR-0041, `create_child` creates a review below its ticket, so the review id is `<ticket>.<n>`. Only a refused parent falls back to a `related` link.
  - *Ownership.* Seven places set a ticket to `in_progress` with `beads.set_status` (six in `kinds.py`, one in `archive.py`). The job is recorded in `s["runs"]` (ADR-0046). Recovery at start resets every recorded ticket and lists other `in_progress` tickets with a role as "possibly orphaned".
  - *The guard.* `agents.guarded_state` records status, assignee and orch-owned labels of the run's ticket; `restore_ticket` puts back what differs (REQ-20).
- **bd 1.3.1 has what is needed** (checked 2026-10-07 and again 2026-10-30): `bd update --set-metadata key=value` and `--unset-metadata key` (custom JSON per issue), `bd show --json` with a `metadata` object, `bd list --has-metadata-key`, `bd update --claim` (atomic: assignee = actor and status `in_progress`; refused when another actor holds the claim), and the actor name from `BEADS_ACTOR`. `bd batch` does not support metadata. Each write is one Dolt commit with auto-commit on. Beads is already Dolt-backed and already the only CLI orch calls, so this needs no new dependency (ADR-0004).
- **Agents can call `bd`** on their run's database (threat model, flow F9). Today they cannot write `state.json`; after this change they can write the `orch` metadata of any ticket of that database.
- **No saving is claimed; this adds `bd` writes.** Each changed ticket record costs one `bd update` per state save. The Workflow follow-up of the change counts these writes per merged ticket and compares the time per loop pass.

This ADR takes the first step of the candidate `beads-orch-1t6`: it classifies every key of `state.json` as shared or local, moves the shared per-ticket record and the review mapping into Beads, and lets orch claim the tickets it runs. The remaining shared sections stay in `state.json` for later changes.

Goals: every key of `state.json` is classified as shared or local; the shared per-ticket record and the review mapping are readable from Beads by any node; Beads records which orch instance owns an `in_progress` ticket; nothing an agent writes to Beads lets orch do more than today's `state.json` allows.

Non-goals: moving the other shared sections (`specs`, `wps`, `candidates`, `expedited`, `pipeline`, `pipeline_requests`, `decisions`, `ids`, question files, pending decisions); approval data (`approvals`, `approval`, `human_approval`, `policy_labels_seen`, `approval_summary`, `review_tool`), which decides merges and so stays local until a change gives it integrity; hold labels as `bd set-state` dimensions; leases (`bd heartbeat`, `bd reclaim`); several orch processes per workspace (`orch.lock` still allows one loop); handover (`beads-orch-vws`) and remote (`beads-orch-4bz`); a local SQLite store; reading `.beads/issues.jsonl` (orch still reads Beads only through `bd`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-409..REQ-415 (class `spec`); the new risk has the reserved id R-179. The MODIFIED requirements keep their names, so their mapping rows and test names stay valid.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-409 | State is classified as shared or local | shared-state | ADDED |
| REQ-410 | The shared ticket record lives in Beads | shared-state | ADDED |
| REQ-411 | orch reads the shared ticket record back with checks | shared-state | ADDED |
| REQ-412 | The review mapping comes from Beads when the local one is missing | shared-state | ADDED |
| REQ-413 | orch claims the tickets it runs | shared-state | ADDED |
| REQ-414 | Ticket records migrate to Beads once | shared-state | ADDED |
| REQ-415 | Doctor checks that bd supports metadata and claims | workspace-doctor | ADDED |
| — | orch restores the run's ticket after an agent run (also the `orch` metadata) | ticket-lifecycle-guard | MODIFIED |
| — | Recovery of an interrupted ticket (also tickets claimed by this instance) | dispatcher-lifecycle | MODIFIED |

## Decision

### Decision 1: Two kinds of state, moved one area at a time (REQ-409)

Every key and file of `.orchestra/` is *shared* or *local* (the user's input of 2026-10-20):

| Kind | Keys and files | Where after this change |
|---|---|---|
| shared, moved now | ticket fields `attempts`, `review_rounds`, `sendbacks`, `replans`, `history`, `findings`, `branch`, `sent_back`, `questions_at_replan`; `reviews`; the owner of an `in_progress` ticket | Beads (Decisions 2, 5, 6); `state.json` keeps a copy |
| shared, later | `specs`, `wps`, `candidates`, `expedited`, `pipeline`, `pipeline_requests`, `decisions`, `ids`, `gate_debt`, question files, pending decisions | `state.json` and files, unchanged; each moves in a later change |
| shared, needs integrity first | `approvals`, ticket fields `approval`, `human_approval`, `policy_labels_seen`, `approval_summary`, `review_tool`, `flaky_gates`, `had_defect`, `decision` | `state.json`, unchanged, until a change gives them integrity against agent writes |
| local | `runs`, `running`, `index`, `notified`, `paused`, `dispatch_pause`, `beads_migrated`, ticket fields `session`, `last_gate`, `gate_ok`; `orch.lock`, `state.lock`, `instance`, `runs.jsonl`, logs, `bin/` | the machine, never git or Beads |

`last_gate` and `gate_ok` are local because gate reuse (ADR-0013) depends on this machine's gate environment. `index` is a cache that `find_db` rebuilds. Paused providers stay local here; whether they are per account is left to a later change. `docs/architecture.md` carries the classification as a Shared/Local column of its state table.

Rejected:

- **Moving every shared section in one change.** It touches the pipeline, the ranking, specs, decisions and ids at once, each with its own merge rules in `save_state`. The ticket record is the part the graph and handover need first, and it has the simplest shape.
- **A separate Dolt database or SQLite for shared state.** Dolt needs a driver or the `dolt` CLI; SQLite does not travel with the Beads database. Beads is already Dolt-backed and already the CLI orch uses.

### Decision 2: The record is one metadata key `orch` holding JSON text (REQ-410)

orch writes `bd update <id> --set-metadata orch=<json>`. `<json>` is `json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)` of:

```
{"v": 1, "attempts": int, "review_rounds": int, "sendbacks": int, "replans": int,
 "history": [..last 20..], "findings": str|null, "branch": str|null,
 "sent_back": {...}|absent, "questions_at_replan": int|absent, "review_of": str|absent}
```

A field orch does not have for the ticket is left out. `history` keeps the last 20 entries (today's largest is 8); the local copy keeps all. When the text is over 16 KiB, the oldest history entries are dropped from the Beads copy until it fits, and then `findings` is cut to fit. orch never writes another metadata key and never removes one (except the guard's restore of `orch` itself, Decision 8).

On read, `metadata["orch"]` may be a string (parsed with `json.loads`) or an object (bd may return parsed JSON). Anything else, a parse error, `v != 1`, or a field of the wrong type makes that field absent; the whole record is absent when `v` is wrong.

Rejected:

- **One metadata key per field** (`--set-metadata attempts=1`). It mixes orch's fields with the user's own metadata keys, needs one flag per field and has no version.
- **`--metadata <json>`**, which sets the whole metadata object. It would overwrite metadata that people or other tools set.
- **`bd kv`.** It is per database, not per issue, so the record does not travel with its issue and the graph cannot read it from the issue.
- **Comments.** They are append-only text, not a structured record.

### Decision 3: `state.json` stays the local copy; Beads wins under checks (REQ-411)

`tstate` and every reader keep working on `s["tickets"]`. The Beads record is read only where orch already holds a fresh row of the ticket, so it costs no extra `bd` call:

- in `loop` when it dispatches a ticket (the `issue()` row of the run),
- in `process_review` for the reviewed ticket (its `issue()` row).

`shared.adopt(s, db, row)` merges a valid record into the local copy:

- `attempts`, `review_rounds`, `sendbacks`, `replans`, `questions_at_replan`: the larger of Beads and local. A Beads value below the local one is logged once per ticket and field: `state: <tid> <field> in Beads (<b>) below local (<l>); kept <l>`.
- `branch`: taken from Beads only if it equals the local value, or the local value is null and the Beads value names the ticket (its last `/`-component equals the id or starts with `<id>-`) and passes `git check-ref-format --branch` (the check `gitops` already uses). Otherwise it is ignored with a log line.
- `history`, `findings`, `sent_back`: taken from Beads when the local record is missing or has no history; otherwise local wins. They stay untrusted data, as today.
- A malformed record (not JSON, not an object, `v` not 1) is ignored with a log line and the local copy stays in use.

A ticket with no Beads record keeps the local copy, which is written to Beads at the next save that changes it, or by the migration (Decision 7).

Rejected:

- **Dropping the local copy.** Every `tstate` would need a `bd show`, `orch status` would call `bd` per ticket, and an older orch could not run after a downgrade.
- **Beads wins without checks.** An agent of another ticket could lower the counters of a ticket and evade the loop safeguards (ADR-0006), or set `branch` to another ticket's branch, so orch would review and merge the wrong branch.

### Decision 4: Writes after the save, outside the lock, never fatal (REQ-410)

`save_state` already computes which `tickets` entries changed against `_base`. After it has written the file and released `state.lock`, it hands those keys to `shared.write(changed)`, which runs one `bd update <id> --set-metadata orch=<json>` per changed record whose shared fields differ from the last record written in this process.

- The write runs under the database's bd lock only (ADR-0046 lock order: the state lock is not held).
- A failing write is logged `state: <tid> not written to Beads: <reason>` and the key goes into the in-memory retry set of the process; the next save retries it. A write never raises into the loop.
- When `bd` rejects the flag (exit code non-zero and `unknown flag` in its error), the database is marked unsupported for the process, logged once (`state: bd in <db> has no --set-metadata; shared state stays local`), and no further write is tried. That is today's behaviour.
- The review mapping is written as `review_of` in the review ticket's record when `kinds` creates the review.

No saving is claimed: this adds one `bd update` per changed record and save. The Workflow follow-up counts them.

Rejected:

- **Writing inside the state lock.** A slow `bd` would hold every other job's save.
- **`bd batch`.** It does not support metadata in bd 1.3.1.
- **Writing at every save regardless of change.** It would add a Dolt commit per save even when nothing changed.

### Decision 5: The review mapping from Beads (REQ-412)

`process_review` reads `s["reviews"]` first. When it has no entry, it reads `review_of` of the review ticket's own record (from its dispatch row) and uses it only if `review_of` is the dotted parent of the review id (`<review> == <review_of>.<n>`, ADR-0012). Any other value is ignored with `<review>: review_of <value> is not its parent; ignored`, and the review goes to `needs-human` as today.

Rejected:

- **A `related` or new dependency type for the mapping.** The parent link already exists for reviews created since ADR-0041; the record adds the explicit statement that the ticket is a review of its parent and not some other child.
- **Trusting any `review_of`.** An agent could make a review of ticket A approve ticket B.

### Decision 6: Claims by instance id (REQ-413)

- **Instance id.** `<data>/instance` holds `orch-<12 lowercase hex>` (from `secrets.token_hex(6)`), created with `O_EXCL` on first need and read on every start. A file with any other content is replaced and logged. It is local: a new node gets a new id.
- **Actor.** `beads.bd_env` adds `BEADS_ACTOR=<instance id>` to orch's own `bd` calls. The agents' environment does not get it.
- **Claim.** `beads.claim(db, tid)` runs `bd update <tid> --claim`. It replaces the seven `set_status(..., "in_progress")` calls. A non-zero exit means the ticket is held by another actor: orch logs `<tid>: claimed by <assignee>, skipped` once per ticket and assignee, counts no attempt and ends the job as "retry" with the ticket unchanged. The stall rule of the pass (`docs/architecture.md`, Flow 6) keeps it from spinning.
- **Release.** `beads.set_status` clears the assignee in the same `bd update` (`--assignee ""`) when it moves a ticket out of `in_progress` and the row's assignee is the instance id. A person's assignee is never cleared.
- The guard (REQ-20) records the assignee after the claim, so it restores the instance id.

Rejected:

- **Leases (`bd heartbeat`, `bd reclaim`).** They need a heartbeat per job and a TTL, and they only matter with several loops per workspace, which `orch.lock` still forbids. They belong with handover and remote.
- **Keeping the git user as assignee.** Then Beads cannot tell orch's claim from a person's.
- **Dispatching over a person's claim.** A person who claimed a ticket is working on it.

### Decision 7: Recovery, migration and downgrade at start (REQ-414; Recovery of an interrupted ticket, modified)

**Recovery.** After today's recovery of `runs` entries, orch lists `in_progress` tickets whose assignee is its instance id and that no running job of this process owns. At start no job runs, so each is set back to `open` (assignee cleared, no attempt counted) and logged `recovered interrupted run: <tid> (claim)`. An `in_progress` ticket whose assignee starts with `orch-` but is another id is listed as `claimed by another orch instance <id>` with the possibly-orphaned tickets and not changed; `orch status` shows the same.

**Migration.** At the first `orch run` start of this version, per database without `beads_migrated[<db>]`:

1. read the issues once (`open_issues` plus `closed_with_labels`, two `bd list` calls already in use);
2. for each `s["tickets"]` entry of that database whose ticket is in that list and whose row has no valid `orch` record, write the record (Decision 4);
3. when every write succeeded, set `beads_migrated[<db>]` to the ISO 8601 UTC time and log `state: <n> ticket records of <db> written to Beads`.

A failed write leaves `beads_migrated[<db>]` unset, so the next start tries again; a written record is skipped then, so it is idempotent. Closed tickets without hold labels are not migrated: they are not worked again unless a person reopens them, and then the next save writes the record.

**Downgrade.** `state.json` keeps every ticket record and is written as before, so an older orch reads it unchanged. It ignores `beads_migrated` and the `orch` metadata. It sets `in_progress` without a claim, so the instance id stays as assignee until a person or the next new orch clears it.

Rejected:

- **Migrating every record including closed tickets.** On this repo that is 649 `bd update` calls (Dolt commits) for tickets that are done.
- **Moving the records out of `state.json`.** It breaks the downgrade and every local reader (Decision 3).

### Decision 8: The guard covers the record (orch restores the run's ticket after an agent run, modified)

`guarded_state` returns the `orch` metadata text of the run's ticket as a fourth element (the raw text or `""`). `restore_ticket` writes the old text back with `--set-metadata orch=<old>` when it differs, or `--unset-metadata orch` when there was none, and reports `orch metadata changed` (without the values, which may be long). Only snapshot values reach `bd`.

Rejected:

- **Guarding every ticket's record.** It would need a snapshot of the whole database per run. The counter rule of Decision 3 covers other tickets as far as the counters go; the rest is R-179.

### Decision 9: Doctor and the fakes (REQ-415)

`doctor._bd` also runs `bd update --help` and fails with `bd lacks --set-metadata` or `bd lacks --claim` (fix: `install bd 1.3.1 or later`) when the text does not list the flag. orch itself does not refuse to start: without the flags it logs once per database and keeps today's behaviour (Decision 4, and `claim` falls back to `set_status` with the same once-only log).

Both fake `bd`s (`tests/fakes/bd`, `tests/fakes/bd-go/main.go`) learn `--set-metadata`, `--unset-metadata`, a `metadata` object in `show`/`list` JSON (absent when empty), `--claim` with the actor from `BEADS_ACTOR` (default `fake`, today's value) and refusal with exit 1 when another actor holds an `in_progress` claim, and `--assignee ""`. The Go binaries are rebuilt with `build.py` and the manifest is updated (ADR-0005).

### Invariants

- **No push, tag or branch move is added.** Each `bd update` is a local Dolt commit; syncing Beads (`refs/dolt/data`) stays the person's push.
- **Branch moves only through `merge_into`.** `branch` from Beads only names which branch orch reviews and merges, and only when it passes Decision 3's check.
- **Hooks never stop the loop.** No hook event is added. `bd` write failures are logged and retried, never raised.
- **Agent output is data.** The record is parsed with `json.loads`, checked field by field, and no value becomes a `bd` or git option: `branch` must pass `check-ref-format` and name the ticket, ids must equal the dotted parent.
- **No `shell=True`.** Every new `bd` call is an argument list; the record text is one argument value (`orch=<json>`) behind the fixed flag `--set-metadata`.
- **Local state stays local.** `session`, `last_gate`, `gate_ok`, provider pauses and `runs` entries never reach a `bd` call (REQ-409).

## Implementation guidance

The tasks of `openspec/changes/state-in-beads/tasks.md` (2–10) cut this into tickets; each names its tests. Tickets that run `bd`, parse agent-writable metadata or touch the guard are `security-sensitive` (tasks 3–7).

- `src/beads_orch/shared.py` (new; imports `beads` and the standard library; `state` imports it only inside `save_state`, so there is no import cycle):
  - `SHARED_FIELDS: tuple[str, ...]` = `("attempts", "review_rounds", "sendbacks", "replans", "history", "findings", "branch", "sent_back", "questions_at_replan")`; `HISTORY_KEEP = 20`; `MAX_BYTES = 16 * 1024`; `INSTANCE_RE = re.compile(r"^orch-[0-9a-f]{12}$")`.
  - `instance_id() -> str`: reads `<data>/instance`; creates it with `os.open(..., O_CREAT | O_EXCL | O_WRONLY)` when missing; replaces a file not matching `INSTANCE_RE` and logs it. Cached per process.
  - `record_of(entry: dict, review_of: str | None = None) -> str`: Decision 2 (compact, sorted, last 20 history entries, 16 KiB cap: drop oldest history, then cut `findings`).
  - `parse(row: dict) -> dict | None`: Decision 2 read rules (string or object; `v == 1`; field-by-field types; a wrong field is dropped).
  - `adopt(s: dict, db: str, row: dict) -> None`: Decision 3 rules and log lines.
  - `review_of(row: dict) -> str | None`: the parsed `review_of` only when the row id is `<review_of>.<n>` (Decision 5), else `None` with the log line.
  - `write(changed: Iterable[str]) -> None`: Decision 4, with a module-level last-written map `dict[str, str]`, a retry set `set[str]` and an unsupported set `set[str]` of databases; catches `OSError`, `RuntimeError` and `subprocess.SubprocessError` and never raises.
  - `migrate(s: dict) -> None`: Decision 7 migration.
- `src/beads_orch/state.py`: `save_state` collects the changed `tickets` keys and calls `shared.write` after the file is written and `state.lock` is released; `beads_migrated` is a top-level dict section (`_DICT_SECTIONS`).
- `src/beads_orch/beads.py`: `bd_env` adds `BEADS_ACTOR`; `claim(db: str, tid: str) -> str | None` returns `None` on success or the holder's assignee; `set_status` clears orch's own assignee when a claimed ticket leaves `in_progress`; `set_metadata(db: str, tid: str, key: str, value: str) -> None` and `unset_metadata(db: str, tid: str, key: str) -> None`; an `unknown flag` refusal falls back to `set_status` and logs once per database.
- `src/beads_orch/kinds.py`, `archive.py`: the seven `set_status(..., "in_progress")` become `claim`; a refusal logs `<tid>: claimed by <assignee>, skipped` once per ticket and assignee and returns "retry" without an attempt. `kinds` writes `review_of` when it creates a review; `process_review` adopts the reviewed ticket's row and falls back to `shared.review_of`.
- `src/beads_orch/agents.py`: `guarded_state` returns a four-tuple; `restore_ticket` restores or unsets `orch` (Decision 8); the agent environment never carries orch's `BEADS_ACTOR` (a test pins it).
- `src/beads_orch/loop.py`: `adopt` with the dispatch row before the processor runs; claim recovery after the `runs` recovery; `shared.migrate` at start after recovery. `cli.py`: `orch status` lists tickets claimed by another orch instance.
- `src/beads_orch/doctor.py`: `_bd` probes `bd update --help` (Decision 9).
- Docs: `docs/architecture.md` (Shared/Local column for every state row, rows for the `orch` metadata, `beads_migrated` and `<data>/instance`, recovery, the `shared.py` module row), `docs/beads.md` (section "orch's record and claims"), `docs/reference/labels.md` (the assignee), an `added` and a `changed` fragment. The security architect adds the threat-model rows and the index lines REQ-409..REQ-415 in a separate ticket.
- Tests, offline with the fakes: `tests/unit/test_shared.py` (`test_req413_instance_id`, `test_req410_record_of`, `test_req411_adopt`, `test_req412_review_of`), `tests/integration/test_req_claims.py` (`test_req413_claims`, `test_recovery_claim`), `tests/integration/test_req_shared_record.py` (`test_req410_write`, `test_req409_local_stays_local`, `test_req414_migration`), `tests/unit/test_agents.py` (the guard case), `tests/unit/test_doctor_parse.py` and `tests/integration/test_doctor_checks.py` (`test_req415_bd_flags`), `tests/integration/test_fake_bd.py` (both fakes), and one e2e test `tests/e2e/test_shared_state.py::test_req411_counters_survive_lost_state`. No existing test is weakened; tests that expect the assignee `fake` after orch's own claim change to the instance id.

## Consequences

- **New:** the `state.json` key `beads_migrated` (older versions ignore it); the Beads issue metadata key `orch`; the assignee `orch-<12 hex>`; the file `<data>/instance`; the module `shared.py`. `BEADS_ACTOR` is set in the environment of orch's own `bd` calls only. No new `orch.toml` key, step name, result-file field, journal field, hook event, kind, label, CLI command or option, or dependency.
- **BREAKING (a `changed` fragment):** only in that orch no longer dispatches a ticket that another actor has claimed (a person's `bd update --claim` holds it against orch), and the assignee of a ticket orch runs is its instance id instead of the git user. `state.json` is read and written as before, and every `orch.toml` key stays compatible.
- **Security.** Agents can now write data orch reads back: the `orch` metadata of any ticket of their run's database. Counters never go below the local copy, `branch` must name the ticket and pass the ref check, `review_of` must be the dotted parent, text fields stay untrusted data, and the run's own ticket is guarded (Decision 8). `BEADS_ACTOR` never reaches the agent's environment, so an agent's `bd --claim` does not claim as orch. Approval data stays out of Beads. The threat-model rows, the assessment and the requirement-index lines are the security architect's separate ticket.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | An agent rewrites the `orch` record of another ticket (R-179): lower counters on a node without a local copy, another branch, findings text. | Counters never go below the local copy; `branch` must name the ticket and pass the ref check; `review_of` must be the parent; findings and history are untrusted text as today; the run's own ticket is guarded (Decision 8). The residual risk (a node without a local copy trusts Beads counters) is accepted, like labels under F9. |
  | More `bd` writes slow the loop or grow the Dolt history. | One write per changed record and save, outside the state lock; the Workflow follow-up counts them per merged ticket and compares the time per loop pass. |
  | A person's claim now holds a ticket against orch. | Logged once per ticket and assignee; `changed` fragment; `bd update <id> --assignee ""` frees it. |
  | An older orch after a downgrade leaves the instance id as assignee. | It does not read the assignee; a person or the next new orch clears it (Decision 7). |

- **Migration:** automatic at the first `orch run` start (Decision 7). Nothing to do for a workspace except a `bd` with `--set-metadata` and `--claim` (bd 1.3.1 or later); `orch doctor` reports it. Without those flags orch keeps today's behaviour. Downgrade: an older orch reads `state.json` unchanged and ignores the new key and the metadata.
- **Follow-ups:** later changes move the other shared sections (Decision 1, "shared, later") and give approval data integrity; handover (`beads-orch-vws`), remote (`beads-orch-4bz`) and the graph (`beads-orch-fep`) read the record from Beads.
