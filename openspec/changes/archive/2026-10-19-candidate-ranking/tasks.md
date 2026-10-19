# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0025-candidate-ranking.md` with design Decisions 1–6 and the rejected alternative (the agent querying `bd` itself). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0024 and lists what orch writes to Beads at each autonomy level.

## 2. Config and state

- [ ] 2.1 Add the optional table `[candidates]` (`role` default `rank`, `autonomy` 0–2 default 0, `on_change_merged` bool default false, `every_h` positive integer or absent) with validation; `autonomy = 3` is rejected with a message naming the change pipeline. Update the `orch init` templates (a `[roles.rank]` with a read-only tool) and `docs/extending.md`.
  - Verify with tests in `tests/unit`: defaults, each invalid value rejected with the key named, level 3 message.
- [ ] 2.2 Add `state["candidates"]` with the previous ranking (Decision 3); older state files load unchanged.
  - Verify: unit tests for load, save and the moved/new/gone diff.

## 3. Ranking run

- [ ] 3.1 Add the `rank` kind and the bundled prompt `ranker.md` (a first line the fake agent recognises), with the context orch builds (Decision 1).
  - Verify: an e2e test with the fake agent: `orch candidates rank` creates one ranking ticket, `orch run --once` runs it in the snapshot, and the stored ranking matches the fake result.
- [ ] 3.2 Validate the result (Decision 2).
  - Verify with tests in `tests/unit`: unknown id dropped and logged, bad name, size or type dropped, long reason cut, no valid batch keeps the previous ranking and fails the run.

## 4. Commands and actions

- [ ] 4.1 Add `orch candidates [--json]`, `rank`, `accept`, `pin` (Decision 5); `rank` does not create a second ticket while one is open.
  - Verify with tests in `tests/integration` on prepared state and the fake `bd`: table and JSON output, "no ranking yet" message, duplicate `rank` names the open ticket, `pin` keeps a batch first.
- [ ] 4.2 Apply actions per autonomy level (Decision 4).
  - Verify with tests on the fake `bd` call log: level 0 makes no write; level 1 writes only after `accept`; level 2 writes `batch:` labels and `link` deps after a ranking and nothing else; `split` creates candidates without a `role:` label; no action ever adds a `role:` label.

## 5. Triggers

- [ ] 5.1 Create ranking tickets on change merge and on `every_h` (Decision 6).
  - Verify: e2e tests with a fixed clock: a change merge with `on_change_merged = true` creates one ticket; an `every_h` window passed creates one; an open ranking ticket prevents a second.

## 6. Docs

- [ ] 6.1 README (`orch candidates`), `docs/architecture.md`, `docs/extending.md`; `changelog.d/+candidate-ranking.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment; the README command list matches `orch --help`.

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate candidate-ranking --strict`.
  - Verify: both pass on the integration branch.

## Workflow follow-up

- After archive, close `beads-orch-jj2c`; note on `beads-orch-m62` that level 3 and acting on the ranking are its part.
- Add `[roles.rank]` and `[candidates]` with `autonomy = 0` to this repo's `orch.toml` and run `orch candidates rank` once to compare with the hand-made ranking of 2026-10-17.
