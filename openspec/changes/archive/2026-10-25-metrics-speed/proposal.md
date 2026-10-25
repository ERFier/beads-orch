# Proposal

## Why

- **`orch metrics` spends almost all its time in `bd show`.** It groups each journal line by change or epic (`specs.change_group`). A dotted id such as `x-1a2b.3` resolves locally through `root_of`. Every other ticket costs one sequential `bd show <id> --json` (`beads.issue`), once per distinct ticket.
- **Measured on 2026-10-23/24** with this repo's journal `.orchestra/runs.jsonl` (1787 lines, 768 distinct tickets, 123–128 of them undotted):
  - Idle (orch stopped): 11 s wall time. The 128 `bd show` calls take 11.26 s, which is 97 % of the run at 88 ms each. Reading the journal, summing and loading the state take about 0.3 s together.
  - Under load (a tester running `pytest -n auto` on this 4 GB / 12 CPU devcontainer): one `bd show` took 5–28 s, so `orch metrics` takes 10–60 min.
  - The calls also run for `--tests` and `--since`.
- **The same path stalls the loop.** `candidates.build_input` (called from `kinds.py` before every ranking agent, so after each finished change) sums the journal through `candidates._metrics`, which calls `specs.change_group` too. The loop is single-threaded, so it stalls without a log line: about 5 min each before the ranking runs for `pz2q` (22:43:44 → 22:48:59) and `gjk7` (08:38:33 → 08:43:30). Under load it could block orch for 10–60 min. A stalled loop dispatches nothing, so this time is lost for every ticket.
- **One call is enough.** `bd list --all --limit 0 --json` returns every ticket of a repo with its `parent` field when it has one (checked on 2026-10-24: 1959 tickets, 1583 with a parent, in one call).

What is measured is today's cost: the number of `bd show` calls and their time. The time of one `bd list --all` call on this repo was not measured. So the requirements of this change are about the number of `bd` calls, which the tests count. The wall time of `orch metrics` and of the ranking input after the change is a hypothesis. It is measured after the release (Workflow follow-up in `tasks.md`).

Candidates: beads-orch-698j

## What Changes

- **At most one `bd` call per repo for change grouping.** `specs.change_group` builds a ticket → parent map for a repo from one `bd list --all --limit 0 --json` (`beads.all_issues`). It does this the first time it meets an undotted ticket of that repo, and keeps the map in the cache the caller already passes in. It never runs `bd show` for grouping. A repo whose journal lines have only dotted ids, unusable ids or no lines at all gets no `bd` call.
- **Same result as today.** A ticket maps to its parent when the parent passes the id check (`gitops._ID_OK`, no leading `-`). Otherwise it maps to itself. A ticket that the list does not contain maps to itself. A failing `bd list` maps every ticket of that repo to itself and is not retried in the same invocation. Journal ids are no longer passed to `bd` at all: the list call has fixed arguments.
- **Both callers.** `orch metrics` with or without `--since` and `--tests` makes at most one grouping call per repo per invocation. The rank input already reads every repo with `bd list --all` (`candidates._rows_of`). It builds the parent maps from those rows and makes no extra `bd` call for grouping.
- **Nothing persistent.** The map lives only for one `orch metrics` invocation or one ranking input. There is no `state.json` entry, no file next to the journal and no parent recorded in journal lines, because a stored map would get out of sync with Beads.

No new `orch.toml` key, state field, result field, journal field, event, kind, placeholder, label or command. The output of `orch metrics` and the rank input stay unchanged for the same journal and the same tickets. Not BREAKING for `orch.toml` or result files.

Out of scope:
- Skipping the change table when only other tables are wanted (it is always printed).
- The test-budget record at change merge (`gitops._test_budget`) and the gate-debt check (`loop._gate_debt_one`). Both read journal lines only and make no `bd show` per ticket.
- `orch status` printing no `Pipeline: … in flight` line after a pipeline run finished (noted in the candidate's comments).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `run-metrics`: `orch metrics` groups journal lines by change with at most one `bd` call per repo per invocation, and passes no journal id to `bd`.
- `candidate-ranking`: the ranking input groups journal lines by change from the `bd list --all` rows it already reads, with no extra `bd` call.

## Impact

- **Code:** `specs.change_group` (parent map per repo in the caller's cache, built from `beads.all_issues`; it no longer imports `beads.issue` for grouping) and one helper in `specs` that builds the map from list rows. `candidates.build_input`/`_changes`/`_metrics` pass the rows they already read so the cache starts with the maps. `cli.cmd_metrics` is unchanged apart from what `change_group` does.
- **Tests:** offline. The unit tests of `change_group` in `tests/unit/test_specs.py` fake `all_issues` instead of `issue`. The integration tests of `orch metrics` (`tests/integration/test_logs_metrics.py`, `tests/integration/test_req_metrics.py`) count `bd` calls with the existing `_parent_bd` helper, which learns to answer `list`. One unit test of the rank input counts calls. The fakes in `tests/fakes/` are unchanged.
- **Docs:** ADR-0037 and its line in `docs/decisions.md`, the RJ17 row and REQ-117 text in `docs/security/threat-model.md` (no journal id reaches `bd` any more), and a `fixed` changelog fragment.
- **Invariants:** no push, no branch moves, hooks never stopping the loop, and journal lines never driving a decision are not touched. Journal fields still never become a `bd` argument.
