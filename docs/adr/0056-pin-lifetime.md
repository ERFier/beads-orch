# ADR-0056: Pin lifetime — a pin ends when it is used up

Status: Accepted · Date: 2026-10-28 · Candidate `beads-orch-ctqw` · Spec `openspec/changes/pin-lifetime` · Builds on ADR-0025 (Decisions 4 and 6)

## Context

- **Pins outlive their candidates.** On 2026-10-27 the user pinned `beads-orch-gjf0` and `beads-orch-hbro` with `orch candidates pin`. The change `release-step-holds` (`beads-orch-ioye`) covered both, its `close-candidates` step closed them, and 0.34.2 was released at 18:31 UTC. At 21:15 UTC `state.json` still held `candidates.pins = [gjf0, hbro]`, and every `orch candidates` showed `pinned candidate beads-orch-gjf0 is not in this ranking` (the same for `hbro`, and both in `missing_pinned` of `--json`). Earlier pins (`awqn`, `dxl`) behaved the same way.
- **Why it matters.**
  1. Noise in every candidates view and in the JSON (`missing_pinned`).
  2. The ranking input (`pinned`) hands closed ids to the ranker, whose prompt says it "may not drop" a pinned candidate.
  3. A reopened or re-filed candidate with a stale pin jumps to the front without a fresh human decision.
  4. `orch candidates pin` replaces the whole list, so a human adding a pin restates it and carries stale ids along; a closed id is then refused (`is not an open candidate`, exit 1).
- **The code never removes a pin.** `cli._candidates_pin` accepts only open candidates (`_open_candidate`), but afterwards `candidates._pins` reads `state["candidates"]["pins"]` as it is, and `candidates.rows`, `_pin_index` and `missing_pinned` only compare pins with the stored batches. Neither the ranking run, the `propose` step nor the `close-candidates` step of the pipeline touches the pins.

This ADR takes the candidate `beads-orch-ctqw`.

Code facts the decisions rely on (ADR-0025; `src/beads_orch/candidates.py`, `cli.py`, `kinds.py`, `pipeline.py`):

- **Storage.** Pins are candidate ids in `state["candidates"]["pins"]`; `candidates._pins` reads them (deduplicated, `id_ok` only) and converts a legacy `pinned` list of batch names. `entry(s)["pinned"]` is that list. `"candidates"` is merged per field on save (`state._DICT_SECTIONS`), so a pin written by the command and a ranking stored by the loop do not overwrite each other; two writers of the same field keep the rule "the saver wins", logged.
- **Setting.** `cli._candidates_pin` accepts only ids for which `_open_candidate` (one `issue(db, id)` per repo until found, `candidates.is_candidate`) is true, and replaces the list. `pin --clear` empties it.
- **Use.** `candidates.rows` puts batches holding a pinned candidate first, by their earliest pin; `missing_pinned` lists pins in no stored batch, shown as `pinned candidate <id> is not in this ranking` and as `missing_pinned` in `--json`. `candidates.store` keeps the pins and logs `candidates: pinned candidate <id> is not in ranking <tid>`. `build_input` hands `pinned: [{"id", "batch"}]` to the ranker. The pipeline chooses its batch through `candidates.rows`.
- **Candidates.** `candidates.is_candidate(i)` is true for an issue that is not closed, not an epic, has the label `openspec-candidate`, no `role:` label and no hold label (`beads.HOLD_LABELS`).
- **Ranking input.** `build_input` reads one `bd list --all` per repo (`_rows_of`, requirement "The ranking input groups runs without extra bd calls") and fails with `CandidatesError` when a repo cannot be read; the rank kind (`kinds.process_rank`) then fails the ranking run.
- **Pipeline.** `_note_proposed` records `{change, batch, candidates, ticket, …}` in `entry.proposed` when the proposal is merged or reviewed and waiting for `approve-proposal`. `_close_candidates` closes every candidate of `change_candidates(...)` that `is_candidate` still accepts and skips the others.
- **Showing.** `_candidates_show` already reads Beads (`open_ticket`, `_ranking_needs_human`) and saves the state (`shown`).

Goals: a pin disappears once its candidate is closed, stops being a candidate or is proposed, with one log line, so that the views, the ranker input and later re-filed candidates no longer see it.

Non-goals: pins in Beads, new pin commands (`--add`, `--remove`), dropping pins for held candidates or epics, changing the shown order, the ranker prompt or the ranking result fields.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The change adds one requirement to `candidate-ranking`, with the id REQ-293 reserved with `orch-agent ids REQ-` and class `spec` in the Requirement index of `docs/security/threat-model.md`. ADR-0056 was reserved with `orch-agent ids ADR-`. No new risk id.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-293 | `spec` | A pin ends when it is used up | `candidate-ranking` |

## Decision

### 1. Pins stay in `state.json`

The pin list keeps its place and shape (`candidates.pins`); orch removes used-up ids from it. ADR-0025 says a pin writes nothing to Beads, and this ADR keeps that.

Rejected:

- **A `pinned` label on the candidate in Beads** (the alternative named in the candidate). It would end the pin on close for free and survive a lost `state.json`, but it moves state into Beads, needs label writes from a short command, gives up the pin order (labels have none), and is the subject of its own candidate (state in Beads, `beads-orch-1t6`).
- **Filtering stale pins only when reading** (keep them in the state, hide them in views and input). Point 3 of the Context stays: a reopened or re-filed candidate would jump to the front again.

### 2. When a pin is used up (REQ-293)

A pin of id `x` is used up, with its reason, when:

| Condition | Reason |
|---|---|
| the issue `x` is closed | `closed` |
| `x` is open but has no `openspec-candidate` label, or has a `role:` label | `not a candidate` |
| no repo has an issue `x` (every repo was read) | `not found` |
| the pipeline recorded a proposal whose `candidates` hold `x` | `proposed in <ticket>` |

A pure helper `candidates.pin_spent(cid, issues) -> str | None` takes the issues found for `x` across the repos and returns the reason or `None`. An open issue with the label and without a `role:` label is not used up, also when it is an epic or carries a hold label: those states are temporary or human decisions, and the pin stays until the human clears it. With issues of the same id in several repos, one open candidate keeps the pin.

Rejected:

- **`not is_candidate(i)` as the rule.** It would drop the pin of a candidate that is held (`needs-human`, `awaiting-review`) for a moment.
- **Dropping at proposal creation** (`_create_proposal`). A proposal that is dropped or fails would lose the human's pin; at `_note_proposed` the change exists.
- **Dropping when the change is merged or released.** The proposal is the step that "takes" the batch; after it the pin has no ranking left to order.

### 3. Where pins are checked (REQ-293)

1. **Ranking run.** `build_input` already has the rows of every repo. For each pin it collects the rows with that id and calls `pin_spent`. Used-up pins are left out of `doc["pinned"]` and named in a new field of the frozen dataclass `RankInput`, `spent: tuple[tuple[str, str], ...]` (id, reason, in pin order). The rank kind, right after `build_input`, calls `drop_pins` with them, logs the lines and saves the state before the agent runs. No extra `bd` call.
2. **`propose` step.** `_note_proposed` calls `drop_pins` for the proposal's `candidates` with the reason `proposed in <proposal ticket>`.
3. **`close-candidates` step.** After each successful `bd_close`, `drop_pins` for that id with the reason `closed`. Skipped ids are left to the next check.
4. **`orch candidates`.** `_candidates_show`, before computing the rows, reads each pin that is in no stored batch with `issue(db, id)` for every repo and calls `pin_spent` with the issues found. It drops the used-up ones (log lines, and the state saved with `shown`). If any `issue` call for a pin raises, that pin is kept and nothing is logged for it. Pins inside a stored batch are not read: the ranking, the `propose` and the `close-candidates` step cover them.

`orch candidates pin` and `pin --clear` are unchanged: the command already refuses ids that are not open candidates, and a pin is still never written to Beads.

Rejected:

- **Checking every pin in `orch candidates`.** It reads Beads for pins whose batch is in the ranking, which the other three points cover; the bounded read is only for the pins the view would report as missing.
- **Checking pins in every loop pass.** It adds `bd` calls to a path that has none for pins today.

### 4. Dropping (REQ-293)

`candidates.drop_pins(s, spent) -> list[str]` takes `(id, reason)` pairs, removes those ids from `entry(s)["pinned"]` keeping the order of the others, writes `s["candidates"]["v"] = 1`, `pins` (the remaining list) and `pinned = []` (as `_candidates_pin` does), and returns one line

```
candidates: pin of <id> used up (<reason>)
```

per id that was pinned, `<reason>` being one of `closed`, `not a candidate`, `not found` or `proposed in <ticket>`. Ids that are not pinned give no line and do not change the state. The caller logs the lines and saves the state as it does today; the per-field merge and the "saver wins" rule apply unchanged. The id is printed only after `id_ok`; the ticket in `proposed in <ticket>` is the proposal ticket orch created.

Rejected:

- **A separate journal or hook event for a used-up pin.** The log line is the record, as for the other candidate lines.

### 5. Compatibility

The change is not BREAKING for `orch.toml`, `state.json`, result files or the journal: `candidates.pins` keeps its shape and meaning; only ids that are used up leave it. It adds no `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, prompt placeholder, CLI command or option, module or dependency. `RankInput.spent` is a field of an in-process dataclass, not a contract; the ranking input document handed to the agent keeps its fields (`pinned` lists only open pins). The bundled ranker prompt is unchanged. `tests/fakes/` is unchanged; one `fixed` changelog fragment (`changelog.d/+pin-lifetime.fixed.md`).

## Invariants

- **No push, tag, merge or shell;** no new subprocess kind. `orch candidates` makes at most one `bd show` per repo per pin outside the stored batches; no other path adds a `bd` call.
- **A plugin hook can never stop the loop:** no hook event is added; the pipeline steps keep their exception handling (`drop_pins` cannot fail, it only edits the dict).
- **Ticket text never becomes code or an argument:** pins are compared as ids that passed `id_ok`.
- **A pin is never written to Beads.**
- `state.json`, `orch.toml`, result files and the journal keep their shape.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **A pin dropped while the human sets a new one.** The command and the loop write the same field `pins`. | As today the saver wins and the merge logs `state: concurrent change to candidates[pins]`. The human re-runs `orch candidates pin`. |
| **A candidate reopened right after its pin was dropped** has no pin. | The intended effect (Context, point 3); the human pins it again. |
| **A closed candidate whose batch is still in the stored ranking** and that was closed by hand keeps its pin until the next ranking run; its batch stays first in the view until then. | The pipeline already skips a batch whose candidates are all closed; the next ranking run drops the pin. |
| **`bd` fails in `orch candidates`.** | The pin is kept and no line is logged; the next check decides. |

Security (no threat-model ticket in this change; the security architect owns the threat model):

- No new flow, read, write or trust-boundary crossing; `orch candidates` reads issues it could already read through `_open_candidate`, bounded per pin outside the stored batches.
- The new log line holds an id that passed `id_ok`, a fixed reason, and a proposal ticket id orch created.
- REQ-293 is a `spec` requirement; no `security` REQ and no new `R-` id.

## Implementation guidance

### `src/beads_orch/candidates.py` (Decisions 2 and 4)

```python
@dataclass(frozen=True)
class RankInput:
    doc: dict  # the input document handed to the ranking agent
    spent: tuple[tuple[str, str], ...] = ()  # (pin id, reason) of used-up pins, pin order


def pin_spent(cid: str, issues: list[dict]) -> str | None:
    """Decision 2. None when any issue with id `cid` is open with the label
    `openspec-candidate` and without a `role:` label; else "not a candidate" when any of them
    is open; else "closed" when any is closed; else "not found"."""


def drop_pins(s: dict, spent: Iterable[tuple[str, str]]) -> list[str]:
    """Decision 4. Remove the pinned ids among `spent`, keep the order of the others; only when
    one was removed write s["candidates"]["v"] = 1, "pins" and "pinned" = []. Return one
    `candidates: pin of <id> used up (<reason>)` per removed id."""
```

- `build_input`: for each pin, collect the rows with that id from the rows it already read, call `pin_spent`; leave used-up ids out of `doc["pinned"]` and return them as `spent`, in pin order. No extra `bd` call.

### `src/beads_orch/kinds.py` (Decision 3, point 1)

- `process_rank`: right after `candidates.build_input`, `lines = candidates.drop_pins(s, inp.spent)`; log each line; save the state when `lines` is not empty; then go on as today.

### `src/beads_orch/pipeline.py` (Decision 3, points 2 and 3)

- `_note_proposed`: `drop_pins(s, [(c, f"proposed in {p['ticket']}") for c in p["candidates"]])`, log the lines.
- `_close_candidates`: after each successful `bd_close` of `c`, `drop_pins(s, [(c, "closed")])`, log the lines. The step saves the state as today.

### `src/beads_orch/cli.py` (Decision 3, point 4)

- `_candidates_show`: for each id of `candidates.missing_pinned(entry(s))`, call `issue(db, id)` for every repo; if any call raises, keep the pin; else `pin_spent` with the issues found. `drop_pins` with the used-up ones, log the lines, recompute the entry, then show and save as today (also save when only pins changed and no ranking is stored).

### Tests (offline; `tests/fakes/` unchanged; no new e2e test)

- REQ-293, unit, `tests/unit/test_candidates_state.py`: `test_req293_pin_spent` (parametrized over the table of Decision 2, a held candidate, an epic, and the same id in two repos), `test_req293_drop_pins`.
- REQ-293, unit, `tests/unit/test_candidates_input.py`: `test_req293_ranking_input_leaves_out_spent_pins` (same number of `bd` calls as the existing input test).
- REQ-293, unit: `test_req293_proposed_pin_dropped` (`tests/unit/test_pipeline_proposal.py`), `test_req293_closed_candidate_pin_dropped` (`tests/unit/test_pipeline_candidates.py`), `test_req293_ranking_run_drops_spent_pins` (new `tests/unit/test_candidates_rank_kind.py`).
- REQ-293, integration, `tests/integration/test_candidates_cli.py`: `test_req293_view_drops_spent_pin`, `test_req293_view_keeps_unranked_open_pin`, `test_req293_view_keeps_pin_when_bd_fails`, and no `bd show` for a pin inside a stored batch.
- No existing test changes its expectations.

### Docs

`docs/extending.md` (candidates section, `orch candidates pin`), the `candidates` row of the state table in `docs/architecture.md`, `changelog.d/+pin-lifetime.fixed.md`. No new module, so the architecture module table is unchanged.

## Migration

None. Existing `candidates.pins` lists are read as today; used-up ids leave them at the next check, each with its log line. Workspaces have nothing to do. Rollback: an older orch reads the shortened list unchanged.
