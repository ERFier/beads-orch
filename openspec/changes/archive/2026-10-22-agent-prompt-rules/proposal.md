# Proposal

## Why

- **An implementer ran the whole suite on a docs ticket (`beads-orch-bvnd`).** On 2026-10-21 codex-luna (gpt-6-luna) worked on the docs ticket `beads-orch-wcsz.23` for about 38 minutes. It finished the docs edits early. It spent the rest of the run on the whole pytest suite, run serially without xdist; its log reports "5,053 passed, 5 failures". An earlier attempt on the same ticket took 25 minutes the same way. AGENTS.md (must-do 2) and `docs/agents/implementer.md` say that in a dispatcher run the agent runs only the ticket's `TEST:` line and ruff, and orch runs the full suite. The bundled `worker.md` only says "run the command from the `TEST:` line yourself". It says nothing about running the whole suite, or about what to run when a ticket has no `TEST:` line, and `planner.md` gives documents-only tickets no `TEST:` line.
- **A reviewer demanded a different environment, and the next attempt installed one (`beads-orch-4dnj`).** On 2026-10-22, in the change `short-commands-test-debt`, the codex review `beads-orch-5qhn.16` of `beads-orch-5qhn.6` made a blocking finding. The gate runs had used no pytest-xdist and showed the two known environmental failures (real `bd` in `/usr/local/bin`, `beads-orch-5ca`). Its fix demanded "an environment with pytest-xdist and offline fake-bd resolution", with "report the task blocked" only as a fallback. The next attempt (claude-sonnet) did three things:
  - it ran `pip install --target /tmp/xd-site pytest-xdist`;
  - it created `/tmp/gate-venv` and installed pytest-xdist, ruff, distlib and towncrier from PyPI;
  - it ran both gates as `nohup` background jobs and polled them with `sleep`.

  That broke two run rules ("Never install into or change packages, venvs or tools outside your worktree", "Run tests and the gate in the foreground") and reached the network. The attempt hit the 3600 s agent timeout. The review prompts do not say that a limit of the agent environment is not a defect of the change. The implementer prompts do not say what to do when a finding needs a tool the environment lacks.
- **A claimed saving became a requirement without being measured (`beads-orch-a3mn`).** Also on 2026-10-22, in `short-commands-test-debt` (proposal `beads-orch-m5tx`, plan `beads-orch-pcil`), the design claimed that dropping the merge pass in `Workspace.cycle` saves `orch` starts, without measuring it. The claim became a `test-harness` requirement ("always follows this rule"). The plan then put it into `beads-orch-5qhn.4` as fixed constraints: no stop-rule change, no assertion change, and the start count must fall. The claim was false. Every stop rule that kept the tests green raised the start count (11 → 13, 14 → 16). The ticket needed four human questions (`5qhn.9`, `.11`, `.13`, `.14`) before the premise was dropped. `proposer.md` and `planner.md` say nothing about unmeasured savings or about a fallback when fixed constraints and a required improvement cannot both hold.

Candidates: beads-orch-bvnd, beads-orch-4dnj, beads-orch-a3mn

This change takes the candidates `beads-orch-bvnd` (agents run only their ticket's tests), `beads-orch-4dnj` (environment limits are not findings; agents ask instead of installing) and `beads-orch-a3mn` (measure a claimed saving before it becomes a requirement).

Out of scope:
- A technical guard against installs in agent runs, such as `PIP_NO_INDEX` or `PIP_REQUIRE_VIRTUALENV` in the agent's environment (`beads-orch-4dnj` says "if prompts alone do not hold"; see design Decision 4).
- Giving agents read-only access to orch's gate interpreter, and letting orch measure test-debt changes itself (`beads-orch-5fqb`).
- The real `bd` that shadows the fake in two tests (`beads-orch-5ca`).
- An explicit cheap `TEST:` line for documents-only tickets (the second idea of `beads-orch-bvnd`; see design Decision 2).
- Rule changes in `system-planner.md`, `replanner.md`, `architect.md` and the other prompts not named below.

## What Changes

- **`worker.md` and `tester.md` limit the agent to its ticket's tests.** The agent runs exactly the `TEST:` command, never the whole suite or the repo's full gate, because the dispatcher runs its gate afterwards. A ticket without a `TEST:` line gets no test suite run, only the checks the ticket names.
- **`worker.md` and `tester.md` tell the agent to ask instead of changing its environment.** When the ticket, a finding or the `TEST:` command needs a tool or package the environment lacks, the agent asks the human and stops. Installing packages, creating a virtual environment or downloading from a package index is never the way out.
- **`reviewer.md` and `security-review.md` do not turn environment limits into findings.** A missing tool or package, or a test failure that is known to come from the environment, goes into `notes`. When the ticket cannot be done without it, the fix of the finding is "ask the human and stop", never "install" or "use another environment". `reviewer.md` serves the roles `review` and `review-opus`.
- **`proposer.md` treats a claimed saving as a hypothesis.** A saving the change claims (time, process starts, test count) is either measured, with the numbers in the proposal's Why, or worded wherever it applies, shared helpers included, as "where it saves; otherwise keep the current behaviour", with the measurement as the check.
- **`planner.md` makes a ticket name its fallback.** A ticket that keeps something fixed and also requires an improvement names the allowed fallback for when both cannot hold. An unmeasured saving becomes a measuring step with that fallback, not a fixed constraint.
- **The repo's own notes and docs follow.** `docs/agents/implementer.md` and `docs/agents/reviewer.md` carry the environment rule. `docs/architecture.md` ("How often the full suite runs") says that agents do not run the full suite.

Every first line and every spec-input heading stays unchanged, so the fake agent recognises every prompt as before. No new `orch.toml` key, state field, CLI command, result field, hook event, kind or module. Not BREAKING. A `changed` changelog fragment, because the bundled prompts ship to every workspace.

## Capabilities

### New Capabilities

- `agent-prompt-rules`: the run-scope, environment and planning rules the bundled prompts give to implementers, testers, reviewers, proposers and planners.

### Modified Capabilities

(none)

## Impact

- **Bundled prompts:** `src/beads_orch/prompts/worker.md`, `tester.md`, `reviewer.md`, `security-review.md`, `proposer.md`, `planner.md`.
- **Tests:** `tests/unit/test_prompts.py` (rendered prompts carry the rules; first lines unchanged).
- **Docs:** ADR-0032 and its line in `docs/decisions.md`; `docs/agents/implementer.md`, `docs/agents/reviewer.md`, `docs/architecture.md`; a changelog fragment.
- **Invariants:** unchanged. No code under `src/beads_orch` other than prompt text changes. Nothing is pushed, no branch moves, and hooks are untouched. Tests stay offline.
