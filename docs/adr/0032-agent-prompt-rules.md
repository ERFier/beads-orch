# ADR-0032: Agent prompt rules for test scope, environment limits and claimed savings

Status: Accepted · Date: 2026-10-22 · Builds on ADR-0007 (agent confinement, scrubbed environment, `orch-agent`), ADR-0013 (gate stages, `$GATE_RESULT`), ADR-0017 (result path in the prompt), ADR-0028 (gate scope, how often the full suite runs), ADR-0029 (test rules in the prompts; format) and ADR-0031 (the test debt of `short-commands`, where the unmeasured saving of `beads-orch-a3mn` happened) · Amended by ADR-0037 (Decisions 2 and 3: environment questions go to `--answerer opus`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0037](0037-question-triage.md) (D2, D3): missing-tool and environment-limit questions go to --answerer opus, not the human; [ADR-0071](0071-gate-setup-placeholder.md) (D1): worker runs the TEST: command after the repo's $GATE_SETUP, like the gate.

## Context

Agents learn what they may do from the bundled prompts in `src/beads_orch/prompts/`, plus the repo's role notes (`role_notes_dir`, here `docs/agents/`). The role notes are shared by every tool of a role, and orch has no per-tool or per-strategy prompt additions, so a rule meant for one tool must go into the bundled prompt or into the role notes. Three runs on 2026-10-21 and 2026-10-22 failed for the same reason: the prompts left a gap, and the agent filled it the expensive way (`openspec/changes/agent-prompt-rules/proposal.md`, "Why"):

- **An implementer ran the whole suite on a docs ticket (`beads-orch-bvnd`).** On 2026-10-21 codex-luna (gpt-6-luna) worked on the docs ticket `beads-orch-wcsz.23` for about 38 minutes. It finished the docs edits early and spent the rest of the run on the whole pytest suite, run serially without xdist; its log reports "5,053 passed, 5 failures". An earlier attempt on the same ticket took 25 minutes the same way. AGENTS.md (must-do 2) and `docs/agents/implementer.md` say that in a dispatcher run the agent runs only the ticket's `TEST:` line and ruff, and orch runs the full suite. The bundled `worker.md` only says "run the command from the `TEST:` line yourself". It says nothing about running the whole suite, or about what to run when a ticket has no `TEST:` line, and `planner.md` gives documents-only tickets no `TEST:` line.
- **A reviewer demanded a different environment, and the next attempt installed one (`beads-orch-4dnj`).** On 2026-10-22, in the change `short-commands-test-debt`, the codex review `beads-orch-5qhn.16` of `beads-orch-5qhn.6` made a blocking finding. The gate runs had used no pytest-xdist and showed the two known environmental failures (real `bd` in `/usr/local/bin`, `beads-orch-5ca`). Its fix demanded "an environment with pytest-xdist and offline fake-bd resolution", with "report the task blocked" only as a fallback. The next attempt (claude-sonnet) ran `pip install --target /tmp/xd-site pytest-xdist`, created `/tmp/gate-venv` and installed pytest-xdist, ruff, distlib and towncrier from PyPI, and ran both gates as `nohup` background jobs polled with `sleep`. That broke two run rules ("Never install into or change packages, venvs or tools outside your worktree", "Run tests and the gate in the foreground") and reached the network. The attempt hit the 3600 s agent timeout. The review prompts do not say that a limit of the agent environment is not a defect of the change; the implementer prompts do not say what to do when a finding needs a tool the environment lacks.
- **A claimed saving became a requirement without being measured (`beads-orch-a3mn`).** Also on 2026-10-22, in `short-commands-test-debt` (proposal `beads-orch-m5tx`, plan `beads-orch-pcil`, ADR-0031), the design claimed that dropping the merge pass in `Workspace.cycle` saves `orch` starts, without measuring it. The claim became a `test-harness` requirement ("always follows this rule"). The plan then put it into `beads-orch-5qhn.4` as fixed constraints: no stop-rule change, no assertion change, and the start count must fall. The claim was false: every stop rule that kept the tests green raised the start count (11 → 13, 14 → 16). The ticket needed four human questions (`5qhn.9`, `.11`, `.13`, `.14`) before the premise was dropped. `proposer.md` and `planner.md` say nothing about unmeasured savings or about a fallback when fixed constraints and a required improvement cannot both hold.

Facts this ADR fits (develop at 87e611a):

- **Prompts.** `worker.md:5` is the "Who does what" bullet "**You** run the command from the `TEST:` line yourself and fix failures until it passes."; `tester.md:9` is step 3 "Run the `TEST:` command yourself. Keep tests deterministic and offline."; the line "Never install into or change packages, venvs or tools outside your worktree." is the last run rule of every prompt (`worker.md:59`, `tester.md:44`, …). `reviewer.md:13` and `security-review.md:14` are the `$GATE_RESULT` paragraphs ("… Do not run the full suite again. …"). `proposer.md` has rules 1–5 under "## Rules"; `planner.md:55` is the `TEST:` paragraph below the ticket template.
- **Placeholders.** `$ORCH` already occurs in `worker.md`, `tester.md`, `reviewer.md` and `security-review.md`, and `$TICKET` in `worker.md` and `tester.md`. `$ORCH` renders as `orch-agent` (ADR-0007).
- **Tests that pin the prompts.** `tests/fakes/agent` recognises each role only by the prompt's first line, and spec input by the headings `## Spec Kit input`, `## OpenSpec input` and `## Changes since the last plan`. `tests/unit/test_req_prompt_rules.py` checks the first lines and the shared run rules byte for byte; `tests/unit/test_prompts.py` holds the per-prompt wording tests and the bundled-content guard (no project, tool or command names of a particular repo in a bundled prompt).
- **Roles.** `reviewer.md` is the prompt of both `review` and `review-opus` in this repo's `orch.toml`, so one edit covers both.
- **Threat model.** Threats 3, 16 and 32 of `docs/security/threat-model.md` cite the prompt run rule "never install outside the worktree" as **REQ-25**. Decision 2 extends that run rule.

This ADR records Decisions 1–7 of `openspec/changes/agent-prompt-rules/design.md`, their rejected alternatives, its invariants and its risks (delta spec `specs/agent-prompt-rules`, ADDED). It takes the candidates `beads-orch-bvnd` (agents run only their ticket's tests), `beads-orch-4dnj` (environment limits are not findings; agents ask instead of installing) and `beads-orch-a3mn` (measure a claimed saving before it becomes a requirement).

**Contract changes:** only the wording of the bundled `worker.md`, `tester.md`, `reviewer.md`, `security-review.md`, `proposer.md` and `planner.md`. Every prompt's first line and every spec-input heading stays unchanged, so `tests/fakes/agent` and `docs/extending.md` stay as they are. No new `orch.toml` key, state field, CLI command, result-file field, hook event, kind, prompt placeholder or module. One `changed` changelog fragment ships, because the bundled prompts reach every workspace. Not BREAKING.

## Decision

Only prompt text, docs and tests change; no code under `src/beads_orch` other than the six bundled prompts. The wording below goes into the prompts exactly as given, so the tests can check for it. Every bundled prompt stays neutral: the repo-specific half of each rule (ruff, the known environmental failures) stays in `docs/agents/` and AGENTS.md.

### 1. Implementers and testers run only their ticket's tests (design Decision 1)

In **`worker.md`**, the "Who does what" bullet "**You** run the command from the `TEST:` line yourself and fix failures until it passes." becomes exactly:

```text
- **You** run exactly the command from the `TEST:` line and fix failures until it passes. Do not run the whole test suite or the repo's full gate: the dispatcher runs its gate after you. If the ticket has no `TEST:` line, run no test suite, only the checks the ticket names.
```

In **`tester.md`**, step 3 "Run the `TEST:` command yourself. Keep tests deterministic and offline." becomes exactly:

```text
3. Run exactly the `TEST:` command yourself, never the whole test suite or the repo's full gate: the dispatcher runs its gate after you. Keep tests deterministic and offline.
```

**Rejected:** a cheap `TEST:` line for every documents-only ticket in `planner.md`, the second idea of `beads-orch-bvnd`. `planner.md` deliberately gives documents-only tickets no `TEST:` line. orch then runs `attempt_test_command` or `test_command` as the attempt gate (`acceptance-gate`), and a repo that wants a cheaper attempt gate sets `attempt_test_command`. A fixed cheap line would contradict that rule and would need a repo-specific command in a neutral prompt. The gap is that the worker prompt does not say what to do without a `TEST:` line, and the new sentence closes it.

### 2. Agents ask instead of changing their environment (design Decision 2)

**`worker.md`** and **`tester.md`** get one more line in "Run rules", directly after "Never install into or change packages, venvs or tools outside your worktree.":

```text
- If the ticket, a finding or the `TEST:` command needs a tool or package your environment lacks, ask the human (`$ORCH ask --blocks $TICKET --answerer human`) and stop. Installing packages, creating a virtual environment or downloading from a package index is never the way out.
```

The line extends the existing rule; it does not replace it. Both stay, so the shared run rules checked by `tests/unit/test_req_prompt_rules.py` stay byte-identical. The added line goes only into the two prompts of roles that change code or tests; other roles do not run the repo's gate. Rendered for ticket `x-1`, the command reads `orch-agent ask --blocks x-1 --answerer human`.

This line extends the prompt run rule that the threat model cites as **REQ-25** (threats 3, 16 and 32). It adds no REQ and changes no threat; `docs/security/` is not edited.

**Rejected:** putting the line into every prompt's "Run rules". The planner, ranker, answerer and architect roles run no gate and receive no findings, so the line would be noise there.

### 3. Reviewers do not turn environment limits into findings (design Decision 3)

**`reviewer.md`** and **`security-review.md`** get, directly after their `$GATE_RESULT` paragraph, as a paragraph of its own:

```text
A limit of the agent environment (a missing tool or package, a test failure known to come from the environment) is not a defect of the change: name it in `notes`. If the ticket cannot be done without it, the fix of the finding is to ask the human (`$ORCH ask --answerer human`) and stop, never to install something or to use another environment.
```

`reviewer.md` is the prompt of both `review` and `review-opus` in this repo's `orch.toml`, so one edit covers both.

**Rejected:** letting the reviewer judge whether an install is acceptable. Installs reach the network and change state outside the worktree, which the run rules already forbid. A reviewer cannot grant an exception to them.

### 4. Prompts first, no technical install guard yet (design Decision 4)

This change does not add `PIP_NO_INDEX`, `PIP_REQUIRE_VIRTUALENV` or a similar variable to the agent's environment (`agent-confinement`, ADR-0007).

**Rejected:** such a guard now. The agent's `TEST:` command runs the repo's `gate_setup` in the agent's environment. That setup may legitimately install into a venv inside the worktree, and a guard would break it. A pip-only guard would also miss other installers. `beads-orch-4dnj` asks for a guard only "if prompts alone do not hold". Whether the prompts hold is checked after the release (the change's Workflow follow-up); a run that installs, creates a venv or polls background jobs files a candidate for the guard.

### 5. A claimed saving is a hypothesis until measured (design Decision 5)

**`proposer.md`** gets a new rule 6 under "## Rules", after rule 5:

```text
6. A saving the change claims (time, process starts, test count) is a hypothesis until measured. Either measure it and put the numbers into the proposal's Why, or word every requirement it touches, shared helpers included, as "where it saves; otherwise keep the current behaviour", with the measurement as the check of its task.
```

**Rejected:** limiting the rule to changes labelled test-debt or performance. The proposer does not see such a label reliably, and an unmeasured claim is just as wrong in any other change. The rule only applies where a saving is claimed, so it costs nothing elsewhere.

### 6. A plan ticket names its fallback (design Decision 6)

**`planner.md`** gets, as a paragraph of its own after the `TEST:` paragraph below the ticket template:

```text
A ticket that keeps something fixed (an assertion, a rule, an interface) and also requires an improvement names the allowed fallback for when both cannot hold, for example "otherwise keep the current behaviour and record the numbers". A saving the spec claims but has not measured becomes a measuring step with that fallback, not a fixed constraint.
```

**Rejected:** forbidding fixed constraints together with a required improvement. Most such tickets are fine; only the missing fallback forced the human questions in `beads-orch-5qhn.4`.

### 7. The repo's notes and docs follow; no contract changes (design Decision 7)

- **`docs/agents/implementer.md`:** one line saying that a missing tool, a missing package or a known environmental test failure (for example the real `bd` that shadows the fake, `beads-orch-5ca`) is asked about, never installed around.
- **`docs/agents/reviewer.md`:** the reviewer counterpart of that line (notes, not a blocking finding).
- **`docs/architecture.md`**, "How often the full suite runs": one sentence saying that agents do not run the full suite; they run their ticket's `TEST:` line.

No first line changes, so `tests/fakes/agent` and `docs/extending.md` stay as they are. No placeholder is added: `$ORCH` and `$TICKET` already occur in every prompt that gets a rule using them, and the test checks that both still render.

**Rejected:** a new `docs/agents/proposer.md` or `docs/agents/planner.md`. The planner reads `docs/agents/architect.md`, which already covers `TEST:` lines. The new rules are not repo-specific and belong in the bundled prompts.

### Invariants (design "Invariants")

The change edits prompt text, docs and one unit test file. It does not touch:

- pushing (orch never pushes);
- branch moves, which stay with `gitops.merge_into`;
- tags;
- hook behaviour (`hooks.emit` still catches everything);
- the result-file fields, `orch.toml` and the state.

Tests stay offline with the fakes in `tests/fakes/`, which do not change. The new rules make agents ask a human more often instead of reaching the network, which narrows what agents do.

### Non-goals

- A technical guard against installs in agent runs, such as `PIP_NO_INDEX` or `PIP_REQUIRE_VIRTUALENV` (Decision 4).
- Giving agents read-only access to orch's gate interpreter, and letting orch measure test-debt changes itself (`beads-orch-5fqb`).
- The real `bd` that shadows the fake in two tests (`beads-orch-5ca`).
- An explicit cheap `TEST:` line for documents-only tickets (Decision 1).
- Rule changes in `system-planner.md`, `replanner.md`, `architect.md` and the other bundled prompts not named above.

## Consequences and risks

- **More human questions.** An agent that lacks a tool now asks instead of trying. That is the intended trade: one question is cheaper than a 3600 s timeout and a network access. The Workflow follow-up counts `--answerer human` questions about missing tools in the next changes.
- **An agent that ignores the prompt.** A prompt rule is not a guard. Decision 4 records when to add one.
- **Shorter agent runs on documents-only tickets.** An implementer without a `TEST:` line runs no suite; the attempt gate and the merge gate still run the configured commands (ADR-0028), so nothing reaches a base branch with less testing. The follow-up compares run times with the 38 and 25 minutes of `beads-orch-wcsz.23`.
- **Proposals and plans carry measurements or fallbacks.** A proposer that claims a saving either measures it or writes the "otherwise keep the current behaviour" wording; a planner names a fallback. This adds a few lines to such proposals and tickets and removes the class of human questions seen in `beads-orch-5qhn.4`.
- **Every workspace gets the new wording** with the next release, because the prompts are bundled. A workspace that copied a prompt into its `[workspace] prompts_dir` keeps that copy and does not get the new wording for it.
- **Security:** Decision 2 extends the prompt run rule cited as REQ-25; Decision 3 removes the path by which a review finding pushed an agent to install from the network. No subprocess, git operation, agent-output parsing, gate or plugin loading changes. No REQ is added and the threat model is not edited.
- **No new runtime dependency** (ADR-0004).

## Implementation guidance

Tasks are in `openspec/changes/agent-prompt-rules/tasks.md`. Files per task:

| File | Change (task) |
|---|---|
| `docs/adr/0032-agent-prompt-rules.md`, `docs/decisions.md` | this ADR and its line (1.1) |
| `src/beads_orch/prompts/worker.md` | the "Who does what" `TEST:` bullet of Decision 1; the Decision 2 line after the last run rule (2.1) |
| `src/beads_orch/prompts/tester.md` | step 3 of Decision 1; the Decision 2 line at the same place (2.2) |
| `src/beads_orch/prompts/reviewer.md`, `security-review.md` | the Decision 3 paragraph after the `$GATE_RESULT` paragraph (3.1) |
| `src/beads_orch/prompts/proposer.md` | rule 6 of Decision 5 (4.1) |
| `src/beads_orch/prompts/planner.md` | the Decision 6 paragraph after the `TEST:` paragraph (4.2) |
| `tests/unit/test_prompts.py` | the wording tests below (2.1–4.2) |
| `docs/agents/implementer.md`, `docs/agents/reviewer.md`, `docs/architecture.md` | one line or sentence each (5.1) |
| `changelog.d/+<ticket>.changed.md` | one `changed` fragment (5.2) |
| `tests/fakes/*`, `docs/extending.md`, `docs/security/*`, templates, other prompts, `src/beads_orch/*.py` | no change |

**Proving tests** (all in `tests/unit/test_prompts.py`, rendering each prompt for ticket `x-1`):

- `worker.md` and `tester.md` (parametrized) contain the Decision 1 sentences and the Decision 2 line with `orch-agent ask --blocks x-1 --answerer human`; no other bundled prompt contains the Decision 2 line.
- `reviewer.md` and `security-review.md` (parametrized) contain the Decision 3 paragraph after "Do not run the full suite again", with `notes` and `orch-agent ask --answerer human`.
- `proposer.md` contains rule 6 with "where it saves; otherwise keep the current behaviour"; `planner.md` contains both Decision 6 sentences below the ticket template.
- Unchanged and still passing: `tests/unit/test_req_prompt_rules.py` (first lines, shared run rules), `tests/unit/test_proposer_prompt.py`, `test_first_lines_and_spec_headings_are_unchanged`, `test_req183_d_first_line_is_the_one_the_fake_agent_matches`, the bundled-content guard, and the e2e flows with the fake agent (every role still recognised).

## Migration

1. **Every workspace:** nothing to migrate. No `orch.toml` key, state field, result-file field, command, event, kind, placeholder or module changes. Workspaces using the bundled prompts get the new wording with the release; the `changed` fragment tells them.
2. **This repo:** no `orch.toml` change. Close the candidates `beads-orch-bvnd`, `beads-orch-4dnj` and `beads-orch-a3mn` when the change is merged, and run the Workflow follow-up of `tasks.md` (agent run times of documents-only tickets, install attempts, missing-tool questions, measured savings and named fallbacks in the next changes).
3. Not BREAKING for `orch.toml` or result files.
