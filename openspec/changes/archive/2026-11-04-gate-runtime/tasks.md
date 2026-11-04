# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-533 to REQ-540;
- ADR number ADR-0108;
- risk R-206.

Where the tests go:
- **Unit:** the phase parser and its bounds, the stamping with a fake clock, the phase list rules, the CPU sum over a fake `/proc` tree, the hang decision over fake samples, the two keys, the journal fields, the metrics table and the debt text. All of these run in-process.
- **Integration:** a real gate process through the gate shell that writes phase lines and has setup and check blocks; a real FIFO in place of the phase file; a real `sleep` process run through `util.sh` with a hang watch built directly with a 1 s stretch.
- **e2e:** none. Every behaviour shows at a lower tier.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`. No test asserts a wall-clock time below 5 s; the hang tests use fake clocks and fake samples, or assert only the outcome.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0108-gate-runtime.md` and the security docs.
  - The ADR records:
    - design Decisions 1–9 with their rejected alternatives, the invariants, R-206 and the migration;
    - the observations of the proposal's Why (the two hung attempt gates of `beads-orch-78uk.1` on 2026-11-01, 7 207 s; the 2 timeouts among 2 186 gate lines; the duration ratios up to 541; the 755 s median of 203 full merge gates against about 415 s of test time);
    - that no saving is claimed;
    - the candidates `beads-orch-d8nf` and `beads-orch-rfiv`, REQ-533 to REQ-540 and the three modified capabilities.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0108` and the areas `gate` and `journal`.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## gate runtime (ADR-0108)`. It covers the phase file as untrusted data written by agent-controlled code (bounds, patterns, `O_NOFOLLOW`, non-regular files), the phase names in metrics and in the debt ticket's escaped block, and the stop of only the gate's own process group.
    - `docs/security/security-requirements.md`: index lines for REQ-533 to REQ-540, as `<capability>: <requirement name>`.
    - `docs/security/risk-register.md`: R-206, "a healthy but quiet gate is stopped as hung, or forged phase lines mislead metrics and the gate-debt ticket", with the mitigations of design "Risks".
  - Files: `docs/adr/0108-gate-runtime.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Phases

- [ ] 2.1 Parse and stamp phase lines (REQ-534, the reading part of REQ-533, REQ-535 phase rules, design Decisions 2, 3 and 5).
  - `src/beads_orch/gatephases.py` (new, stdlib only):
    - `Reader(path, clock)`: opens with `O_NONBLOCK | O_NOFOLLOW`, checks `S_ISREG` with `fstat`, reads new bytes from its offset up to 64 KiB in total, splits complete lines, and stamps each with `clock()` (wall and monotonic);
    - `parse_line(text)`: the two forms with the name pattern and the `rc` range, else None;
    - `Phases`: applies stamped lines (a `begin` closes the open phase with `rc` null, an `end` for the open name closes it with its `rc`, an `end` for another name is dropped), keeps the first 50, counts dropped lines;
    - `Phases.finish(end, rc)`: closes the open phase with the gate's end and exit status (`rc` None after a timeout or hang) and returns the journal list `{name, start, end, duration_s, rc}`, or None when empty.
  - Files: `src/beads_orch/gatephases.py`, `tests/unit/test_gate_phases.py` (new).
  - Verify (unit, fake clock, files in `tmp_path`): "Hostile line" (parser part) and "Too many phases" as `test_req534_…`; "Explicit end" and "Timed-out gate" on stamped lines as `test_req535_…`; a growth check that reading 64 KiB of lines takes at most twenty times the CPU time of 6 KiB.
  - Gate: `python -m pytest -q tests/unit/test_gate_phases.py`

- [ ] 2.2 Offer the phase file to every local gate run and mark setup and check (REQ-533, REQ-534 file rules, design Decisions 1 and 4).
  - `util.sh(..., group=True)` takes an optional `watch` callable, called on the first wake-up at least 1 s after the last call and once after the leader ended. A raised `GateHung` from the watch ends the group with `_kill_tree` and is re-raised with the output attached, like `TimeoutExpired`. Without `watch` nothing changes.
  - `gatebackends.run_local` creates the phase file in the run's temp dir, sets `ORCH_GATE_PHASES` in the environment only, builds a `gatephases.Reader` as the watch, and puts the finished phase list on `gitops._gate_readings` next to `peak_rss_mb` and `cpu_s`. The file goes with the temp dir.
  - `gitops.gate_script` writes `begin setup` / `end setup $?` and `begin check` / `end check $?` with `printf` into `"$ORCH_GATE_PHASES"` when the variable is set, only around existing setup and check blocks. Without both blocks the script is still exactly the command.
  - Files: `src/beads_orch/util.py`, `src/beads_orch/gatebackends.py`, `src/beads_orch/gitops.py`, `tests/integration/test_gate_phases.py` (new), `tests/unit/test_gate.py`.
  - Verify (integration, real gate shell in a temporary git repo): "Gate writes phases", "Gate writes nothing", "Setup and check marked" and "File removed" as `test_req533_…`; "Hostile line" (no file `pwned`), "File replaced by a FIFO" and "Same fingerprint" as `test_req534_…`. (unit): "No setup, no check" as `test_req533_…`, and the existing `gate_script` tests pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_gate_phases.py tests/unit/test_gate.py tests/integration/test_req_gate_temp.py tests/unit/test_req_gate_reuse.py`

- [ ] 2.3 Record the phases in the journal (REQ-535, design Decision 5).
  - `gitops.GateRun` gets `phases: list[dict] | None = None`. `_run_once` and `_execute_gate.once` pass it from the readings, and the journal writer adds `phases` only when it is not None. Reused gates stay without it.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/gatebackends.py`, `src/beads_orch/journal.py`, `tests/unit/test_journal.py`, `tests/integration/test_req_gate_journal.py`.
  - Verify (unit): "Older lines" as `test_req535_…` with lines without `phases`. (integration): "Merge gate with phases" through a real gate shell as `test_req535_…`. The existing journal tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_journal.py tests/integration/test_req_gate_journal.py`

- [ ] 2.4 Show phases in `orch metrics` and in the gate-debt ticket (REQ-536, REQ-537, design Decision 6).
  - `journal.py`: the phase rows per repo, stage, scope and phase name, and `(unmarked)` per gate, never below 0; the phase medians of a debt window.
  - `cli.cmd_metrics`: the table "gate phases" after the scope table, left out without data; `--csv` writes `metrics-phases.csv`.
  - `loop.gate_debt_text`: the key `phases` in the JSON data block when a window gate has phases, and the one fixed sentence. Without phases the text is byte for byte today's.
  - Files: `src/beads_orch/journal.py`, `src/beads_orch/cli.py`, `src/beads_orch/loop.py`, `tests/unit/test_metrics_phases.py` (new), `tests/unit/test_gate_debt_text.py`.
  - Verify (unit): every scenario of REQ-536 as `test_req536_…` and of REQ-537 as `test_req537_…`. The existing metrics and gate-debt tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_metrics_phases.py tests/unit/test_gate_debt_text.py tests/unit/test_metrics_tests.py tests/integration/test_req_metrics.py tests/integration/test_gate_debt.py`

## 3. Hang check

- [ ] 3.1 Add the keys `gate_hang_idle_s` and `gate_hang_factor` (REQ-538, design Decision 7).
  - `confkeys.py`: `general.gate_hang_idle_s` (default 600) and `general.gate_hang_factor` (default 2), class `exec`.
  - `config.py`: the type and range checks, with errors naming the key, and the reload keeping the previous configuration.
  - Files: `src/beads_orch/confkeys.py`, `src/beads_orch/config.py`, `tests/unit/test_config_gate_hang.py` (new).
  - Verify (unit): every scenario of REQ-538 as `test_req538_…`. The layered-config catalog and config-show tests pass with the new keys.
  - Gate: `python -m pytest -q tests/unit/test_config_gate_hang.py tests/unit/test_req_layered_catalog.py tests/unit/test_req_config_show.py`

- [ ] 3.2 Read the group's CPU time and decide a hang (REQ-539, design Decision 7).
  - `util.group_rss` becomes a scan that also returns the CPU ticks per live process of the group (`utime + stime + cutime + cstime`), converted with `SC_CLK_TCK`; `group_rss` keeps its signature and result.
  - `src/beads_orch/gatephases.py` or a new `HangWatch` next to it: keeps the CPU samples of one run, computes the growth (positive per-process differences plus the whole time of a new process), `idle_max_s`, and raises `util.GateHung(idle_s, after_s)` when the run is past `gate_hang_factor` times its estimate (or has none) and the growth over the last `gate_hang_idle_s` is below `0.01 * gate_hang_idle_s` CPU seconds. No readings, or `gate_hang_idle_s = 0`: no check.
  - `run_local` combines the phase reader and the hang watch into the one `watch` callable, with the estimate it already passes to `progress.phase`. The admission wait is not run time. Remote backends get no watch.
  - Files: `src/beads_orch/util.py`, `src/beads_orch/gatephases.py`, `src/beads_orch/gatebackends.py`, `tests/unit/test_gate_hang.py` (new), `tests/unit/test_util.py`, `tests/integration/test_gate_hang.py` (new).
  - Verify (unit, fake `/proc` tree and fake clock): "Hung attempt gate", "Busy gate", "Quiet before the multiple" and "Check off" as `test_req539_…`; the CPU sum over a fake `/proc` with a process that appears and one that leaves; `group_rss`'s existing tests pass unchanged. (integration): a real `sleep 60` run through `util.sh` with a `HangWatch` built directly with a 1 s stretch and factor 1 ends with `GateHung` and leaves no process of its group, as `test_req539_…`. "Remote backend" with the fake remote backend as `test_req539_…`.
  - Gate: `python -m pytest -q tests/unit/test_gate_hang.py tests/unit/test_util.py tests/integration/test_gate_hang.py tests/integration/test_req_gate_backends_remote.py`

- [ ] 3.3 Report a hang as a hang (REQ-540, design Decision 8).
  - `GateRun` gets `hang: dict | None = None` and `idle_max_s: int | None = None`; the journal writer adds them when set. The outcome of a hung run stays `timeout`.
  - `gitops._execute_gate` and `gitops._stage_verdict`: the finding `Acceptance gate hung (<cmd>): no CPU for N s after M s (usually X); last output: ...` for a hung run; the gate kind stays `code`.
  - The log line `<subject>: <stage> gate hung: no CPU for N s after M s (usually X)`, with `no estimate` when there is none.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/gatebackends.py`, `src/beads_orch/journal.py`, `tests/unit/test_gate_hang.py`, `tests/integration/test_req_gate_output.py`.
  - Verify (unit, with a stubbed `sh` raising `GateHung`): "Hung gate recorded" and "Older lines" as `test_req540_…`. (integration): "Normal gate records its longest quiet stretch" through a real gate shell as `test_req540_…`. The existing timeout tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_gate_hang.py tests/integration/test_req_gate_output.py tests/integration/test_req_metrics.py`

## 4. Docs and changelog

- [ ] 4.1 Update the docs, the templates and the changelog.
  - `docs/architecture.md`, gate section: the phase file, orch's stamps, the bounds, the `setup` and `check` markers, the hang check and its report.
  - `docs/extending.md`: writing phase markers from a gate, with a POSIX shell helper and examples for Python, Go and TypeScript projects, each guarded so the command works where `ORCH_GATE_PHASES` is unset.
  - `docs/reference/configuration.md`: regenerated for the two keys.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: one commented phase-marker example beside the `ORCH_GATE_REPORT` examples, and the two keys commented under `[general]`.
  - Fragments:
    - `changelog.d/+gate-runtime.added.md`: "Gates can mark phases by appending `begin <name>` lines to `$ORCH_GATE_PHASES`; gate journal lines record `phases` and `idle_max_s`, `orch metrics` shows a gate-phase table (`metrics-phases.csv`), and gate-debt tickets carry the phase medians. `[general] gate_hang_idle_s` and `gate_hang_factor` configure the hang check."
    - `changelog.d/+gate-runtime.changed.md`: "A local gate whose process group uses no CPU for `gate_hang_idle_s` (default 600 s) after `gate_hang_factor` times its usual duration is stopped as hung instead of running until `timeout_s`; its journal line keeps outcome `timeout` and adds `hang`. Set `gate_hang_idle_s = 0` for the old behaviour."
  - Files: the docs, the templates and the fragments above.
  - Verify (unit/integration): the docs-site, docs-reference, docs-gates and workspace-template checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_docs_gates.py tests/integration/test_workspace_template.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate gate-runtime --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–4, that a gate without setup, check and phase lines runs exactly as before, and that no subprocess uses `shell=True`.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate gate-runtime --strict`

## Workflow follow-up

- After the release, add phase markers to this repo's `test_command` in `orch.toml` (ruff, ruff format, mypy, the xdist pytest pass, the serial pass, the docs build), with the guarded helper from `docs/extending.md`. Check with `orch config show` and the `phases` of the next full merge gate line.
- After two weeks of full merge gates with phases, run `orch metrics` and report the median per phase against the gate median, and the `(unmarked)` share. File candidates for the phases outside the tests that take the most time.
- After two weeks, report the distribution of `idle_max_s` per repo and stage from the journal, and every line with `hang`. If a healthy gate came within a factor of two of `gate_hang_idle_s`, or a hang was stopped late, propose a new default through a candidate.
