# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The change adds no requirement: it modifies REQ-288 and REQ-289 of `id-allocation`, so no `REQ-` id is reserved. The ADR number ADR-0055 is reserved; keep it.

There is no new e2e test: every behaviour is arithmetic over number sets and the state file (unit) or one command over temporary git repos (integration). `tests/fakes/` does not change. Existing tests change only where the behaviour changes on purpose or a call shape changes; each case is named in task 2.1, keeps its expected ids unless named otherwise, and no test is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0055-id-scan-examples.md`.
  - Content: design Decisions 1–5, their rejected alternatives, the invariants, the risks, and the measurement of the proposal's Why (largest gap per prefix on 68 branches on 2026-10-28; `REQ-999` and `REQ-999999` on `main`, `develop` and the 0.35.x release branches). It amends ADR-0051 Decision 2 (what counts) and Decision 3 (pruning against the base) and names the modified requirements REQ-288 and REQ-289.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and mark ADR-0051 as amended by ADR-0055 in its status line. Leave the example ids in ADR-0051 and the threat model as written.
  - In `docs/security/threat-model.md`: in the Id-allocation assessment (b) and the R-176 row (treatment and mitigation columns), say that only ids counted upwards from 0 until the first gap of more than 100 raise the next number, over branch ids and live reservations together, so one written example no longer blocks or raises it; raising it needs a written chain, at most 100 per id. Rating unchanged (L2 × I1, Accepted (band)). Add ADR-0055 to the R-176 references. No new `R-` or `REQ-` id.
  - Files: `docs/adr/0055-id-scan-examples.md`, `docs/decisions.md`, `docs/adr/0051-id-allocation.md` (status line), `docs/security/threat-model.md`.
  - Verify: the ADR names the candidate `beads-orch-ql92`, the constant `ID_GAP = 100`, and says the change is not BREAKING for `orch.toml`, `state.json`, result files or the journal and adds no `orch.toml` key, state field or CLI command. The doc checks and the requirement-index guard (unit, `tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Counted ids

- [ ] 2.1 In `state.py`, `gitops.py` and `cli.py` (design Decisions 1–4):
  - `state.ID_GAP = 100` and the pure `state.counted_top(numbers)`: sort the distinct values, walk upwards from 0, stop before the first value more than `ID_GAP` above the previous counted one (or above 0); return the last counted `IdNumber` (width of the first kept for equal values) or `None`;
  - `gitops.parse_id_lines` returns every distinct bounded number per ref (`dict[str, set[IdNumber]]`); `gitops.id_scan` returns that dict, with the `ADR-` file numbers added per ref; its errors are unchanged;
  - `state.reserve_ids(db, prefix, count, owner, found, base_found, now)` takes `found` and `base_found` as iterables of `IdNumber`; inside the one lock hold it prunes reservations `<= counted_top(base_found)`, computes `counted_top` of `found` plus the remaining reservations of the repo and prefix, and keeps the overflow check, padding and recording as today;
  - `cli.cmd_ids` passes the union of all refs' numbers and the base ref's numbers; messages and exit codes unchanged.
  - Files: `src/beads_orch/state.py`, `src/beads_orch/gitops.py`, `src/beads_orch/cli.py`, `tests/unit/test_ids.py`, `tests/integration/test_ids.py`.
  - Verify (unit, `tests/unit/test_ids.py`):
    - `test_req288_counted_top`, parametrized: empty → `None`; `{12, 40, 42, 50, 52}` → 52; `1..292` with 999 and 999999 → 292; `{40, 140}` → 140; `{40, 141}` → 40; `{150}` → `None`; `{100, 200}` → 200; `{50 (width 4)}` → width 4.
    - `test_req288_reservations_join_the_count`, parametrized over the spec scenarios "Reservations close a gap" (found `{40, 141}`, reservations `REQ-41..REQ-60` → `REQ-142`) and "Far reservation ignored" (found `1..40`, reservation `REQ-500` → `REQ-41`, the entry kept).
    - `test_req289_example_id_on_the_base_keeps_reservations`: found and base `1..292` plus 999999, reservation `REQ-293` → prints `REQ-294`, `REQ-293` still in `state.json`.
    - Call-shape changes, same expected ids: `test_parse_id_lines_per_ref_maximum` asserts the per-ref sets (rename to `…_per_ref_numbers`); `test_req290_inflated_number_on_a_branch` and `test_parse_id_lines_control_bytes_yield_only_number` assert sets; `reserve_ids` callers pass `[IdNumber(…)]` or `()` for `None`.
    - Inputs changed on purpose, because a lone number above 100 is no longer counted: in `test_req288_padding`, the case `IdNumber(287, 3)` passes `1..287` (still `REQ-288`); in `test_req290_overflow_leaves_state_identical`, `found` is every hundredth number up to the case's value plus that value (still refused, `state.json` byte-identical); in `test_req289_pruning_only_matching_repo_and_prefix` and `test_req289_malformed_keys_ignored_and_kept` the base sets stay below 100 and the results are unchanged.
  - Verify (integration, `tests/integration/test_ids.py`, temporary repos):
    - `test_req288_example_ids_beyond_the_sequence`: `develop` and `main` name `REQ-1..REQ-292` in `docs/decisions.md` and `REQ-999` and `REQ-999999` in an ADR; `orch ids REQ-` prints `REQ-293`.
    - `test_req288_gap_bounds`, parametrized over "Gap within the bound" (`REQ-40`, `REQ-140` → `REQ-141`) and "Gap above the bound" (`REQ-40`, `REQ-141` → `REQ-41`) on two branches, through `orch ids`.
    - `test_req288_id_on_another_branch`, `test_req288_adr_file_name_without_id_text`, `test_req288_ids_outside_configured_paths_are_ignored` and `test_scan_no_match_anywhere` assert the new return shape of `id_scan` with the same numbers.
    - `test_req290_command_number_at_the_bound_is_refused_every_time` changes on purpose: a lone `REQ-999999` is now ignored (the "Gap above the bound" case covers that), so the branch file names every hundredth number from `REQ-100` to `REQ-999900` and `REQ-999999`; then both calls exit 1 with the same message and `state.json` is not created, as today.
    - All other tests in both files pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_ids.py tests/integration/test_ids.py`

## 3. Docs

- [ ] 3.1 Update the user docs and write the fragment:
  - `docs/extending.md`, "Allocating sequential ids (ADR-0051)": ids found and live reservations count upwards from 0 until the first number more than 100 above the previous one, so example ids far beyond the sequence (`REQ-999999` in a doc) are ignored; padding follows the highest counted id; pruning compares with the counted ids of the base branch; a workspace whose ids start above 100 gets low ids first.
  - `changelog.d/+id-scan-examples.fixed.md`: `orch ids` and `orch-agent ids` no longer fail with `no REQ- ids of 6 digits left` or jump because of example ids such as `REQ-999999` in the docs; ids more than 100 above the rest are ignored.
  - Files: `docs/extending.md`, `changelog.d/+id-scan-examples.fixed.md`.
  - Verify (unit): the doc and extending tests pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_extending.py && towncrier build --draft --version 0.0.0`

## 4. Integration

- [ ] 4.1 Run the merge gate command and `openspec validate id-scan-examples --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-ql92` if `close-candidates` does not close it through the `Candidates:` line, with a reason naming the change.
- No `orch.toml` change for this repo: the behaviour needs no key.
- After the release and restart:
  - the next agent run that reserves `REQ-` ids gets the id after the highest real one (REQ-293 or later, depending on the merges in between) instead of exit 1; until then, `REQ-` questions are still answered by hand;
  - drop the hand-answering rule for `REQ-` reservations from the supervisor handover;
  - after two weeks, check that the printed `REQ-`, `R-` and `ADR-` ids in merged changes have no gap above 20; if one appears, file a candidate.
