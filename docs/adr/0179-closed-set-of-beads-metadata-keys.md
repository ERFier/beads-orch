# ADR-0179: The closed set of Beads metadata keys orch writes

Status: Accepted · Date: 2026-11-13
Amends: ADR-0081 D2, ADR-0082 D9
Supersedes: none

## Context

ADR-0081 Decision 2 (shared state in Beads) says orch never writes a Beads issue metadata key other than `orch` and never removes one, except the lifecycle guard's restore of `orch`. Two later decisions broke that sentence without amending it:

- ADR-0082 (gate command field) writes and unsets the key `test`, and its lifecycle guard restores `test` on the run's ticket. ADR-0082 Decision 9 saw the conflict and parked it as a backlog finding that nobody resolved.
- ADR-0103 Decision 6 (release pipeline) and ADR-0145 (flag propagation) write the key `release_after_merge`; `orch release after --off` removes it.

The ADR review of 2026-11-12/13 recorded ADR-0082 as an undeclared amendment of ADR-0081 D2 and found no rule that names the keys orch may touch. Issue metadata is shared with people and other tools: a key orch writes by mistake, or a whole-object write, destroys their data, and every key orch writes is ticket data that agents can also write through their own `bd` access (the R-9 class). The candidate that makes `test` the only gate command source (beads-orch-tis1u) keeps the key `test`, so it does not change the set.

This is a project invariant of the security model (ADR-0174 Decision 1, class 4).

## Decision

1. **Three keys, closed.** orch writes or removes exactly these Beads issue metadata keys, each only through the components named here:

   | Key | Meaning | Writes | Removes |
   |---|---|---|---|
   | `orch` | the shared ticket record (ADR-0081) | the shared-state store after a state save, through the metadata writer the application layer binds; the lifecycle guard, only the value it took before the run | the lifecycle guard, only when the ticket had no `orch` key before the run |
   | `test` | the ticket's gate command (ADR-0082) | the gate-command writer of the Beads adapter, called by the planner kind and the change pipeline's propose step; the lifecycle guard, only the value it took before the run | the gate-command writer, only its own write that did not read back; the lifecycle guard, only when the ticket had no `test` key before the run |
   | `release_after_merge` | the release-after-merge flag (ADR-0103, ADR-0145) | `orch release after` (refused in an agent run); the flag-propagation worker, which only copies the value `true` | `orch release after --off` |

2. **Every other key is never touched.** orch never writes, overwrites or removes any other metadata key, never writes the whole metadata object of an existing issue, and creates an issue with metadata only from keys of the set. Keys that people or other tools set survive every orch operation.
3. **One port, one adapter.** Metadata is written only through the Tracker port's set and unset operations, or the Beads adapter functions behind them; the `bd` metadata flags appear only in the Beads adapter. No other component builds a metadata write.
4. **A test enforces the set.** A unit test scans the runtime package and fails when a metadata write uses a key outside the set, or a key it cannot resolve to the set. Adding, renaming or dropping a key changes the test's list, this ADR's table (by a new ADR that amends this decision) and the architecture document's State table in the same change.
5. **Reads are unchanged.** Which values orch accepts for each key stays as ADR-0081, ADR-0082 and ADR-0103 decide; a value is never a command, argument or path except the gate command of ADR-0082.

## Rejected alternatives

- **Fold `test` and `release_after_merge` into the `orch` record.** ADR-0082 Decision 9 already rejected it for `test`; the release flag is set by a human command, not by a state save, and its format is pinned by ADR-0103.
- **A namespace prefix (`orch.*`) instead of a list.** It would rename two keys that workspaces already store, with a migration for no gain in safety; a closed list is just as checkable.
- **Leave the rule to code review.** The conflict survived three ADRs unnoticed; only a test makes the next key a visible decision.
- **Wait for the ADR of beads-orch-tis1u.** That change is about the gate command source; it does not change the set, and the invariant is independent of it.

## Consequences and risks

- ADR-0081 D2's "never another key" now reads "never a key outside ADR-0179's set"; ADR-0082 Decision 9's parked finding is resolved.
- No behaviour changes, no `orch.toml` key and no result-file field changes; no migration.
- The test can only see literal keys and named constants; a key computed at run time fails the test by design, which keeps writes static.
- Agents can still write any key through their own `bd` access. The lifecycle guard restores `orch` and `test` on the run's ticket, not `release_after_merge` (R-202, unchanged); this ADR does not change the threat model.

## Implementation notes (2026-11-13)

- Keys as constants: `store/shared.py` `METADATA_KEY = "orch"`; `adapters/beads/bd.py` `GATE_KEY = "test"`, `RELEASE_AFTER_KEY = "release_after_merge"`. Call sites today: `store/shared.py` `write`; `app/shared.py` `_set_metadata` (pass-through); `adapters/beads/__init__.py` `BdTracker.set_metadata`/`unset_metadata`/`create` (pass-through); `adapters/beads/bd.py` `write_gate_command`; `app/agents.py` `restore_ticket` (literal `"orch"` and `GATE_KEY`); `app/cli/pipeline.py` `orch release after`; `app/propagation.py` `_carry_release`.
- The test is `tests/unit/test_metadata_keys.py`. It parses every `src/beads_orch/**/*.py` with `ast` and checks:
  - every call whose callee name or attribute is `set_metadata` or `unset_metadata` passes as its key argument (keyword `key`, else the last positional of an unset, the one before the value of a set) a string literal in `KEYS = ("orch", "release_after_merge", "test")` or a name in `{"METADATA_KEY", "GATE_KEY", "RELEASE_AFTER_KEY"}`; a call inside one of the pass-through functions listed in `PASS_THROUGH` (module path, function name) is exempt;
  - every call with a `metadata=` keyword whose value is not `None` is in `PASS_THROUGH`, or its value is a dict literal whose keys are string literals in `KEYS`;
  - a string constant equal to `--set-metadata`, `--unset-metadata` or `--metadata` occurs only in `adapters/beads/bd.py`;
  - the three constants have the values above;
  - `docs/architecture.md` has a State table row naming exactly the three keys.
- `docs/architecture.md`, State table: one row "Beads metadata keys orch writes (ADR-0179)".
