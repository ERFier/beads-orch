# Tasks

Each task is one ticket. "Files" lists what it touches, and "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-294 to REQ-301, and the ADR has the reserved number ADR-0057; keep them.

There is no new e2e test. The registry, the estimates and the heartbeat are in-process (unit). Step lines, the release, the activity file and `orch queue` run with the fake `bd`, temporary git repos and the existing release fixtures (integration). `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened. Time in tests comes from injected clocks; no test asserts wall-clock time.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0057-runtime-visibility.md`.
  - Content:
    - design Decisions 1–8 with their rejected alternatives, the invariants and the risks;
    - the observations of the proposal's Why: 13 silent minutes during the release on 2026-10-20, and no queue view on 2026-10-22;
    - the candidates `beads-orch-6fmj` and `beads-orch-clsm`;
    - that it builds on ADR-0046 (`<data>/pool.json`, the scheduler's `collect`), ADR-0021 (dispatch order) and ADR-0026 Decision 6 (release sub-steps);
    - the added requirements REQ-294 to REQ-301 with their capabilities.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - Add REQ-294 to REQ-301 with class `spec` to the Requirement index of `docs/security/threat-model.md`. Extend the ADR-0046 trust-zone paragraph on D-pool with `<data>/activity.json`: written only by `orch run`, read only by `orch status`, holding no ticket or agent text. Mark it "(amended by ADR-0057)". No new `R-` id.
  - Files: `docs/adr/0057-runtime-visibility.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify:
    - the ADR names both candidates, the command `orch queue` with `--repo`, `--all` and `--json`, the file `<data>/activity.json`, the module `progress.py` and `HEARTBEAT_S = 300`;
    - the ADR says the change is not BREAKING for `orch.toml`, `state.json`, result files or the journal, and adds no `orch.toml` key, state field, journal field or hook event;
    - the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Phases, heartbeats and estimates

- [ ] 2.1 Add `src/beads_orch/progress.py` and `pool.Estimates.lines()` (design Decisions 1, 3, 4 and 5).
  - `phase(subject, what, *, expect=None, announce=True)` as in Decision 1.
  - `beat(now=None)` as in Decision 3, with the constant `HEARTBEAT_S = 300` and an injectable monotonic clock.
  - The pure `expected(lines, *, type, repo, match)` as in Decision 4, and `estimate(type, repo, match)` over a module-level `pool.Estimates`.
  - `install(path)`, `uninstall()` and `read_activity(path) -> list[dict]`, which never raises and returns `[]` for a missing, malformed, other-version or dead-pid file. The file is written as in Decision 5.
  - `pool.Estimates.lines()` returns the cached journal lines. `Estimates.estimate` uses it, and its results are unchanged.
  - Files: `src/beads_orch/progress.py`, `src/beads_orch/pool.py`, `tests/unit/test_progress.py` (new), `tests/unit/test_pool.py`.
  - Verify (unit):
    - `test_req294_phase_announces`: a phase with `announce=True` logs `s: w started`, and with `expect=720` it logs `s: w started (usually 12 min)`; with `announce=False` it logs nothing; the registry is empty after an exception in the block.
    - `test_req295_heartbeat`, with a fake clock: nested phases `pipeline app`/`release` and `release-0.19.0`/`release gate`.
      - At 299 s there is no line.
      - At 300 s there is exactly one `release-0.19.0: release gate still running after 5 min (since …, usually …)` line and none for the outer phase.
      - At 599 s there is no new line, and at 600 s the second one comes.
      - A phase without an estimate says `no estimate`.
      - A `log` stand-in that raises gives one `progress: heartbeat failed: RuntimeError` line, and `beat` returns.
    - `test_req296_expected`, parametrized with the spec scenarios: the five gates give 720; two lines give `None`; another repo gives `None`; failed or reused gates and other steps or tools are not counted; only the last ten matching lines count.
    - `test_activity_file`:
      - install writes `{"v": 1, "pid": <pid>, "phases": []}`, a phase adds its row with `depth`, `since` and `expect_s`, and the row is gone after the phase;
      - a heartbeat does not rewrite the file (same mtime and content);
      - uninstall removes the file;
      - `read_activity` returns `[]` for a missing file, invalid JSON, `"v": 2` and a pid for which `_pid_alive` is false.
    - In `tests/unit/test_pool.py`, the existing estimate tests pass unchanged, and `lines()` rereads only after the size or mtime changed (count `journal.read` calls).
  - TEST: `python -m pytest -q tests/unit/test_progress.py tests/unit/test_pool.py`

- [ ] 2.2 Wire phases into the loop, gates and agent runs (design Decisions 2 and 3).
  - `loop.run` calls `progress.install(C.data / "activity.json")` next to `pool.install`, and `progress.uninstall()` in the same `finally`. `collect()` calls `progress.beat()` before it waits.
  - `gitops._gate_once` opens `phase(ticket or db, f"{stage} gate", expect=…, announce=False)` around the gate process, after admission.
  - `agents._run_once` opens `phase(tid, f"{kind} agent run ({tool})", expect=…, announce=False)` around the agent process.
  - Files: `src/beads_orch/loop.py`, `src/beads_orch/gitops.py`, `src/beads_orch/agents.py`, `tests/integration/test_pool_loop.py`.
  - Verify (integration, fake agent and fake `bd`, the existing `test_pool_loop.py` set-up):
    - `test_req295_loop_beats_and_publishes`: with `progress.HEARTBEAT_S` patched to 0, a loop pass with one ticket job gives at least one `still running` line for `<tid>: <kind> agent run (<tool>)`.
    - While the gate runs, `<data>/activity.json` lists the gate phase; after the run the file is gone.
    - Existing log lines (`attempt gate started`, `starting <tool>`) appear unchanged and once.
  - TEST: `python -m pytest -q tests/integration/test_pool_loop.py`

## 3. Pipeline start lines and the release notification

- [ ] 3.1 Add step and release phases and the notification (design Decisions 2 and 6).
  - `pipeline._step_once` wraps `run_step` in `progress.phase(f"pipeline {db}", step, expect=progress.estimate("pipeline", db, {"step": step, "outcome": "done"}), announce=e["state"] == "running")`.
  - `_release_steps` wraps each sub-step it runs in a phase with the texts of Decision 2. Steps 3–5 stay inside the existing claim.
  - Right before `release_gate` it calls `notify` with the text of REQ-298 inside `try/except Exception`.
  - Files: `src/beads_orch/pipeline.py`, `tests/integration/test_pipeline_release.py`, `tests/integration/test_pipeline_command.py`.
  - Verify (integration, existing fixtures):
    - `test_req297_release_start_lines`: a full release logs the lines of the spec scenario "Release with all sub-steps" in order. A resume after a hold with `release.commit` recorded logs `release started` again but no gate sub-step line.
    - `test_req297_command_step_start_line` (`test_pipeline_command.py`): `pipeline <db>: command:<name> started` precedes the `exited 0` line. A step that waits on three ticks logs its start once.
    - `test_req298_release_notification`: with `notify` recorded, exactly one notification with the spec text is sent per release-gate start. With `notify` raising `OSError`, the log has `pipeline <db>: notification failed: OSError` and the release outcome is `done`.
  - TEST: `python -m pytest -q tests/integration/test_pipeline_release.py tests/integration/test_pipeline_command.py`

## 4. Activity in `orch status`

- [ ] 4.1 Print the `Activity:` block (design Decision 5).
  - `cli.cmd_status`, after the Jobs block, calls `progress.read_activity(C.data / "activity.json")`. It prints `Activity:` and one line per phase as in Decision 5, with times in local time, `journal.duration_text` and `flow.one_line`.
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_req_status_text.py`.
  - Verify (integration, `orch status` with the fake `bd` and a written activity file whose pid is the test's own):
    - `test_req299_activity_block`: covers the spec scenario "Release gate running", with a phase started at a fixed time and an estimate of 720 s.
    - `test_req299_no_activity`, parametrized: a dead pid (a pid stand-in for which `_pid_alive` is false), a missing file, `"phases": []`. Each gives no `Activity:` line, and the rest of the output equals the output without the file.
    - A subject with a control character is printed through `one_line`.
  - TEST: `python -m pytest -q tests/integration/test_req_status_text.py`

## 5. `orch queue`

- [ ] 5.1 Share the dispatch order (design Decision 7).
  - `loop.dispatch_order(…)` is a lazy generator with the fast path and `flow.order` of today's `next_ticket`. `next_ticket` returns its first item.
  - `dispatchable` gains `skipped`, with the reasons of Decision 7.
  - With `quiet`, `dispatch_order` logs nothing and leaves `_WIP`, `_HELD`, `_CHANGE_HELD` and `_WAITING` unchanged.
  - Files: `src/beads_orch/loop.py`, `tests/unit/test_req_flow_order.py`.
  - Verify (unit, with the existing stand-ins of `test_req_flow_order.py`):
    - the existing order tests pass unchanged;
    - `test_req300_dispatch_order_lazy`: with two repos, taking the first item reads the open tickets of the first repo only (count the `open_issues` stand-in's calls, equal to today's `next_ticket`);
    - `test_req300_quiet_order`: `quiet=True` logs nothing and leaves the four memos as they were;
    - `test_req301_skipped_reasons`, parametrized over `label`, `not-open`, `provider-paused`, `sub-tickets` and `change-held` with their details.
  - TEST: `python -m pytest -q tests/unit/test_req_flow_order.py`

- [ ] 5.2 Add the command `orch queue` (design Decision 8).
  - `cli.cmd_queue` with the parser entry, help texts for the command and every option, and bash completion (the command name, and repo names for `--repo`).
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_queue_cli.py` (new), `tests/unit/test_cli_help.py`.
  - Verify:
    - Integration, fake `bd`:
      - `test_req300_queue_order`: expedited first, then the stages, with `bd ready #k`, the role and the tool from `pick_tool`, and `-` for an agentless kind.
      - `test_req300_queue_matches_loop`: for the same tickets and state, the printed order equals the sequence of `next_ticket` picks when each pick is removed from the ready rows before the next call (`max_parallel` 1).
      - `test_req300_queue_header`: covers a dispatch pause and a schedule hold on `tickets`.
      - `test_req300_queue_read_only`: with `orch.lock` held by another process stand-in, it exits 0; `state.json` and `<data>/pool.json` are byte-identical; the fake `bd` saw only read commands.
      - `test_req301_queue_all_reasons`, parametrized over the spec scenarios: blocked, question, change held and provider paused, plus `label` (`awaiting-review`), `wip` and `in progress` with a `runs` entry.
      - `test_req301_queue_json`: the document has `"v": 1` and the reason codes of Decision 8.
      - `--repo` with an unknown repo exits 2 and names the repos.
    - Unit: `tests/unit/test_cli_help.py` covers `queue` and its options.
  - TEST: `python -m pytest -q tests/integration/test_queue_cli.py tests/unit/test_cli_help.py`

## 6. Docs

- [ ] 6.1 Update the user docs and add the fragment.
  - `docs/architecture.md`:
    - module map row `progress.py`, and `pool.Estimates.lines()` in the `pool.py` row;
    - data-file table row `<data>/activity.json` (not a state field);
    - the loop section: heartbeats from `collect`, `dispatch_order` shared by `next_ticket` and `orch queue`;
    - the CLI list: `orch queue`.
  - `docs/extending.md`:
    - the `orch status` section: the `Activity:` block;
    - a new `orch queue` section: the lines, `--all` reasons, the JSON document and the limitation of Decision 8;
    - the log lines of REQ-294, REQ-295 and REQ-297, and the release notification.
  - `changelog.d/+runtime-visibility.added.md`: one `added` fragment ("orch logs the start of pipeline steps and release sub-steps, a heartbeat every 5 minutes for long phases with an estimate from the journal, shows the current activity in `orch status`, and the new `orch queue` shows the dispatch order and why tickets wait.").
  - Files: `docs/architecture.md`, `docs/extending.md`, `changelog.d/+runtime-visibility.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under added; the doc checks pass.
  - TEST: `python -m pytest -q tests/unit`

## 7. Integration

- [ ] 7.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate runtime-visibility --strict`. Fix what fails in the task that caused it.
  - Check that no existing test changed its expectations (`git diff develop -- tests/` shows only additions and new parameters).
  - Files: none beyond fixes.
  - Verify: both commands exit 0.
  - TEST: `ruff check . && ruff format --check . && mypy && python -m pytest -q && openspec validate runtime-visibility --strict`

## Workflow follow-up

- Close the candidates `beads-orch-6fmj` and `beads-orch-clsm` (the `close-candidates` step does it).
- Keep `beads-orch-95aq` (`runs` entries for merge, summary and pipeline jobs), `beads-orch-esx` (ETA estimates) and `beads-orch-qdz1` (notification routing) open; they build on this change.
- No `orch.toml` change for this repo.
- After the release and the restart of `orch run`:
  - check that the next release logs the five sub-step lines and a heartbeat during its gate, and that the phone gets the release notification;
  - check that `orch status` shows `Activity:` during a gate and that `orch queue --all` lists the waiting tickets with their reasons.
