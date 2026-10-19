# Tasks

## 1. Decision record and rules

- [ ] 1.1 Write `docs/adr/0026-change-pipeline.md` with design Decisions 1–7 and the rejected alternative (all steps as tickets); add its line to `docs/decisions.md`; narrow the AGENTS.md non-negotiable on branch moves to name the release step's release-branch merge and new-tag creation (still never push, never move a tag). Verify: the ADR follows ADR-0025's format; AGENTS.md still says the dispatcher never pushes.

## 2. Config and state

- [ ] 2.1 Validate `[repos.<db>.pipeline]` (`steps`, `commands`, `release_branch`, `version_command`) and `[candidates] autonomy = 3` only with a pipeline; templates get a commented minimal pipeline.
  - Verify with tests in `tests/unit`: unknown step, `command:` without command, unknown placeholder, level 3 without pipeline are rejected with the key named; absent section loads.
- [ ] 2.2 Add `s["pipeline"]` and the step registry with built-in registration and exception wrapping (Decisions 1, 2).
  - Verify: unit tests for start condition, one step per tick, wait/done/fail transitions, a raising step held.

## 3. Steps

- [ ] 3.1 `close-candidates`, `human:<name>`, holds and `resume`/`skip` (Decision 3).
  - Verify: e2e tests on the fixture workspace: a merged change closes its candidates; a human step waits until its ticket is closed; a failing step creates one held pipeline ticket and other tickets keep running.
- [ ] 3.2 `command:<name>` (Decision 4).
  - Verify: integration tests: placeholders filled from orch values only; a candidate title with `$(…)` never reaches the command; non-zero exit holds; the run is journaled.
- [ ] 3.3 `release` (Decision 5), including the `movable` extension for the release branch.
  - Verify: integration tests on temporary repos with towncrier fragments: version from fragment types; `main` and `develop` moved only through `merge_into`; tag created; existing tag holds the pipeline and stays unchanged; no push (no remote configured, and the test asserts no `push` call).
- [ ] 3.4 `restart-self` (Decision 6) and the install check exception for the pipeline's own install.
  - Verify: an e2e test where `restart-self` re-executes a fake orch entry point when idle and the next step runs after the restart; with a running ticket it waits.
- [ ] 3.5 `propose`, `approve-proposal`, `plan` with the bundled `proposer.md` (first line recognised by the fake agent) and batch selection (Decision 7; spec "Which batch comes next").
  - Verify: e2e tests with the fake agent: `orch pipeline start b` proposes batch `b`; level 3 takes the top batch; with `approve-proposal` no plan exists before `orch approve`; the plan ticket is noted on the candidates.

## 4. Command line and docs

- [ ] 4.1 `orch pipeline` with `start`, `pause`, `resume`, `skip`; refused inside an agent run.
  - Verify: integration tests on prepared state; the refusal test uses `ORCH_AGENT_CONFIG` like the existing refusal tests.
- [ ] 4.2 README, `docs/architecture.md`, `docs/extending.md` (step kinds, plugins), `CONTRIBUTING.md` (releases through the pipeline); `changelog.d/+change-pipeline.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 5. Integration

- [ ] 5.1 Run the merge gate command and `openspec validate change-pipeline --strict`.
  - Verify: both pass on the integration branch.

## Workflow follow-up

- After archive, close `beads-orch-m62`; file a candidate for deploy/review-environment steps (`deploy:<name>`, `review:<name>`, `undeploy:<name>`) from m62's notes.
- Configure this repo's pipeline (`close-candidates`, `release`, `command:install`, `restart-self`, `propose`, `approve-proposal`, `plan`; `install = "pipx install --force 'beads-orch @ git+file://{repo}@{tag}'"`) and let it run the role-routing batch as its first test (user request of 2026-10-19).
