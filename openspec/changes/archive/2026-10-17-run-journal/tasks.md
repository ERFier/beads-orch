# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0022-run-journal-and-usage.md` with design Decisions 1–6 and the rejected alternatives (journal in `state.json`, SQLite, copying transcripts). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0021 and states that the journal holds no prompt text, output or environment values.

## 2. Journal

- [ ] 2.1 Add the journal module: append one JSON line (`"v": 1`, `"type"`) under the state lock with one write; a reader that skips malformed lines; `[general] journal` (bool, default true) in config loading and the `orch init` templates (Decision 1).
  - Verify with tests in `tests/unit`: a written line reads back; a truncated last line and a line without `v` are skipped; `journal = "yes"` is rejected with a message naming `journal`; an older `orch.toml` without the key loads with journaling on.
- [ ] 2.2 Journal every agent run in `agents.run_agent`, including continuation and rerun runs, with the fields of the spec; add the strategy method `transcript(session, cwd)` with the Claude Code and Codex implementations (Decision 2).
  - Verify: an e2e test with the fake agent finds one journal line per run with role, tool, exit code, result status and log path; a timed-out run has class `timeout`; unit tests for the Claude path slug and for `None` when the file is missing.
- [ ] 2.3 Log `<tid>: attempt gate started` / `merge gate started`, add ` in <n> s` to the gate result lines, and journal each gate run, the rerun and a reused gate (Decision 4).
  - Verify: integration tests on `run_gate` with a fake gate for passed, failed, timeout, env, reused and flaky (two lines, rerun marked flaky); durations come from a patched monotonic clock, never from wall time.

## 3. Usage

- [ ] 3.1 Move the usage reading of `scripts/orch_stats.py` into the strategies as `usage(path, start, end)` for Claude Code and Codex with the limits of Decision 3, and write the result into the run's journal line.
  - Verify with tests in `tests/unit` on fixture files: a Claude transcript with a `cost-state` row; one with only message usage (deduplicated by id); a Codex session; and malformed input (invalid JSON line, negative number, over the size limit) that yields partial or no usage without raising.

## 4. Commands

- [ ] 4.1 Add `orch logs <ticket> [--last | --run N]` (Decision 5).
  - Verify with tests in `tests/integration`: the listing order and durations for a prepared journal; `--last` prints the log and the transcript path; `--run 9` with three runs exits non-zero and names the range; journal off prints that it is off.
- [ ] 4.2 Add `orch metrics [--since DATE] [--csv DIR]` with the tables of the spec and the share of runs with usage.
  - Verify with tests in `tests/integration`: per-change totals and `20/22 runs with usage` on a prepared journal; `--since` filters; no journal → message and exit 0; `--csv` writes one file per table.

## 5. Statistics script and docs

- [ ] 5.1 Make `scripts/orch_stats.py` prefer journal lines and keep its reconstruction for runs before the journal (Decision 6).
  - Verify: a test of the script on a fixture data directory with both journal lines and older logs counts each run once.
- [ ] 5.2 Document the journal, the gate lines, `orch logs` and `orch metrics` in `docs/architecture.md`, the README and `docs/run-statistics.md` ("How to update"); add `changelog.d/+run-journal.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment; the README command list matches `orch --help`.

## 6. Integration

- [ ] 6.1 Run the merge gate command and `openspec validate run-journal --strict`.
  - Verify: both pass on the integration branch.

## Workflow follow-up

- After archive, close `beads-orch-igz`, `beads-orch-8m8` and `beads-orch-b9z`.
- In the next statistics snapshot, take merge and gate times from `orch metrics` instead of estimating them, and compare with the estimates of the 2026-10-17 snapshots.
