# Design

## Context

ADR-0118 (0.53.0, 2026-11-05) gave two configurations one release of grace:

- `config._check_pipeline_table` keeps `propose_early` in its `known` tuple, ignores its value, pops it from the merged table, and warns once per process (`_PROPOSE_EARLY_WARNED`, `removed_propose_early_text`).
- The same function warns once per process when `config.release_after_propose(steps)` is true (`_RELEASE_AFTER_PROPOSE_WARNED`, `release_after_propose_text`).
- `pipeline._pipeline_check` repeats both warnings in `orch doctor`, reading `cfg.raw` for `propose_early`.
- `confkeys` keeps `Key("repos.*.pipeline.propose_early", "policy", help="Removed; ignored with a warning (ADR-0118).")`.
- `pipeline._release` skips `release` when the run is a change run without `change` and `propose` comes before the current step (REQ-580). A run keeps the steps it started with (`steps = list(kind.tables()[db]["steps"])` at run start), so stored runs carry their step list across a restart.

For the gate hang keys, `confkeys` declares `general.gate_hang_idle_s` and `general.gate_hang_factor` with `since=""`. The field comment says "Empty until the key is part of a released configuration reader". Both keys have been read since 0.51.0. The `acceptance-gate` feature in `gitops.py` lists both in `tunes` (commit `f401da20`), and `docs/guide/how/gate.md` names both. So `test_req495_real_tree` passes.

## Goals / Non-Goals

Goals:
- refuse `propose_early` and a `release` after `propose` at load, with messages that name the key and the fix;
- keep stored runs from before the upgrade safe;
- give the two gate hang keys their release in the catalog.

Non-Goals:
- removing REQ-580's skip;
- refusing `release` in the change pipeline in general (REQ-519);
- a general check of `since` values;
- rewriting old `orch.toml` files.

## Decisions

### Decision 1: A refusal with its own message, not the generic unknown-key error

`propose_early` leaves `known`. Before the unknown-key loop, `_check_pipeline_table` checks for it and raises `ConfigError("orch.toml: [repos.<db>.pipeline] propose_early was removed in 0.53.0; delete it (ADR-0118)")`. The generic error would also refuse it, but it lists the known keys and does not say that the key was removed or what to do.

Rejected: dropping the key from `known` and relying on `unknown key 'propose_early'; known: ...`. The candidate asks for a message that names the fix.

### Decision 2: `release` after `propose` is a load error

`_check_pipeline_table` raises `ConfigError("orch.toml: [repos.<db>.pipeline] steps: release after propose is not allowed; move it before propose or to [repos.<db>.release] (ADR-0118)")` when `release_after_propose(steps)` is true. It checks this right after `_check_step_order`. `release_after_propose` stays as the predicate. `release_after_propose_text`, `_RELEASE_AFTER_PROPOSE_WARNED`, `removed_propose_early_text` and `_PROPOSE_EARLY_WARNED` go away, and so do their two warnings in `pipeline._pipeline_check`. A configuration that does not load never reaches `orch doctor`'s feature checks; doctor reports the load error as it reports any other.

Rejected: keeping the doctor warnings as dead code "just in case". The load error is the only path, and dead warnings would need tests that cannot fail.

Rejected: adding the order to `_check_step_order`. That function is shared with the release pipeline, which has no `propose` step.

### Decision 3: REQ-580 stays and applies to stored runs

A run started before the upgrade keeps its stored steps. So after the user fixes `orch.toml`, a run for a free slot or a run of `orch pipeline start` may still reach a `release` after `propose`. `_release` keeps its skip unchanged. The requirement is reworded so it describes that case. Its scenarios keep their names.

Rejected: removing the skip with this change. A stored run would then release without a change merge, which is what ADR-0118 Decision 6 prevents.

### Decision 4: The e2e test of REQ-580 becomes a unit test

`tests/e2e/test_pipeline_parallel.py::test_req580_free_slot_run_does_not_release` configures `steps = ["close-candidates", "propose", "plan", "release"]`, which no longer loads. The behaviour it shows, that a run without a change merge reaches `release` and skips it, is now reachable only through a stored run record. The unit tier can show that by building the record directly. `tests/unit/test_pipeline_parallel.py::test_req580_*` already does this for `_release`. The e2e test is replaced by one unit test. That test stores a run entry with the old steps while the loaded configuration has a valid order. It advances the run to `release` with git stubbed, as the existing `test_req580_*` tests stub it, and shows three things: the skip line, no release call, and that the run uses its stored steps rather than the configured ones. Nothing is weakened: the e2e setup can no longer happen, and the same observable outcome is asserted one tier lower (ADR-0020: e2e only for what no lower tier can show).

Rejected: keeping the e2e test by monkeypatching the config check in the started process. That would test a configuration orch refuses.

### Decision 5: REQ-578 and REQ-579 keep their ids and are renamed

The requirements change their subject from "warns" to "refused", so they are RENAMED and MODIFIED and keep their ids, as REQ-368 did in propose-free-slot. Their tests keep the `test_req578_…` and `test_req579_…` names. The REQ index rows take the new names. Two new ids would leave two dead REQs in the index for no gain.

### Decision 6: The gate hang keys get `since="0.51.0"`, nothing else

That is the release whose changelog first names both keys. Their feature and guide page are already right. No EXEMPT entry is needed or added.

Rejected: an EXEMPT entry for the two keys (the candidate's alternative). They belong to `acceptance-gate`.

### Decision 7: A new ADR records the breaking step

The change breaks `orch.toml` compatibility (AGENTS.md), so it needs an ADR: ADR-0151, which amends ADR-0118 Decisions 5 and 6. It also needs a `removed` and a `changed` fragment.

Rejected: only amending ADR-0118 in place. Its Decisions 5 and 6 recorded a transition. The refusal is a decision with its own date, and the trail stays readable as two records.

## Invariants

- **No push, branch moves only through `merge_into`, hooks never stop the loop:** none is touched. The change only narrows which configurations load. The `release` skip of stored runs stays, so no run without a change merge can move a release branch or create a tag.
- **Reload:** a reload that meets a refused configuration keeps the previous configuration, as for any `ConfigError`. A running orch whose file gains `propose_early` keeps running with its old configuration and logs the error.
- **No new trust-boundary crossing**, no new class of untrusted input, no new `R-` id, no new `security` REQ.

## Risks / Trade-offs

- **An old `orch.toml` stops loading after the upgrade.** Mitigation: since 0.53.0 every load has warned and named the fix, the error message names the key and the fix, and the `removed` fragment and `docs/extending.md` say what to delete. This workspace sets neither (checked 2026-11-06).
- **A stored run from before the upgrade with `release` after `propose`.** Mitigation: Decision 3 keeps the skip.
- **A downgrade.** An older orch (0.53.0 to 0.59.0) loads the fixed `orch.toml` as before, because removing a key or moving a step is valid there too.
