# Proposal

## Why

- **`propose_early` and `release` after `propose` were given one release of grace.** ADR-0118 (propose-free-slot, released in 0.53.0 on 2026-11-05) made `[repos.<db>.pipeline] propose_early` obsolete and a `release` step after `propose` meaningless. Decision 5 accepts and ignores the key with a warning, and Decision 6 lets that step order load with a warning and skips `release` in runs without a change merge. Both say that a later release refuses them. Candidate `beads-orch-m7tsi` (Workflow follow-up item 3 of `beads-orch-e74bq`) is that later step. Since then 0.54.0 to 0.59.0 have shipped with the warnings (`CHANGELOG.md`, checked 2026-11-08).
- **This workspace sets neither.** Its `orch.toml` has no `propose_early` and no `release` after `propose` (checked 2026-11-06 by the candidate). So the refusal breaks no load here.
- **The gate hang keys already belong to a feature, but they have no release.** Candidate `beads-orch-4c8p` (found 2026-11-05 on `beads-orch-o9ic.10`) reported that `tests/unit/test_mechanism_guide.py::test_req495_real_tree` failed with `key general.gate_hang_factor belongs to no feature`, and the same for `gate_hang_idle_s`. Commit `f401da20` then added both keys to the `tunes` of the built-in feature `acceptance-gate` (`src/beads_orch/gitops.py`), and `docs/guide/how/gate.md` names them. On `develop` (checked 2026-11-08) the test passes with 18 tests passed. Still, both `Key` entries in `src/beads_orch/confkeys.py` have `since=""`, which the catalog reserves for keys that no released reader knows. They were released in 0.51.0 (`CHANGELOG.md`, "`[general] gate_hang_idle_s` and `gate_hang_factor` configure the hang check").

**No saving is claimed.** This change turns two warnings into load errors and corrects two catalog entries.

Candidates: beads-orch-4c8p, beads-orch-m7tsi

Coverage: beads-orch-4c8p full
Coverage: beads-orch-m7tsi full

## What Changes

- **`propose_early` is refused (BREAKING).** A `[repos.<db>.pipeline]` table that sets `propose_early`, with any value, does not load. The message is `orch.toml: [repos.<db>.pipeline] propose_early was removed in 0.53.0; delete it (ADR-0118)`. As with every configuration error, `orch run` exits 2 at start, and a reload keeps the previous configuration. The key leaves the known keys of the table and the configuration catalog (`confkeys`). The load warning and the `orch doctor` warning go away.
- **`release` after `propose` is refused (BREAKING).** A change pipeline whose `steps` lists `release` after `propose` does not load. The message is `orch.toml: [repos.<db>.pipeline] steps: release after propose is not allowed; move it before propose or to [repos.<db>.release] (ADR-0118)`. The load warning and the `orch doctor` warning go away. `release` before `propose` keeps loading with the deprecation warning of REQ-519.
- **A stored run keeps skipping `release`.** A run keeps the steps it started with (`pipeline.py`, the run record). So a run that started before the upgrade, with `release` after `propose` and no change merge, still skips `release` (REQ-580, reworded for stored runs).
- **The gate hang keys get their release.** `general.gate_hang_idle_s` and `general.gate_hang_factor` get `since="0.51.0"` in `confkeys`. Their feature (`acceptance-gate`) and guide page (`docs/guide/how/gate.md`) stay.
- **Docs and changelog.** The changes go into `docs/extending.md` (migration, keys table, errors table), `docs/guide/how/change-pipeline.md` and the REQ index in `docs/security/security-requirements.md`. There is a `removed` fragment for `propose_early` and a `changed` fragment for the step order. A new ADR, ADR-0151, records the refusal and amends ADR-0118 Decisions 5 and 6.

New: nothing. No `orch.toml` key, state field, CLI command or option, result-file field, journal field, hook event, Beads label, prompt change or dependency. One `orch.toml` key goes away (`repos.*.pipeline.propose_early`). The REQ ids are kept: REQ-578 and REQ-579 are renamed and modified, and REQ-580 is modified. The feature registrations stay as they are. The page `docs/guide/how/change-pipeline.md` changes its wording only.

Out of scope:
- **Removing the `release` skip of REQ-580.** Stored runs from before the upgrade still need it. Removing it needs its own candidate once no such run can exist.
- **Refusing `release` in the change pipeline in general.** That step is deprecated (REQ-519) but still allowed. Refusing it needs its own decision.
- **A guard that a released catalog key has a non-empty `since`.** No other key has this gap today (`grep 'since=""' src/beads_orch/confkeys.py`, 2 matches on 2026-11-08, both gate hang keys). A general check would be a separate backlog item.
- **Upgrade tooling** that rewrites an old `orch.toml`. The load error names the key and the fix.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `change-pipeline`: REQ-578 is renamed to "propose_early is refused" and the load refuses the key. REQ-579 is renamed to "release after propose in the change pipeline is refused" and the load refuses that order. REQ-580 now applies to runs whose stored steps list `release` after `propose`.

## Impact

- `src/beads_orch/config.py` (`_check_pipeline_table`, the warning helpers), `src/beads_orch/confkeys.py` (one `Key` removed, two `since` values), `src/beads_orch/pipeline.py` (`_pipeline_check` drops two warnings).
- Tests: `tests/unit/test_config_pipeline.py`, `tests/unit/test_pipeline_parallel.py`, `tests/integration/test_pipeline_cli.py`, `tests/e2e/test_pipeline_parallel.py`, `tests/unit/test_confkeys_defaults.py`.
- Docs: `docs/adr/0151-refuse-propose-early.md` (new), `docs/extending.md`, `docs/guide/how/change-pipeline.md`, `docs/security/security-requirements.md`, `changelog.d/`.
- Workspaces: an `orch.toml` with `propose_early` or with `release` after `propose` stops loading after the upgrade. This workspace has neither.
