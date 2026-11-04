# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-563 to REQ-570;
- ADR number ADR-0115;
- risk R-211.

Where the tests go:
- **Unit:**
  - the key and its errors;
  - the due rule, with a stubbed clock and stubbed jobs;
  - the argv, the state update and the failure paths, with a stubbed `sh`;
  - the store-size rule on a temporary tree;
  - both journal lines;
  - the pass cache and the fresh reads, with a stubbed `sh` that counts calls;
  - the counters;
  - the doctor check on a temporary tree;
  - the feature registration.

  All of these run in-process.
- **Integration:** one loop pass through the fake `bd` with `FAKE_BD_LOG`. It shows that no read repeats without a write in between, and that a due collection calls `bd gc --skip-decay --force` once. No lower tier shows the real argv through the real wrapper and the real pass.
- **e2e:** none. The integration pass already shows the loop behaviour.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0115-bd-maintenance.md` and the security docs.
  - The ADR records:
    - design Decisions 1–9 with their rejected alternatives, the invariants, R-211 and the migration;
    - the observations of the proposal's Why: the 2026-11-04 report, about 2 s per `bd` call, 1.35 GB journal and 32 058 commits, the measured `bd gc --skip-decay` on a copy (12× faster reads), and 71 485 calls in 40.4 h;
    - that the pass cache claims no saving until the `bd-calls` lines measure it;
    - the candidate `beads-orch-xt11`, REQ-563 to REQ-570 and the modified `workspace-doctor` requirement.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0115` and the areas `beads` and `loop`.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## bd maintenance (ADR-0115)`. It covers the fixed `bd gc` argv without ticket text, the rewrite of the store's old history, the timeout, and a pass cache that never serves a check of a write.
    - `docs/security/security-requirements.md`: index lines for REQ-563 to REQ-570, as `<capability>: <requirement name>`.
    - `docs/security/risk-register.md`: R-211, "a store collection rewrites old history and holds the store; a failed or interrupted one leaves it slower or unusable, and a Dolt remote sees rewritten history", with the mitigations of design "Risks".
  - Files: `docs/adr/0115-bd-maintenance.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Store collection

- [ ] 2.1 Add the key `[repos.<db>.bd_gc] every_h` (REQ-563, design Decision 1).
  - `confkeys.py`: `repos.*.bd_gc.every_h`, class `policy`, no default.
  - `config.py`: the range 1 to 720, an unknown key of the table as an error, errors naming the repo and the key, and the reload keeping the previous configuration.
  - Files: `src/beads_orch/confkeys.py`, `src/beads_orch/config.py`, `tests/unit/test_bd_gc_config.py` (new).
  - Verify (unit): "Interval out of range" and "Unknown key on reload" as `test_req563_…`. The layered-config catalog tests still pass with the new key.
  - Gate: `python -m pytest -q tests/unit/test_bd_gc_config.py tests/unit/test_req_layered_catalog.py`

- [ ] 2.2 Run a collection and record it (REQ-565, REQ-566, design Decisions 2, 4 and 5).
  - `beads.py`:
    - `store_bytes(db)` and `backup_bytes(db)`, with the size rule of Decision 5;
    - `gc(db)`: under `_db_lock(db)`, `sh(["bd", "gc", "--skip-decay", "--force"], cwd=repo_path(db), extra_env=bd_env(db), timeout=3600, check=False)`. It returns `ok`, the duration, both sizes and a one-line reason, and catches a timeout as a failure.
  - `journal.py`: `append_bd_gc`.
  - `state.py`: the default `bd_gc` `{}` in `load_state`.
  - Files: `src/beads_orch/beads.py`, `src/beads_orch/journal.py`, `src/beads_orch/state.py`, `tests/unit/test_bd_gc.py` (new), `tests/unit/test_state.py`.
  - Verify (unit, `sh` stubbed): "Argv", "Failure" (the result and the log line), "No overlap with orch's own calls" (a second thread's `bd` call waits for the lock) as `test_req565_…`; "Successful collection" and "Backup not counted" as `test_req566_…`; a `state.json` without `bd_gc` loads with `{}`.
  - Gate: `python -m pytest -q tests/unit/test_bd_gc.py tests/unit/test_state.py tests/unit/test_journal.py`

- [ ] 2.3 Schedule the collection in the loop (REQ-564, REQ-565 state and retry, design Decision 3).
  - `loop.py`: a helper `_bd_gc_due(s, db, now, busy)` and a call at the start of each pass, before dispatch, for every repo with `bd_gc`. "Busy" means the pool has a running job with that `db`.
  - The call sets `s["bd_gc"][db] = {"at": <start, Z form>, "ok": <bool>}` after every attempt. It catches every exception, logs it and goes on. It skips once a stop was requested.
  - Files: `src/beads_orch/loop.py`, `tests/unit/test_bd_gc_schedule.py` (new).
  - Verify (unit, clock, pool and `beads.gc` stubbed): every scenario of REQ-564 as `test_req564_…`; "No retry before the interval" and an exception in `gc` that leaves the pass going on, as `test_req565_…`.
  - Gate: `python -m pytest -q tests/unit/test_bd_gc_schedule.py`

## 3. Fewer `bd` processes

- [ ] 3.1 Add the pass cache and the fresh reads (REQ-567, REQ-568, design Decisions 6 and 7).
  - `beads.py`:
    - `pass_cache()`, a context manager with a thread-local owner;
    - in `bd`, the lookup for the read set (`show`, `list`, `ready`) keyed by `(db, argv)`, storing `stdout` and the return code, with a fresh parse per hit;
    - the clearing of a db's entries before any other subcommand;
    - the parameter `fresh=False`.
  - `claim`, `claimed`, `_holds`, `read_back_metadata` and `find_keyed_row` pass `fresh=True`. They may need `issue(..., fresh=True)` or a direct `bd` call.
  - `loop.py`: `with beads.pass_cache():` around each pass of the main thread, not around job bodies.
  - Files: `src/beads_orch/beads.py`, `src/beads_orch/loop.py`, `tests/unit/test_bd_pass_cache.py` (new), `tests/integration/test_bd_pass_cache.py` (new).
  - Verify (unit, `sh` stubbed and counting): "Repeated show", "Write clears", "No sharing of objects", "Next pass reads again" and "Worker thread" as `test_req567_…`; both scenarios of REQ-568 as `test_req568_…`. (integration): one `orch run --once` pass on a workspace with the fake `bd` and `FAKE_BD_LOG`. In the log, no `show`, `list` or `ready` argv of a db repeats between two writes of that db; the log has no `gc` call ("Not configured" of REQ-563, as `test_req563_…`); with `[repos.app.bd_gc] every_h = 24` and an empty state, exactly one `["gc", "--skip-decay", "--force"]` (`test_req565_…`). The existing claim and beads tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_bd_pass_cache.py tests/integration/test_bd_pass_cache.py tests/integration/test_req_claims.py tests/unit/test_beads.py tests/integration/test_beads.py`

- [ ] 3.2 Count orch's `bd` calls and journal them (REQ-569, design Decision 8).
  - `beads.py`: counters per db (calls per subcommand, cache hits, seconds in `bd`, seconds waiting for `_db_lock`), kept only when `journal.enabled()`, and `take_counts()`, which returns them and resets.
  - `journal.py`: `append_bd_calls(repo, calls, cache_hits, run_s, wait_s)`, kind `bd-calls`.
  - `loop.py`: one line per db with calls, every hour of the loop (monotonic clock) and in the `finally` of `run`.
  - Files: `src/beads_orch/beads.py`, `src/beads_orch/journal.py`, `src/beads_orch/loop.py`, `tests/unit/test_bd_calls.py` (new), `tests/integration/test_req_metrics.py`.
  - Verify (unit): "Hourly line", "Line at stop" (with a stubbed loop end) and "Journal off" as `test_req569_…`. (integration): "Metrics unchanged" of REQ-566 as `test_req566_…` in `test_req_metrics.py`, with the existing metrics tests passing unchanged.
  - Gate: `python -m pytest -q tests/unit/test_bd_calls.py tests/integration/test_req_metrics.py`

## 4. Doctor, feature, docs and changelog

- [ ] 4.1 Add the doctor check `bd-store` and register the feature `bd-maintenance` (REQ-570, the modified `workspace-doctor` requirement, design Decision 9).
  - `doctor.py`: the check `bd-store`, category `repo`, using `beads.store_bytes` and `backup_bytes`, with the 1 GiB threshold as a constant.
  - `beads.py`: `register_feature(Feature("bd-maintenance", since=<release>, keys=("repos.*.bd_gc.every_h",), docs="docs/guide/how/bd-maintenance.md, docs/reference/configuration.md", summary=…, applies=lambda c: False))`.
  - Files: `src/beads_orch/doctor.py`, `src/beads_orch/beads.py`, `tests/unit/test_doctor_bd_store.py` (new), `tests/unit/test_feature_registry.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit, sizes stubbed or on a temporary tree with sparse files): every scenario of REQ-570 as `test_req570_…`; "Store collection not configured" in the coverage and registry tests. The existing scenarios of the modified requirement pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_doctor_bd_store.py tests/unit/test_feature_registry.py tests/unit/test_doctor_config_coverage.py tests/unit/test_mechanism_guide.py`

- [ ] 4.2 Update the docs and the changelog.
  - `docs/guide/how/bd-maintenance.md` (new), in the layout of the other pages (What it does, When it acts, What you see, What you can decide, Details):
    - `Features: bd-maintenance`;
    - the advice to take `bd backup` before the first collection;
    - how to run `bd gc --skip-decay` by hand while orch is stopped;
    - that orch never deletes issues;
    - that Beads' auto-backup is Beads' setting.
  - `docs/architecture.md`, the `bd` wrapper: the lock, the pass cache with its fresh reads, the scheduled collection, and the two journal kinds.
  - `docs/reference/configuration.md`: regenerated for the new key.
  - `src/beads_orch/templates/orch.toml`: a commented `[repos.<db>.bd_gc] every_h = 24` example.
  - Fragments:
    - `changelog.d/+bd-maintenance.added.md`: "`[repos.<db>.bd_gc] every_h` lets orch run `bd gc --skip-decay` on a schedule; `orch doctor` reports the Beads store size (`bd-store`); the journal records each collection (`bd-gc`) and orch's own `bd` calls per hour (`bd-calls`)."
    - `changelog.d/+bd-maintenance.changed.md`: "Within one loop pass, orch reuses the output of a `bd show`, `bd list` or `bd ready` it already ran, until it writes to that database."
  - Files: the docs, the template and the fragments above.
  - Verify (unit/integration): the docs-site, docs-reference, mechanism-guide and workspace-template checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_mechanism_guide.py tests/integration/test_workspace_template.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate bd-maintenance --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–4. Check that no ticket text reaches the `bd gc` argv and that `beads.bd` still holds `_db_lock` around every subprocess.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate bd-maintenance --strict`

## Workflow follow-up

- After the release, take `bd backup` of this repo's store. Then set `[repos.beads-orch.bd_gc] every_h = 24` in `orch.toml`, and check it with `orch config show` and `orch doctor` (`bd-store`).
- After the first collection, read its `bd-gc` line. Report `store_before`, `store_after` and `duration_s`, and time one `bd show`, `bd list` and `bd ready` against the 1.9–2.0 s, 2.0 s and 1.4 s of the proposal's Why.
- After one week of runs, compare the `bd-calls` lines (calls per hour per subcommand, cache hits, `wait_s`) with the baseline of 71 485 calls in 40.4 h, 66 % of them `show`. Report the saving of the pass cache. If `show` still dominates, file a candidate for batch reads or a cache across passes.
- Report the size of `.beads/backup` from `bd-store`. If it still grows, file a candidate about Beads' auto-backup settings for orch workspaces.
