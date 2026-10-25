# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0037-metrics-speed.md` with design Decisions 1–6, their rejected alternatives and the risks. Add its line to `docs/decisions.md`. Give the requirement "Change grouping makes at most one bd call per repo" the number REQ-212 and "The ranking input groups runs without extra bd calls" the number REQ-213. In `docs/security/threat-model.md`, update the RJ17 row and the REQ-117 mentions: journal ids are only looked up in a map built from one `bd list --all` per repo; no journal id becomes a `bd` argument; REQ-117 (b)'s "at most one call per distinct `(repo, tid)`" becomes "at most one call per repo".
  - Verify: the ADR names the candidate `beads-orch-698j`, the measured numbers of the proposal's Why, and says: no persistent map, cache or pool; no new `orch.toml` key, state field, result field, journal field, event, kind, placeholder, label or command; output unchanged; not BREAKING for `orch.toml` or result files. `pytest tests/unit` passes (doc checks).

## 2. One parent map per repo

- [ ] 2.1 In `specs.py`, add `parents_of(rows) -> dict[str, str]` (design Decision 1) and change `change_group` to look up `cache[repo]`, building it once from `all_issues(repo)` on the first undotted checked id of a configured repo. A raising `all_issues` (`RuntimeError`, `OSError`, `ValueError`, `subprocess.SubprocessError`) stores an empty map (Decision 2). Keep the signature, the dotted-id path and the id checks before any call. Drop the use of `issue` for grouping. Update the docstring.
  - Verify (unit, `tests/unit/test_specs.py`, `all_issues` monkeypatched, no process): rework `_group_env` to fake `all_issues` and record its repos. `test_req212_a_one_list_per_repo`: three undotted ids of `r` and one of `q` through one cache give two calls, `["r", "q"]`, and the right parents. Extend `test_change_group_unusable_parent_maps_to_itself` (parent `None`, `-x`, `bad id`, `5`, missing key, a non-dict row) and `test_change_group_bd_failure_maps_to_itself` (parametrized over the four exception types; two ids, one call). `test_change_group_hierarchical_id_is_its_root` and `test_change_group_unknown_repo_or_bad_id_makes_no_call` keep asserting no call. A ticket missing from the rows maps to itself.

## 3. Callers

- [ ] 3.1 `orch metrics`: no code change beyond 2.1 is expected in `cli.cmd_metrics`; its one `cache` already spans the change table and `--tests`. Teach `_parent_bd` in `tests/integration/test_logs_metrics.py` to answer `list` (with `--all`) with rows `{"id", "parent"}` and to fail as before when asked to, and replace `_bd_shows` by a helper that returns every logged argv.
  - Verify (integration): `test_metrics_parent_lookup_once` and `test_req117_b_…` (renamed `test_req117_b_one_list_per_repo_and_option_parent`) assert one `list --all --limit 0` call, no `show` call, and unchanged rows (`epic-7` with 3 runs, `p-9` with 3, `q-1` with 2, no `--help`). `test_req117_a_…` asserts an empty call log. `test_metrics_bd_failure_maps_to_self` asserts one call. New `test_req212_b_since_and_tests_one_call` in `tests/integration/test_req_metrics.py`: `orch metrics --since <date>` and `orch metrics --tests` (with a gate line carrying a `tests` summary) each log at most one `bd` call and no `show`. A repo with only dotted ids logs no call (extend `test_metrics_spec_label` or `test_metrics_since` with an empty-log assert).
- [ ] 3.2 Rank input: `build_input` passes the rows of `_rows_of` to `_changes`, which passes them to `_metrics`; `_metrics` starts its cache with `parents_of` of each repo's rows (design Decision 3). Its exception handling is unchanged.
  - Verify (unit, `tests/unit/test_candidates_input.py`, no process): `test_req213_ranking_input_reuses_rows` uses the `world` fixture without its `change_group` patch, two repos with undotted child tickets whose rows carry `parent`, and fakes that count `all_issues` and `issue` calls. It asserts one `all_issues` call per repo, no `issue` call for grouping, and the runs of the children under the epic's change. An unusable parent (`-x`, `5`) counts under the ticket itself. The existing `test_req137_c_…` and `test_req137_b_…` tests pass unchanged.

## 4. Docs

- [ ] 4.1 Write `changelog.d/+metrics-speed.fixed.md` for users: `orch metrics` and the ranking input read each repo's tickets once instead of one `bd show` per ticket, so they no longer stall for minutes on a busy machine; the output is unchanged. Check `docs/architecture.md` for a description of how `orch metrics` finds a ticket's change and update it.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment; `pytest tests/unit` passes.

## 5. Integration

- [ ] 5.1 Run the merge gate command and `openspec validate metrics-speed --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-698j` (done by `close-candidates`).
- No `orch.toml` change for this repo.
- After the release, on this repo's real journal (needs the real `bd`, so the supervisor or the human runs it):
  - time `orch metrics` with orch idle and again under load (a tester running `pytest -n auto`), and compare with 11 s idle and 10–60 min under load;
  - compare the change table of `orch metrics` with the one from the last release on the same journal; every row must match;
  - check the log of the next ranking runs: the gap between the finished change and the ranking agent's start, compared with about 5 min before `pz2q` and `gjk7`.

  If one `bd list --all` turns out slower than the per-ticket calls it replaces, file a candidate with the numbers; do not add a persistent map.
