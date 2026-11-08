# ADR-0151: `propose_early` and `release` after `propose` are refused at load

Status: Accepted · Date: 2026-11-08 · Candidates `beads-orch-m7tsi` (coverage: full), `beads-orch-4c8p` (coverage: full) · Ticket `beads-orch-lcr6i.4` · Spec `openspec/changes/config-keys` · Capability `change-pipeline` (RENAMED and MODIFIED REQ-578 and REQ-579, MODIFIED REQ-580) · Amends [ADR-0118](0118-propose-free-slot.md) Decisions 5 and 6 · Builds on [ADR-0103](0103-release-pipeline.md) (the release pipeline) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

**ADR-0118 gave two configurations one release of grace.** It shipped in 0.53.0 (2026-11-05). Its Decision 5 accepts and ignores `[repos.<db>.pipeline] propose_early` with a warning. Its Decision 6 lets a change pipeline whose `steps` list `release` after `propose` load with a warning, and skips `release` in runs without a change merge. Both say that a later release refuses them. Candidate `beads-orch-m7tsi` (Workflow follow-up item 3 of `beads-orch-e74bq`) is that later step. 0.54.0 to 0.59.0 have shipped with the warnings (`CHANGELOG.md`, checked 2026-11-08). This workspace sets neither (checked 2026-11-06).

Code facts this decision fits (design "Context" of `openspec/changes/config-keys`):

- `config._check_pipeline_table` keeps `propose_early` in its `known` tuple, ignores its value, pops it from the merged table, and warns once per process (`_PROPOSE_EARLY_WARNED`, `removed_propose_early_text`).
- The same function warns once per process when `config.release_after_propose(steps)` is true (`_RELEASE_AFTER_PROPOSE_WARNED`, `release_after_propose_text`).
- `pipeline._pipeline_check` repeats both warnings in `orch doctor`, reading `cfg.raw` for `propose_early`.
- `confkeys` keeps `Key("repos.*.pipeline.propose_early", "policy", help="Removed; ignored with a warning (ADR-0118).")`.
- `pipeline._release` skips `release` when the run is a change run without `change` and `propose` comes before the current step (REQ-580). A run keeps the steps it started with (`steps = list(kind.tables()[db]["steps"])` at run start), so stored runs carry their step list across a restart.

**The gate hang keys have no release in the catalog** (candidate `beads-orch-4c8p`). `confkeys` declares `general.gate_hang_idle_s` and `general.gate_hang_factor` with `since=""`, which the catalog reserves for keys that no released reader knows. Both keys have been read since 0.51.0. The built-in feature `acceptance-gate` in `gitops.py` lists both in `tunes` (commit `f401da20`), and `docs/guide/how/gate.md` names both, so `tests/unit/test_mechanism_guide.py::test_req495_real_tree` passes.

**No saving is claimed.** This ADR turns two warnings into load errors and corrects two catalog entries.

Goals: refuse `propose_early` and a `release` after `propose` at load, with messages that name the key and the fix; keep stored runs from before the upgrade safe; give the two gate hang keys their release in the catalog.

Non-goals: removing REQ-580's skip; refusing `release` in the change pipeline in general (REQ-519); a general check of `since` values; rewriting old `orch.toml` files.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): `openspec/changes/config-keys`. No new id; the existing ids are kept.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-578 | propose_early is refused (was "propose_early is removed and ignored") | change-pipeline | RENAMED, MODIFIED |
| REQ-579 | release after propose in the change pipeline is refused (was "release after propose in the change pipeline warns") | change-pipeline | RENAMED, MODIFIED |
| REQ-580 | A run without a change merge skips release | change-pipeline | MODIFIED |

No new risk id and no new `security` REQ.

## Decision

### Decision 1: `propose_early` gets a refusal with its own message, not the generic unknown-key error

`propose_early` leaves `known`. Before the unknown-key loop, `_check_pipeline_table` checks for the key and raises:

```text
orch.toml: [repos.<db>.pipeline] propose_early was removed in 0.53.0; delete it (ADR-0118)
```

It does so for any value (boolean, string or anything else). The key also leaves the configuration catalog (`confkeys`), so `orch config show` and the reference page no longer list it.

Rejected: **drop the key from `known` and rely on the generic error** (`unknown key 'propose_early'; known: ...`). It would refuse the key too, but it lists the known keys and says neither that the key was removed nor what to do. The candidate asks for a message that names the fix.

### Decision 2: `release` after `propose` is a load error

`_check_pipeline_table` raises, right after `_check_step_order`, when `release_after_propose(steps)` is true:

```text
orch.toml: [repos.<db>.pipeline] steps: release after propose is not allowed; move it before propose or to [repos.<db>.release] (ADR-0118)
```

`release_after_propose` stays as the predicate. `release_after_propose_text`, `_RELEASE_AFTER_PROPOSE_WARNED`, `removed_propose_early_text` and `_PROPOSE_EARLY_WARNED` go away, and so do both warnings in `pipeline._pipeline_check`. A configuration that does not load never reaches the feature checks of `orch doctor`; doctor reports the load error as it reports any other. A `release` before `propose` still loads with only the deprecation warning of REQ-519.

Rejected:

- **Keep the doctor warnings as dead code "just in case".** The load error is the only path, and dead warnings would need tests that cannot fail.
- **Add the order to `_check_step_order`.** That function is shared with the release pipeline ([ADR-0103](0103-release-pipeline.md)), which has no `propose` step.

### Decision 3: REQ-580 stays and applies to stored runs

A run started before the upgrade keeps its stored steps. So after the user fixes `orch.toml`, a run for a free slot or a run of `orch pipeline start` may still reach a `release` after `propose`. `_release` keeps its skip unchanged (`run <run> skips release: no change merge in this run`). The requirement is reworded so it describes that case; its scenarios keep their names.

Rejected: **remove the skip with this change.** A stored run would then release without a change merge, which is what ADR-0118 Decision 6 prevents. Removing it needs its own candidate once no such run can exist.

### Decision 4: The e2e test of REQ-580 becomes a unit test

`tests/e2e/test_pipeline_parallel.py::test_req580_free_slot_run_does_not_release` configures `steps = ["close-candidates", "propose", "plan", "release"]`, which no longer loads. The behaviour it shows (a run without a change merge reaches `release` and skips it) is now reachable only through a stored run record, and the unit tier can show that by building the record directly. `tests/unit/test_pipeline_parallel.py::test_req580_*` already does this for `_release`.

The e2e test is replaced by one unit test in `tests/unit/test_pipeline_parallel.py`. It stores a run entry with the old steps while the loaded configuration has a valid order, advances the run to `release` with git stubbed (as the existing `test_req580_*` tests stub it), and asserts three things: the skip line, no release call, and that the run uses its stored steps rather than the configured ones.

Nothing is weakened: the e2e setup can no longer happen, and the same observable outcome is asserted one tier lower. [ADR-0020](0020-test-tiers-and-a-parallel-suite.md) keeps the e2e tier for what no lower tier can show.

Rejected: **keep the e2e test by monkeypatching the config check in the started process.** That would test a configuration orch refuses.

### Decision 5: REQ-578 and REQ-579 keep their ids and are renamed

The requirements change their subject from "warns" to "refused", so they are RENAMED and MODIFIED and keep their ids, as REQ-368 did in ADR-0118. Their tests keep the `test_req578_…` and `test_req579_…` names. The REQ index rows in `docs/security/security-requirements.md` take the new names.

Rejected: **two new ids.** They would leave two dead REQs in the index for no gain.

### Decision 6: The gate hang keys get `since="0.51.0"`, nothing else

`general.gate_hang_idle_s` and `general.gate_hang_factor` get `since="0.51.0"` in `confkeys`, the release whose changelog first names both keys. Their feature (`acceptance-gate`) and guide page are already right. No EXEMPT entry in `tests/unit/test_mechanism_guide.py` is needed or added.

Rejected: **an EXEMPT entry for the two keys** (the candidate's alternative). They belong to `acceptance-gate`.

### Decision 7: A new ADR records the breaking step

The change breaks `orch.toml` compatibility (AGENTS.md), so it needs an ADR, this one, which amends ADR-0118 Decisions 5 and 6, and a `removed` and a `changed` changelog fragment (with the implementation ticket).

Rejected: **only amend ADR-0118 in place.** Its Decisions 5 and 6 recorded a transition. The refusal is a decision with its own date, and the trail stays readable as two records. ADR-0118 carries one amendment line under each of the two decisions.

### Invariants

- **No push, branch moves only through `merge_into`, hooks never stop the loop:** none is touched. The change only narrows which configurations load. The `release` skip of stored runs stays, so no run without a change merge can move a release branch or create a tag.
- **Reload:** a reload that meets a refused configuration keeps the previous configuration, as for any `ConfigError`. A running orch whose file gains `propose_early` keeps running with its old configuration and logs the error.
- **No new trust-boundary crossing**, no new class of untrusted input, no new `R-` id, no new `security` REQ.
- **Layers ([ADR-0119](0119-target-architecture.md)) and dependencies ([ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md)):** no new module, import or dependency.

## Consequences and risks

### Breaking

Two configurations that loaded with a warning since 0.53.0 stop loading. `orch run` exits 2 at start with the error; a reload keeps the previous configuration and logs it; `orch doctor` reports it as a load error.

- `propose_early` set to any value in `[repos.<db>.pipeline]`:

  ```text
  orch.toml: [repos.<db>.pipeline] propose_early was removed in 0.53.0; delete it (ADR-0118)
  ```

- `release` after `propose` in `[repos.<db>.pipeline] steps`:

  ```text
  orch.toml: [repos.<db>.pipeline] steps: release after propose is not allowed; move it before propose or to [repos.<db>.release] (ADR-0118)
  ```

`repos.*.pipeline.propose_early` leaves the configuration catalog. The load warnings and the `orch doctor` warnings for both cases go away.

### Workspace migration

- **`propose_early`:** delete the line from `[repos.<db>.pipeline]`. It has had no effect since 0.53.0.
- **`release` after `propose`:** move `release` before `propose` in `[repos.<db>.pipeline] steps` (it then loads with the REQ-519 deprecation warning), or better, remove it there and configure `[repos.<db>.release]` with `trigger-release` ([ADR-0103](0103-release-pipeline.md)).
- **Stored runs** need nothing: a run that started before the upgrade with the old steps still skips `release` without a change merge (Decision 3).
- **Downgrade:** an older orch (0.53.0 to 0.59.0) loads the fixed `orch.toml` as before, because removing a key or moving a step is valid there too.

### Risks

- **An old `orch.toml` stops loading after the upgrade.** Mitigation: every load since 0.53.0 has warned and named the fix, the error names the key and the fix, and the `removed` fragment and `docs/extending.md` say what to delete. This workspace sets neither (checked 2026-11-06).
- **A stored run from before the upgrade with `release` after `propose`.** Mitigation: Decision 3 keeps the skip.
- **Security:** none. No new surface; the change only narrows which configurations load.

## Implementation guidance

Order (from `openspec/changes/config-keys/tasks.md`):

1. **Refusals** — `src/beads_orch/config.py`:
   - In `_check_pipeline_table`, remove `"propose_early"` from `known`. Before the unknown-key loop: `if "propose_early" in table: raise ConfigError(f"orch.toml: [repos.{db}.pipeline] propose_early was removed in 0.53.0; delete it (ADR-0118)")` (any value).
   - Right after `_check_step_order(...)` for the change pipeline: `if release_after_propose(steps): raise ConfigError(f"orch.toml: [repos.{db}.pipeline] steps: release after propose is not allowed; move it before propose or to [repos.{db}.release] (ADR-0118)")`.
   - Delete `removed_propose_early_text`, `_PROPOSE_EARLY_WARNED`, `release_after_propose_text` and `_RELEASE_AFTER_PROPOSE_WARNED` and the code that pops `propose_early`. Keep `release_after_propose(steps: Sequence[str]) -> bool`.
   - `src/beads_orch/pipeline.py`: remove both warnings from `_pipeline_check`. `_release` is unchanged.
   - `src/beads_orch/confkeys.py`: remove the `Key` for `repos.*.pipeline.propose_early`.
   - Tests: `tests/unit/` config tests named `test_req578_…` (scenarios "Old configuration", "Any value", "Without the key": no warning on load or in doctor, key not in the catalog) and `test_req579_…` ("Release after plan" refused, "Release before propose" loads with only the REQ-519 warning). Remove tests of the deleted warnings.
2. **REQ-580 test tier** — delete `tests/e2e/test_pipeline_parallel.py::test_req580_free_slot_run_does_not_release`; add one unit test in `tests/unit/test_pipeline_parallel.py` as in Decision 4 (scenarios "Run for a free slot" and, unchanged, "Change merge run").
3. **Catalog** — `src/beads_orch/confkeys.py`: `since="0.51.0"` for `general.gate_hang_idle_s` and `general.gate_hang_factor`; `tests/unit/test_mechanism_guide.py` stays as is.
4. **Docs and changelog** — `docs/extending.md` (migration, keys table, errors table), `docs/guide/how/change-pipeline.md` (wording only), the template `orch.toml` if it names either case, a `removed` fragment for `propose_early` and a `changed` fragment for the step order, and the renamed REQ-578/REQ-579 rows in `docs/security/security-requirements.md` (security architect).

Error paths:

- `propose_early` present with any value → `ConfigError` (Decision 1); at start `orch run` exits 2, at reload the previous configuration stays.
- `release` after `propose` in the change pipeline → `ConfigError` (Decision 2), same handling.
- A stored run with `release` after `propose` and no `change` → skip as today (REQ-580); with `change` set → releases as before.
- No new exception type; both errors are `ConfigError`.

Tickets of step 1 change configuration loading only and are not `security-sensitive`; step 2 touches no git operation (git is stubbed).
