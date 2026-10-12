# Tasks

## 1. The e2e marker

- [ ] 1.1 Register the marker `e2e` and `addopts = "--strict-markers"` under `[tool.pytest.ini_options]` in `pyproject.toml` (design Decision 7).
  - Run the suite with `--durations=0`, rank modules by total time, and set `pytestmark = pytest.mark.e2e` in every module whose tests drive `Workspace.cycle`, call `orch run` or start concurrent orch processes. That includes at least `tests/test_flow.py` and `tests/test_lock.py`.
  - Add a guard test asserting that both modules carry the marker.
  - Document `-m "not e2e"` in `docs/development.md`.
  - Verify:
    - `python -m pytest -q -m "not e2e"` runs no test of `tests/test_flow.py` and takes under half the time of the full suite. Put both times in the commit message.
    - `python -m pytest -q` runs the same number of tests as before.
    - A test marked `@pytest.mark.e2e2` fails collection.

## 2. Decision record

- [ ] 2.1 Write `docs/adr/0013-gate-stages-reuse-and-rerun.md` with design Decisions 1–5:
  - the trust argument for skipping a gate on the same tree and fingerprint,
  - the REQ-6 argument for an operator-written rerun command,
  - the rejected alternatives,
  - the one-sentence amendment to ADR-0011's merge-gate decision.

  Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0012.

## 3. Attempt gate command

- [ ] 3.1 Add the optional per-repo key `attempt_test_command`, validated as a string at config load and on reload. Use it in `gitops.test_cmd` as the attempt fallback after the `TEST:` line and before `test_command`; the merge selection stays unchanged (design Decision 1).
  - Verify with unit tests:
    - all three scenarios of the attempt-gate requirement;
    - the merge gate runs `test_command` with `attempt_test_command` set;
    - `attempt_test_command = ["pytest"]` makes `orch status` exit non-zero naming the key.
- [ ] 3.2 Document `attempt_test_command` in `docs/extending.md` and as a commented line in `src/beads_orch/templates/orch.toml`. Add `changelog.d/+gate-efficiency-attempt-gate.added.md`.
  - Verify: `orch init` output contains the commented key and still loads; `towncrier build --draft --version 0.0.0` lists the fragment.

## 4. Gate reuse on the same tree

- [ ] 4.1 Compute the worktree's tree id (`git add -A`, `git write-tree`) and the gate fingerprint in `gitops.run_gate`. Skip a gate whose tree and fingerprint match the ticket's `gate_ok` record, and log the skip with the earlier commit. Write the record after a green run that needed no rerun (design Decision 2).
  - Pass the ticket's state dict from `kinds.process_work` and `gitops.do_merge`. Fill in the record's commit after `commit_all`, and use `HEAD` at merge.
  - Add the per-repo boolean `reuse_gate_results` (default `true`, validated at load).
  - Verify with flow tests:
    - A ticket whose merge was refused because the main checkout had uncommitted changes is merged on the next `orch approve` without a second gate run. The fake gate counts its runs in a file.
    - A base branch commit between the two approves makes the gate run.
    - A changed `gate_setup` makes the gate run.
    - With `reuse_gate_results = false` both gates run.
    - A state file without `gate_ok` loads and the gate runs.
    - `reuse_gate_results = "yes"` is rejected naming the key.
- [ ] 4.2 Document the record, the skip log line and `reuse_gate_results` in `docs/architecture.md` (gate and merge section) and `docs/extending.md`, and as a commented line in the template `orch.toml`. Add `changelog.d/+gate-efficiency-reuse.changed.md`, saying the skip is on by default and how to turn it off.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 5. One rerun of a failed gate

- [ ] 5.1 Teach both fake `bd`s (`tests/fakes/bd` and `tests/fakes/bd-go/main.go`) `update --append-notes`, which appends with a newline like real `bd`. Rebuild the native binaries with `tests/fakes/bd-go/build.py`.
  - Verify: a test in `tests/test_fake_bd.py` runs against both fakes and gets identical notes after two appends; the binary freshness test passes.
- [ ] 5.2 Add the optional per-repo key `gate_rerun`, validated as a string. In `gitops.run_gate`, rerun `gate_setup` followed by `gate_rerun` once after a code failure that is neither a timeout nor a setup failure, through the same shell, worktree and timeout. On a pass, return passed with a rerun flag. On a fail, return both output tails within the existing length limit (design Decision 3).
  - Verify with unit and flow tests:
    - A gate that fails once and then passes (the fake gate fails on its first call) counts no attempt and is committed and reviewed.
    - The same at merge is merged, not sent back.
    - A gate failing twice counts an attempt with both tails in the reason.
    - Without `gate_rerun` there is no second run.
    - A `gate_setup` failure and a `command not found` first line are not rerun.
    - A timed-out gate is not rerun.
    - A rerun pass writes no `gate_ok` record.
- [ ] 5.3 Add the hook event `gate_flaky` to `hooks.EVENTS`. Factor the title-and-label lookup of `cli.cmd_backlog` into `beads.find_backlog(db, title)`. Add `beads.flaky_note(db, tid, cmd, tail)`, which creates or reuses the open `Flaky tests in the <db> gate` backlog ticket and appends date, ticket, command and a tail of at most 2000 characters (design Decision 4). Call both after a rerun pass, and log the flaky line.
  - Verify with flow tests:
    - Two tickets passing on rerun in one repo leave exactly one open flaky-tests ticket with both ticket ids in its notes.
    - A `gate_flaky` handler that raises is logged and the ticket still passes.
    - `orch backlog` deduplication behaves as before (its existing tests pass unchanged).
- [ ] 5.4 Document `gate_rerun` in `docs/extending.md`, with the recommended pytest value `ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none` and the trap of a bare `pytest --lf`. Document `gate_flaky` in the hook event list and the flaky-tests ticket in `docs/architecture.md`. Add a commented line to the template `orch.toml` and `changelog.d/+gate-efficiency-rerun.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 6. Reviewers get the gate result

- [ ] 6.1 Record the outcome of every attempt gate in the ticket's state as `last_gate` (command, commit, passed, rerun, or that none ran). In `kinds.process_review`, render it as `$GATE_RESULT` with the three wordings of design Decision 5. List the placeholder in `docs/extending.md`.
  - Verify with tests in `tests/test_prompts.py` and a flow test:
    - A rendered review prompt names the command, the short commit and "passed".
    - A ticket whose role has `run_tests = false` gets the no-gate wording.
    - A custom review prompt without `$GATE_RESULT` renders unchanged.
- [ ] 6.2 Replace the full-gate instruction in `src/beads_orch/prompts/reviewer.md` and add the same sentence to `security-review.md` (design Decision 5), keeping every first line. Add `changelog.d/+gate-efficiency-review-prompt.changed.md` for owners of custom review prompts.
  - Verify:
    - Neither rendered prompt asks for a full gate run, and both contain the gate result.
    - First lines are unchanged.
    - `tests/test_flow.py` passes unchanged with the fake agent.

## 7. This repo's agent instructions

- [ ] 7.1 Rewrite must-do 2 in `AGENTS.md` as in design Decision 6: in a dispatcher run, the `TEST:` line plus the linters; interactively, the full gate. Align `docs/agents/implementer.md` and `docs/agents/reviewer.md`.
  - Verify: `grep -n "pytest" AGENTS.md docs/agents/*.md` shows no instruction to run the full suite in a dispatcher run.

## 8. Integration

- [ ] 8.1 Add an end-to-end flow test in a temp workspace with the fakes. The repo sets `attempt_test_command`, `gate_rerun` and a fake gate that fails on its first call. One ticket has no `TEST:` line and requires approval; the main checkout is dirty at the first approve.
  - Verify:
    - The attempt gate runs `attempt_test_command` and passes on rerun.
    - The flaky-tests ticket exists.
    - The review prompt carries the gate result.
    - The first approve is held for the dirty checkout, and the second merges without a further gate run.
    - The full gate `ruff check . && ruff format --check . && pytest` is green.

## Workflow follow-up

- After release and reinstall, the user adds the following to `[repos.beads-orch]` in `orch.toml`, as in design Migration Plan step 2. `orch.toml` changes are not part of the change's commits.
  - `attempt_test_command = 'ruff check . && ruff format --check . && python -m pytest -q -m "not e2e"'`
  - `gate_rerun = 'ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none'`
- Close the candidates `beads-orch-1zt`, `beads-orch-74p` and `beads-orch-gz4` with a pointer to this change.
