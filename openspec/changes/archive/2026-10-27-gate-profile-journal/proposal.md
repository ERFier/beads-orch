# Proposal

## Why

- **The wall part of the test budget mixes gate profiles.** Since office hours (ADR-0045, 0.31.0), this repo's gates in the office window run with `ORCH_GATE_WORKERS=4` and `nice = 10`; outside it they run with `-n auto` (12 workers) and normal priority. On 2026-10-27 the user reported the log line `beads-orch-0zhg: test budget +3.2 s estimated gate time, +0 e2e tests; wall +390.8 s, noise 121.0 s`. The journal (`.orchestra/runs.jsonl`) shows why:
  - G, `beads-orch-0zhg`'s full merge gate, started 2026-10-27 09:40 UTC in the office window: 929.9 s, `cpu_s` 2007.4, 6005 tests.
  - R, the gate before it (`beads-orch-0zhg.1`, 05:32 UTC, off hours): 539.1 s, `cpu_s` 3239.7, 5973 tests.
  - The ten earlier gates that make up `noise_s` ran under both profiles (453.2 s to 809.9 s).

  `journal.test_budget` takes `added_s` = G − R and `noise_s` over earlier gates without knowing under which profile each ran. The +390.8 s is mostly the profile, not the change: the change added 32 tests and an estimated 3.2 s.
- **The journal cannot tell the profiles apart.** A gate line records the command, which stays the same on purpose (ADR-0045 keeps `ORCH_GATE_WORKERS` out of the command and the reuse fingerprint), but not the worker count or the niceness the gate ran with.
- **The same mix reaches every reader of past gate times:**
  - `journal.debt_window`: the median of the last full merge gates that files the `gate-debt` ticket (this repo: `gate_target_s = 300`);
  - the per-scope median of `orch metrics`, which the office-hours follow-up check "compare median merge-gate time inside and outside the office window" needs split;
  - the admission estimates of parallel dispatch (ADR-0046): a gate's CPU need is its CPU time per wall second, which depends on the worker count (`0zhg`: 2007.4 / 929.9 = 2.2 cores; `0zhg.1`: 3239.7 / 539.1 = 6.0 cores).
- **`est_s` is not affected the same way.** It uses G's per-test seconds scaled to G's own wall time (ADR-0034 Decision 1); R contributes only test counts. The per-test seconds change with the worker count, but `est_s` stays within G's profile.

This change takes the candidate `beads-orch-p7j9`.

Candidates: beads-orch-p7j9

## What Changes

- **Gate lines record the gate profile.** Every gate line in `runs.jsonl` gets `gate_workers` (the `ORCH_GATE_WORKERS` value orch set for the gate, or `null`) and `nice` (the niceness orch asked for, `0` without one). A reused gate line records the profile that was active when the gate was due.
- **Readers group gates by profile.** A line without the fields (older orch) counts as `gate_workers` `null`, `nice` 0, that is "workers auto, nice 0". A line with a malformed value matches no profile.
- **The test budget compares wall time only between like gates.**
  - `added_s` is G minus the last earlier full merge gate with G's profile; it is unknown without one.
  - `noise_s` uses only earlier gates with G's profile; it is unknown below 3.
  - `added_tests`, `added_e2e` and `est_s` keep their reference R, so the over-budget decision does not change.
  - The log line, the `Test budget exceeded` note and the `Test debt measured` note name the profile and the number of earlier like gates, so a `-` comes with its reason.
- **The gate-debt window holds only like gates.** It takes the profile of the repo's newest counted gate and the last `gate_target_window` counted gates with that profile. The debt ticket and its log line name the profile.
- **`orch metrics` splits the gate-scope table by profile.** One row per scope and profile, with a `profile` column; the CSV file gets `gate_workers` and `nice` columns.
- **Gate admission estimates prefer like gates.** A gate's estimate uses the last ten lines of the same stage, repo and active profile where there is at least one; otherwise it keeps the current behaviour (any profile).

New journal fields: `gate_workers` and `nice` on gate lines. New fields in a change's `state.json` `test_budget` record: `profile`, `like_gates`, `wall_ref_ticket`, `wall_ref_start`. No new `orch.toml` key, result-file field, hook event, kind, label, CLI command, module or dependency. Changed output: the test-budget log line and notes, the debt ticket text and log line, the `orch metrics` scope table and `metrics-scope.csv`. Not BREAKING for `orch.toml`, `state.json`, result files or journal readers: older lines read as "workers auto, nice 0".

Out of scope:
- Estimating ticket, epic and change durations from past runs (`beads-orch-esx`). It can use the new fields later.
- A per-profile gate target (`gate_target_s` per profile) or a different target in office hours.
- Splitting the change, ticket, role, tool and day tables of `orch metrics` by profile; they are sums, not medians.
- Agent admission estimates: agents do not get `ORCH_GATE_WORKERS`.
- Rewriting or back-filling old journal lines.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `run-journal`: gate lines record `gate_workers` and `nice`; readers default older lines to "workers auto, nice 0".
- `test-budget`: `added_s` and `noise_s` compare only gates with G's profile; outputs name the profile and the count of like gates.
- `gate-debt`: the debt window holds only gates with the profile of the newest counted gate.
- `run-metrics`: the gate-scope table and CSV split by profile.
- `parallel-dispatch`: gate estimates prefer lines with the active profile.

## Impact

- **Code:** `gitops.py` (`_gate_once` keeps the applied profile next to `_gate_readings`; every `_journal_gate` call passes it), `journal.py` (`append_gate` fields, a new `gate_profile(line)` and `profile_text`, `test_budget`, `debt_window`, `scope_rows`), `gitops._test_budget`, `test_debt_text` and `_measured_text`, `loop.py` (debt check and `gate_debt_text`), `cli.py` (scope table and CSV), `pool.py` (`estimate` takes the profile), `gitops.pool_need`.
- **Tests:** offline. Unit tests for `gate_profile`, `test_budget`, `debt_window`, `scope_rows`, `pool.estimate` and the debt text with journal lines written by the test. Integration tests for the gate line fields under a schedule profile (`ORCH_MACHINE_CONFIG`), the budget log and notes, the debt ticket and `orch metrics`. `tests/fakes/` unchanged. No new e2e test.
- **Docs:** ADR-0049 and its line in `docs/decisions.md`, the requirement index in `docs/security/threat-model.md`, `docs/architecture.md` (journal gate-line fields, test budget, gate debt, admission estimates), `docs/extending.md` (the `ORCH_GATE_WORKERS` section names the journal fields), and one `fixed` fragment.
- **Invariants:** no push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. The journal stays orch-written; the new fields are integers orch formats itself, and readers check them like the other numeric fields.
