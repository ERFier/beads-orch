# Design

## Context

Agents learn what they may do from the bundled prompts in `src/beads_orch/prompts/`, plus the repo's role notes (`role_notes_dir`, here `docs/agents/`). The role notes are shared by every tool of a role. orch has no per-tool or per-strategy prompt additions, so a rule meant for codex must go into the bundled prompt or into the role notes.

Three runs on 2026-10-21 and 2026-10-22 (see the proposal) failed for the same reason: the prompts left a gap, and the agent filled it the expensive way. Each rule below closes one of those gaps. The wording goes into the prompts as given here, so the tests can check for it.

Every bundled prompt stays neutral (`bundled-content`): no project, tool or command names of a particular repo. The repo-specific half of each rule (ruff, the known environmental failures) stays in `docs/agents/` and AGENTS.md.

## Decisions

### Decision 1: Implementers and testers run only their ticket's tests

In `worker.md`, the "Who does what" bullet "**You** run the command from the `TEST:` line yourself and fix failures until it passes." becomes:

> **You** run exactly the command from the `TEST:` line and fix failures until it passes. Do not run the whole test suite or the repo's full gate: the dispatcher runs its gate after you. If the ticket has no `TEST:` line, run no test suite, only the checks the ticket names.

In `tester.md`, step 3 "Run the `TEST:` command yourself. Keep tests deterministic and offline." becomes:

> Run exactly the `TEST:` command yourself, never the whole test suite or the repo's full gate: the dispatcher runs its gate after you. Keep tests deterministic and offline.

Rejected: a cheap `TEST:` line for every documents-only ticket in `planner.md`, the second idea of `beads-orch-bvnd`. `planner.md` deliberately gives documents-only tickets no `TEST:` line. orch then runs `attempt_test_command` or `test_command` as the attempt gate (`acceptance-gate`), and a repo that wants a cheaper attempt gate sets `attempt_test_command`. A fixed cheap line would contradict that rule. It would also need a repo-specific command in a neutral prompt. The gap is that the worker prompt does not say what to do without a `TEST:` line, and the new sentence closes it.

### Decision 2: Agents ask instead of changing their environment

`worker.md` and `tester.md` get one more line in "Run rules", directly after "Never install into or change packages, venvs or tools outside your worktree.":

> - If the ticket, a finding or the `TEST:` command needs a tool or package your environment lacks, ask the human (`$ORCH ask --blocks $TICKET --answerer human`) and stop. Installing packages, creating a virtual environment or downloading from a package index is never the way out.

The line extends the existing rule; it does not replace it. Both stay, so the shared run rules checked by `tests/unit/test_req_prompt_rules.py` stay byte-identical. The added line goes only into the two prompts of roles that change code or tests. Other roles do not run the repo's gate.

Rejected: putting the line into every prompt's "Run rules". The planner, ranker, answerer and architect roles run no gate and receive no findings, so the line would be noise there.

### Decision 3: Reviewers do not turn environment limits into findings

`reviewer.md` and `security-review.md` get, directly after their `$GATE_RESULT` paragraph:

> A limit of the agent environment (a missing tool or package, a test failure known to come from the environment) is not a defect of the change: name it in `notes`. If the ticket cannot be done without it, the fix of the finding is to ask the human (`$ORCH ask --answerer human`) and stop, never to install something or to use another environment.

`reviewer.md` is the prompt of both `review` and `review-opus` in this repo's `orch.toml`, so one edit covers both.

Rejected: letting the reviewer judge whether an install is acceptable. Installs reach the network and change state outside the worktree, which the run rules already forbid. A reviewer cannot grant an exception to them.

### Decision 4: Prompts first, no technical install guard yet

This change does not add `PIP_NO_INDEX`, `PIP_REQUIRE_VIRTUALENV` or a similar variable to the agent's environment (`agent-confinement`).

Rejected: such a guard now. The agent's `TEST:` command runs the repo's `gate_setup` in the agent's environment. That setup may legitimately install into a venv inside the worktree, and a guard would break it. A pip-only guard would also miss other installers. `beads-orch-4dnj` asks for a guard only "if prompts alone do not hold". Whether the prompts hold is checked after the release (Workflow follow-up).

### Decision 5: A claimed saving is a hypothesis until measured

`proposer.md` gets a new rule 6 under "Rules":

> 6. A saving the change claims (time, process starts, test count) is a hypothesis until measured. Either measure it and put the numbers into the proposal's Why, or word every requirement it touches, shared helpers included, as "where it saves; otherwise keep the current behaviour", with the measurement as the check of its task.

Rejected: limiting the rule to changes labelled test-debt or performance. The proposer does not see such a label reliably, and an unmeasured claim is just as wrong in any other change. The rule only applies where a saving is claimed, so it costs nothing elsewhere.

### Decision 6: A plan ticket names its fallback

`planner.md` gets, after the paragraph about `TEST:` below the ticket template:

> A ticket that keeps something fixed (an assertion, a rule, an interface) and also requires an improvement names the allowed fallback for when both cannot hold, for example "otherwise keep the current behaviour and record the numbers". A saving the spec claims but has not measured becomes a measuring step with that fallback, not a fixed constraint.

Rejected: forbidding fixed constraints together with a required improvement. Most such tickets are fine. Only the missing fallback forced the human questions in `beads-orch-5qhn.4`.

### Decision 7: The repo's notes and docs follow; no contract changes

- `docs/agents/implementer.md`: one line saying that a missing tool, a missing package or a known environmental test failure (for example the real `bd` that shadows the fake, `beads-orch-5ca`) is asked about, never installed around.
- `docs/agents/reviewer.md`: the reviewer counterpart of that line (notes, not a blocking finding).
- `docs/architecture.md`, "How often the full suite runs": one sentence saying that agents do not run the full suite; they run their ticket's `TEST:` line.

No first line changes, so `tests/fakes/agent` and `docs/extending.md` stay as they are. No placeholder is added: `$ORCH` and `$TICKET` already occur in every prompt that gets a rule using them. The test checks that both still render.

Rejected: a new `docs/agents/proposer.md` or `planner.md`. The planner reads `docs/agents/architect.md`, which already covers `TEST:` lines. The new rules are not repo-specific and belong in the bundled prompts.

## Invariants

The change edits prompt text, docs and one unit test file. It does not touch the following:
- pushing (orch never pushes);
- branch moves, which stay with `gitops.merge_into`;
- tags;
- hook behaviour (`hooks.emit` still catches everything);
- the result-file fields, `orch.toml` and the state.

The new rules make agents ask a human more often instead of reaching the network, which narrows what agents do.

## Risks

- **More human questions.** An agent that lacks a tool now asks instead of trying. That is the intended trade: one question is cheaper than a 3600 s timeout and a network access. The Workflow follow-up counts `--answerer human` questions about missing tools in the next changes.
- **An agent that ignores the prompt.** A prompt rule is not a guard. Decision 4 records when to add one.
