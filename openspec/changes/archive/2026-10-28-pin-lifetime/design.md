# Design

## Context

Code facts the decisions rely on (`src/beads_orch/candidates.py`, `cli.py`, `kinds.py`, `pipeline.py`, ADR-0025):

- **Storage.** Pins are candidate ids in `state["candidates"]["pins"]`; `candidates._pins` reads them (deduplicated, `id_ok` only) and converts a legacy `pinned` list of batch names. `entry(s)["pinned"]` is that list. `"candidates"` is merged per field on save (`state._DICT_SECTIONS`), so a pin written by the command and a ranking stored by the loop do not overwrite each other; two writers of the same field keep the rule "the saver wins", logged.
- **Setting.** `cli._candidates_pin` accepts only ids for which `_open_candidate` (one `issue(db, id)` per repo until found, `candidates.is_candidate`) is true, and replaces the list. `pin --clear` empties it.
- **Use.** `candidates.rows` puts batches holding a pinned candidate first, by their earliest pin; `missing_pinned` lists pins in no stored batch, shown as `pinned candidate <id> is not in this ranking` and as `missing_pinned` in `--json`. `candidates.store` keeps the pins and logs `candidates: pinned candidate <id> is not in ranking <tid>`. `build_input` hands `pinned: [{"id", "batch"}]` to the ranker. The pipeline chooses its batch through `candidates.rows`.
- **Candidates.** `candidates.is_candidate(i)` is true for an issue that is not closed, not an epic, has the label `openspec-candidate`, no `role:` label and no hold label (`beads.HOLD_LABELS`).
- **Ranking input.** `build_input` reads one `bd list --all` per repo (`_rows_of`, REQ of "The ranking input groups runs without extra bd calls") and fails with `CandidatesError` when a repo cannot be read; the rank kind (`kinds.py`) then fails the ranking run.
- **Pipeline.** `_note_proposed` records `{change, batch, candidates, ticket, …}` in `entry.proposed` when the proposal is merged or reviewed and waiting for `approve-proposal`. `_close_candidates` closes every candidate of `change_candidates(...)` that `is_candidate` still accepts and skips the others.
- **Showing.** `_candidates_show` already reads Beads (`open_ticket`, `_ranking_needs_human`) and saves the state (`shown`).

Goals: a pin disappears once its candidate is closed, stops being a candidate or is proposed, with one log line, so that the views, the ranker input and later re-filed candidates no longer see it.

Non-goals: pins in Beads, new pin commands, dropping pins for held candidates, changing the shown order or the ranker prompt.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirement gets the reserved id REQ-293 (reserved with `orch-agent ids REQ-`) and class `spec` in the threat model's Requirement index. The ADR number ADR-0056 is reserved as well.

| ID | Requirement | Capability |
|---|---|---|
| REQ-293 | A pin ends when it is used up | candidate-ranking |

## Decisions

### Decision 1: Pins stay in `state.json`

The pin list keeps its place and shape (`candidates.pins`); orch removes used-up ids from it. ADR-0025 says a pin writes nothing to Beads, and this change keeps that.

Rejected:
- **A `pinned` label on the candidate in Beads** (the candidate's alternative). It would end the pin on close for free and survive a lost `state.json`, but it moves state into Beads, needs label writes from a short command, gives up the pin order (labels have none), and is the subject of its own candidate (state in Beads, `beads-orch-1t6`).
- **Filtering stale pins only when reading** (keep them in the state, hide them in views and input). Point 3 of the Why stays: a reopened or re-filed candidate would jump to the front again.

### Decision 2: When a pin is used up

A pin of id `x` is used up, with its reason, when:

| Condition | Reason |
|---|---|
| the issue `x` is closed | `closed` |
| `x` is open but has no `openspec-candidate` label, or has a `role:` label | `not a candidate` |
| no repo has an issue `x` (every repo was read) | `not found` |
| the pipeline recorded a proposal whose `candidates` hold `x` | `proposed in <ticket>` |

A pure helper `candidates.pin_spent(cid, issues) -> str | None` takes the issues found for `x` across the repos and returns the reason or `None`. An open issue with the label and without a `role:` label is not used up, also when it is an epic or carries a hold label: those states are temporary or human decisions, and the pin stays until the human clears it.

Rejected:
- **`not is_candidate(i)` as the rule.** It would drop the pin of a candidate that is held (`needs-human`, `awaiting-review`) for a moment.
- **Dropping at proposal creation** (`_create_proposal`). A proposal that is dropped or fails would lose the human's pin; at `_note_proposed` the change exists.
- **Dropping when the change is merged or released.** The proposal is the step that "takes" the batch; after it the pin has no ranking left to order.

### Decision 3: Where pins are checked

1. **Ranking run.** `build_input` already has the rows of every repo. For each pin it collects the rows with that id and calls `pin_spent`. Used-up pins are left out of `doc["pinned"]` and named in a new field of the frozen dataclass `RankInput`, `spent: tuple[tuple[str, str], ...]` (id, reason, pin order). The rank kind, right after `build_input`, calls `drop_pins` with them, logs the lines and saves the state before the agent runs. No extra `bd` call.
2. **`propose` step.** `_note_proposed` calls `drop_pins` for the proposal's `candidates` with the reason `proposed in <proposal ticket>`.
3. **`close-candidates` step.** After each successful `bd_close`, `drop_pins` for that id with the reason `closed`. Skipped ids are left to the next check.
4. **`orch candidates`.** `_candidates_show`, before computing the rows, reads each pin that is in no stored batch with `issue(db, id)` for every repo and calls `pin_spent` with the issues found. It drops the used-up ones (log lines and the state saved with `shown`). If any `issue` call for a pin raises, that pin is kept and nothing is logged for it. Pins inside a stored batch are not read: the ranking, the `propose` and the `close-candidates` step cover them.

`orch candidates pin` is unchanged: it already refuses ids that are not open candidates.

Rejected:
- **Checking every pin in `orch candidates`.** It reads Beads for pins whose batch is in the ranking, which the other three points cover; the bounded read is only for the pins the view would report as missing.
- **Checking pins in every loop pass.** It adds `bd` calls to a path that has none for pins today.

### Decision 4: Dropping

`candidates.drop_pins(s, spent) -> list[str]` takes `(id, reason)` pairs, removes those ids from `entry(s)["pinned"]` keeping the order of the others, writes `s["candidates"]["v"] = 1`, `pins` (the remaining list) and `pinned = []` (as `_candidates_pin` does), and returns one line `candidates: pin of <id> used up (<reason>)` per id that was pinned. Ids that are not pinned give no line and do not change the state. The caller logs the lines and saves the state as it does today; the per-field merge and the "saver wins" rule apply unchanged. The id is printed only after `id_ok`; the ticket in `proposed in <ticket>` is the proposal ticket orch created.

Rejected: a separate journal or hook event for a used-up pin (the log line is the record, as for the other candidate lines).

## Invariants

- No push, tag, merge or shell; no new subprocess kind. `orch candidates` makes at most one `bd show` per repo per pin outside the stored batches; no other path adds a `bd` call.
- A plugin hook can never stop the loop: no hook event is added; the pipeline steps keep their exception handling (a failing `drop_pins` cannot happen, it only edits the dict).
- Ticket text never becomes code or an argument: pins are compared as ids that passed `id_ok`.
- `state.json`, `orch.toml`, result files and the journal keep their shape.

## Risks / Trade-offs

- **A pin dropped while the human sets a new one.** The command and the loop write the same field `pins`; as today the saver wins and the merge logs `state: concurrent change to candidates[pins]`. The human re-runs `orch candidates pin`.
- **A candidate reopened right after its pin was dropped** has no pin: that is the intended effect (Why, point 3); the human pins it again.
- **A closed candidate whose batch is still in the stored ranking** and that was closed by hand keeps its pin until the next ranking run; its batch stays first in the view until then. The pipeline already skips a batch whose candidates are all closed.

## Migration Plan

None: existing `candidates.pins` lists are read as today; used-up ids leave them at the next check, each with its log line.

## Open Questions

None.
