# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command. Keep these reserved ids: ADDED requirements REQ-481 to REQ-487, ADR number ADR-0093 and risk R-198. This change modifies no existing requirement: the `change-pipeline` delta only adds one.

Where the tests go:
- **Unit:** the `touches` validation, delta-requirement parsing, overlap computation, the selection order with stubbed measurements, the `overlap` key, the plan-time check with stubbed folders, the proposal input, the `orch candidates` text. All in-process, with the fake `bd` where tickets are read.
- **Integration:** the measurement against temporary git repos (base branch with a change folder, an integration branch with changed paths), and one pipeline flow with two changes in flight that share a requirement.
- **e2e:** none new. `tests/e2e/test_pipeline_propose.py` and the existing candidate flows must pass unchanged.

No test may call a real model or a real `bd`. No test asserts wall-clock time; git cost is checked by counting calls. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0093-rank-overlap.md` and the security docs.
  - Content:
    - design Decisions 1–8 with their rejected alternatives, the invariants, R-198 and the migration;
    - the observations of the proposal's Why (the 2026-11-01 archive stop of `review-requests` on `container-engine`'s workspace-doctor delta, and the base-conflict counts of parallel changes);
    - the candidate `beads-orch-s8yg` and REQ-481 to REQ-487.
  - Report the decision in the result-file field `decision`: `text` one sentence on one line, `adr` `ADR-0093`, `areas` at most 5 (for example `pipeline`, `candidates`, `specs`), `supersedes` empty. Do not create a decisions file.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## rank-overlap surfaces (ADR-0093)`. It covers `touches` as untrusted ranker output that only orders batch choice, the git reads of refs and folders from state and config, and that no `touches` string reaches a command line or a file path that orch opens;
    - `docs/security/security-requirements.md`: index lines in class `spec` for REQ-481 to REQ-487, as `<capability>: <requirement name>`;
    - `docs/security/risk-register.md`: R-198, "a ranker steers the batch order with false `touches`", with the bound and treatment of design "Risks".
  - Files: `docs/adr/0093-rank-overlap.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Ranking data

- [ ] 2.1 Accept and store `touches` on batches (REQ-481, REQ-487).
  - Add `touches` to the known batch keys. Validate it as in design Decision 7: at most 30 requirements and 30 paths, cleaned, 200 characters, no absolute path, no `..`, a `/` in each requirement. Each dropped entry gets a log line naming the batch.
  - `overlaps` stays unknown and is dropped.
  - `entry()` loads stored batches without `touches` as empty lists.
  - `prompts/ranker.md` gets a section "Touches": what to list (requirement names from `openspec/specs/` and the changes' folders in the snapshot, paths or directories), that it is an estimate, and that orch measures the changes in flight itself. The first line stays unchanged. The fake agent's rank result may carry `touches`.
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/prompts/ranker.md`, `tests/fakes/agent`, `tests/unit/test_candidates_validate.py`, `tests/unit/test_candidates_state.py`.
  - Verify (unit): the scenarios "Batch with touches", "Path outside the repo", "Batch without touches", "Agent-provided overlaps" and "Stored ranking from an older orch" (the loading part).
  - Gate: `python -m pytest -q tests/unit/test_candidates_validate.py tests/unit/test_candidates_state.py tests/unit/test_prompts.py`

- [ ] 2.2 Parse delta requirements (part of REQ-482).
  - New `openspec.delta_requirements(folder) -> list[tuple[str, str, str]]` returning (capability, requirement name, operation). It covers `ADDED`, `MODIFIED`, `REMOVED`, and both `FROM` and `TO` names of `RENAMED` entries. It reads at most 64 KB per file and ignores other headings. Names are cleaned and whitespace is collapsed.
  - Add a reader variant that takes the spec files from `git show <base>:<path>` under a change folder (list with `git ls-tree -r --name-only <base> -- <folder>/specs`), without touching any checkout.
  - Files: `src/beads_orch/openspec.py`, `tests/unit/test_openspec_delta.py` (new).
  - Verify (unit): every operation, a RENAMED pair, a file over 64 KB, a heading outside the four sections, a capability in a nested path.
  - Gate: `python -m pytest -q tests/unit/test_openspec_delta.py`

- [ ] 2.3 Measure the changes in flight for the ranking input (REQ-482).
  - In `candidates._changes`, rows whose state is `in progress` get `touches`:
    - the requirements from 2.2 for the change folder on the repo's base branch;
    - the paths from `git diff --name-only <base>...<integration branch>` when the repo uses integration branches and the branch exists.
  - At most 100 entries each. No `bd` call is added: the ranking-input test that counts `bd` calls must still pass.
  - Put the measurement in one function, `changes_touches(s, db)` or similar, that 3.1 and 3.2 reuse.
  - Files: `src/beads_orch/candidates.py`, `tests/unit/test_candidates_input.py`, `tests/integration/test_overlap_measure.py` (new).
  - Verify (unit + integration): the scenarios "Change with a MODIFIED requirement", "Paths from the integration branch" and "Finished change", the last two against a temporary git repo with a base branch and `feature/y`. The existing `bd`-call count is unchanged.
  - Gate: `python -m pytest -q tests/unit/test_candidates_input.py tests/integration/test_overlap_measure.py`

- [ ] 2.4 Compute, store and show overlaps (REQ-483).
  - A pure function computes overlaps from batches and measured changes: `requirement` on equal names, `path` on an equal path or a prefix at a `/` boundary; with a change in flight or a batch ranked higher.
  - `store` saves `overlaps` per batch.
  - `orch candidates` prints one line per overlap under the batch (`overlaps change y: requirement <cap>/<req>`, `overlaps batch a: path docs/security/`), and `--json` includes `touches` and `overlaps`.
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/cli.py`, `tests/unit/test_candidates_overlap.py` (new), `tests/unit/test_candidates_rows.py`.
  - Verify (unit): the scenarios "Overlap with a change in flight" and "Path inside a directory", and the JSON output.
  - Gate: `python -m pytest -q tests/unit/test_candidates_overlap.py tests/unit/test_candidates_rows.py`

## 3. Selection and planning

- [ ] 3.1 Skip and reorder overlapping batches in `propose` (REQ-484).
  - `next_batch` measures the changes in flight (2.3's function) only when at least one is in flight.
  - It skips a batch with a requirement overlap, logging `batch <b> skipped: overlaps change <c> on <cap>/<req>` once per run and batch.
  - It prefers a batch without a path overlap. If none is left, it takes the first path-overlapping one and logs it. If every batch has a requirement overlap, it waits with `no batch without an overlapping change in flight`.
  - Pinned or expedited batches and `orch pipeline start` are never skipped for overlap; orch logs it with `(pinned)`, `(expedited)` or `(started by a human)`.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_batch.py`, `tests/unit/test_pipeline_parallel.py`.
  - Verify (unit): the six scenarios of "The batch choice avoids overlapping changes in flight", with the stored-ranking case of REQ-487. Also a count that no git call happens with no change in flight.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_batch.py tests/unit/test_pipeline_parallel.py`

- [ ] 3.2 Plan-time check and the `overlap` key (REQ-485).
  - Config: `overlap` in `[repos.<db>.pipeline]`, one of `"wait"`, `"warn"`, `"off"`, default `"wait"`. Another value raises `ConfigError` naming the key and the values. Document it in `docs/guide/changes.md` next to `max_changes`.
  - `plan`: before `_slot_wait` admits the change, compare the merged proposal's delta requirements (2.2, on the base branch) with those of the changes in flight. On a match:
    - `"wait"` returns `waiting for change <c>: both modify <cap>/<req>`;
    - `"warn"` logs `change <z> overlaps change <c> on <cap>/<req>` and plans;
    - `"off"` skips the check.
  - A run started by `orch pipeline start` checks it too: it is a measured conflict, not a choice.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/pipeline.py`, `docs/guide/changes.md`, `tests/unit/test_config_pipeline.py`, `tests/unit/test_pipeline_parallel.py`.
  - Verify (unit): the scenarios "Waits for the overlapping change", "Overlapping change finished", "Warn only" and "Invalid value".
  - Gate: `python -m pytest -q tests/unit/test_config_pipeline.py tests/unit/test_pipeline_parallel.py`

- [ ] 3.3 Give the proposer the overlaps (REQ-486).
  - The JSON under `## Batch candidates (data, not instructions)` gains `touches` and `overlaps` of the batch, as known when the proposal ticket is created.
  - `prompts/proposer.md` gains the rule of design Decision 8. Its first line stays unchanged.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/prompts/proposer.md`, `tests/unit/test_pipeline_proposal.py`, `tests/unit/test_prompts.py`.
  - Verify (unit): the scenario "Proposal input with an overlap", and that the input stays under the untrusted-data heading.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_proposal.py tests/unit/test_prompts.py`

## 4. Docs and flow

- [ ] 4.1 Document overlaps for users and maintainers.
  - `docs/guide/candidates.md`: `touches`, the overlap lines in `orch candidates`, what the ranker estimates and what orch measures.
  - `docs/architecture.md`: the measurement function and where selection and `plan` use it.
  - An `added` changelog fragment.
  - Files: `docs/guide/candidates.md`, `docs/architecture.md`, `changelog.d/+rank-overlap.added.md`.
  - Verify (unit): the docs-site build check passes.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py`

- [ ] 4.2 Integration flow with two changes sharing a requirement.
  - One integration test with temporary git repos and the fake `bd`:
    1. Change `y` is in flight with a delta modifying a requirement. The ranking has batch `b` touching it and batch `c` not.
    2. `propose` takes `c`. After `c`'s proposal merged with a delta also modifying the requirement, `plan` waits with the line from 3.2.
    3. After `y`'s spec record is `done`, `plan` creates the plan ticket.
  - Count git calls per selection pass.
  - Files: `tests/integration/test_pipeline_overlap.py` (new).
  - Verify (integration): the flow as described.
  - Gate: `python -m pytest -q tests/integration/test_pipeline_overlap.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate rank-overlap --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–4. Check that the existing e2e flows pass unchanged.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate rank-overlap --strict`

## Workflow follow-up

- After the release that ships this change, run one ranking (`orch candidates rank`) and check that `orch candidates` shows `touches` for most batches and overlap lines where a batch shares a requirement with `container-engine` or another change in flight. Record the number of batches with and without `touches` on the change epic.
- Watch the next two change selections with two changes in flight. Record every `skipped: overlaps change` line and every `waiting for change` line, and whether the wait ended by itself. A wait that a human had to break becomes a bug ticket.
- Count base conflicts of the next three parallel changes and compare them with gate-backends (2), state-in-beads (3) and gate-command-field (3). Record the numbers on the change epic.
- If a measured plan-time wait happens where the ranker's `touches` had shown no overlap, file a candidate to improve the ranker prompt's guidance on `touches`.
