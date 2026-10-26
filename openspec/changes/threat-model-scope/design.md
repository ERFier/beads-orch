# Design

## Context

- **Who runs the security roles.**
  - The planner creates a `role:security-arch` ticket for new data flows, untrusted input, credentials, network, filesystem or configuration loading (`planner.md:15`). The user wants that to stay.
  - The architect's result may hold `new_mitigations`. `kinds._plan_mitigations` turns them into one "Plan security measures" ticket.
  - A security review's `new_threats` become one "Update threat model" ticket each (`kinds._file_new_threats`), with `role:security-arch` or `role:system-security-arch`.
  - orch reads no rating from either field. The text is free text.
- **Bundled prompts.**
  - `security-architect.md` lists four artefacts: DFD, STRIDE per element, `REQ-*` with security test cases, and the risk register. It says "keep IDs stable, mark removed items `obsolete`" and "Never accept a risk with score ≥ 12 yourself". It gives no scale and no scope.
  - `system-security-architect.md` rates likelihood and impact 1–5 with the same "score ≥ 12" rule.
  - `security-review.md` asks for `new_threats` whenever the DFD or the STRIDE model lacks something.
  - The fake agent recognises the roles by first line (`**security architect**`, `**system security architect**`, `**security reviewer**`). `tests/unit/test_req_prompt_rules.py` pins the first lines and the shared run rules byte for byte.
- **This repo's rules.** The interim section "Scope and risk acceptance (binding, interim rules of 2026-10-08)" of `docs/security/threat-model.md`, and the two role notes, carry the rules listed in the proposal's Why. Role notes reach only this repo's agents.
- **The REQ ids are test tags.**
  - `tests/conftest.py::req_ids` marks a test `test_req<n>…` with `req("REQ-<n>")`.
  - `pytest --req-report` prints one line per id.
  - Reviewers of `gate-debt` tickets keep every id covered (`docs/agents/reviewer.md`).
  - Changes since `question-triage` numbered their spec requirements as REQ ids in `tasks.md` without adding table rows (REQ-208 to REQ-230).
  - So an id must keep resolving after the consolidation, and test names must not change.
- **Deployment assumption.** README "Security assumptions": run the dispatcher in a container or VM with only the workspace mounted. `orch-remote` exists only as a word in ADR-0030; there is no remote deployment.

## Goals / Non-Goals

**Goals:**
- One scope, rating scale and acceptance rule, carried by the bundled prompts for every workspace.
- A security run whose result is "covered" or "accepted" is complete and creates no work.
- Agents accept only the low band. Every other acceptance is a recorded human decision.
- This repo's REQ table holds security requirements only, and every id stays resolvable.
- The register is rated under the new scope.

**Non-Goals:**
- Code changes in orch's handling of `new_threats` and `new_mitigations`.
- New `orch.toml` keys, result fields or Beads types.
- Splitting the threat-model file or rewriting the per-change STRIDE sections.
- New spec requirements for rows whose behaviour no spec states yet.

## Decisions

### 1. Scope by privilege, not by deployment; no profile key

The attacker list is the same for every deployment.

| Actor | Reaches orch through | In scope |
|---|---|---|
| A1 manipulated agent | result files, ticket text, memories, answers, commits in its worktree | yes |
| A2 author of project data | code, issues and data the agents read (prompt injection) | yes |
| A3 contributor | repository content that arrives through review | yes, as far as review lets it pass |
| A4 network peer | anything over the network (model APIs, ntfy, package indexes) | yes |
| A5 other local user without the operator's privileges | files and directories orch creates | yes, rated by the deployment |
| A6 local actor with the operator's privileges or higher (same user, administrator, root, malware) | `orch.toml`, the install, PATH, the working copy, the Beads database | **no** |

The deployment changes the likelihood, not the scope. A5 is rare (1) in the README's container or VM with only the workspace mounted, unlikely (2) on a single-user laptop, and possible (3) on a shared CI host. The repo's scope section names these examples.

A prompt-injected agent (A2 through A1) is in scope as agent output, as today. Agent confinement (`beads-orch-1ss`, closed) lowers the likelihood of an agent reaching outside its worktree, not the scope.

Rejected: a key such as `[security] profile = "laptop" | "ci" | "container"` passed to the prompts as a placeholder. The scope turns on privileges, which the key does not change. The key would only move likelihood examples into configuration, and every workspace would need it.

### 2. Likelihood and impact 1–4, decided as a pair

Levels, with the examples the prompts and this repo's scope section use:

- **Likelihood:**
  - 1 rare: needs several independent mistakes, or an actor the deployment excludes;
  - 2 unlikely: needs one unusual configuration or a deliberate, crafted input that review should catch;
  - 3 possible: an agent or project data can trigger it in normal use;
  - 4 likely: it has happened, or normal use triggers it.
- **Impact:**
  - 1 negligible: a log line or an extra event;
  - 2 minor: wasted runs or human time, a wrong status a human can fix, no wrong merge;
  - 3 serious: unreviewed code merged, a wrong branch move, secrets readable by an agent, work silently lost;
  - 4 severe: code execution outside the agent boundary, a push or tag, a base branch moved without approval, credentials leaked off the host.

The score `L×I` stays in the register for ordering only. The decision uses the pair: likelihood ≤ 2 **and** impact ≤ 2 is the acceptance band.

A register that already uses another scale (a system register with 1–5) keeps it until it is re-rated. The band still means both values ≤ 2.

Rejected:
- A score threshold (e.g. `L×I ≤ 4`). It would accept L1×I4, a severe risk.
- The 1–5 scale of `system-security-architect.md`. Its middle level invites "3" by default, and it differs from the repo scale.

### 3. Agents accept only the band; a human accepts the rest

- A security architect or system security architect accepts a risk itself only inside the band. It records treatment `Accepted (band)` with a one-line reason and adds nothing to `new_mitigations`.
- Outside the band it proposes the cheapest treatment that reaches the band: mitigate, transfer or avoid.
- When it wants to accept a risk outside the band, it asks the human once per run with `orch ask --answerer human`. The question lists every such R-id with its rating and reason, with options to accept all, or to name the ones to mitigate. Then it stops.
- After the answer, the row records `Accepted (human, <question id>)`.
- A risk accepted in a design that a human approved records `Accepted (human, ADR-<n>)`.

This replaces "never accept a risk with score ≥ 12 yourself" in both architect prompts. The work prompts already reserve security risk-acceptance questions for the human (`worker.md:30`).

Rejected:
- Agents accepting any score below 12. That is today's rule; it accepted L3×I3.
- `needs-human` on the ticket. It loses the question and its answer as a record.
- A decision ticket per risk. That repeats the chain this change removes.

### 4. Decisions live in the register row

- The register gets no new column. The treatment cell names who accepted (`band`, `human, <qid>` or `human, ADR-<n>`), and the residual cell keeps the reason.
- A change whose design accepts a risk says so in its ADR, as today.
- Out-of-scope and defect outcomes are treatments too:
  - `Out of scope (operator-privileged actor)`;
  - `Defect (<ticket id>)`, which points at the bug ticket or names the review finding.

Rejected:
- A Beads issue type `risk`. orch would need a new kind or type handling, and risks would move away from their ratings.
- ADR-only acceptance. The register is where reviewers look.

### 5. An assessment is the architect's output; REQs need a crossing

The security architect assesses the change against the model and records one of these outcomes:

- covered by REQ-x (case y);
- accepted risk, rated L/I;
- a new lettered case of an existing REQ;
- a new REQ.

A new REQ is allowed only for a new trust-boundary crossing or a new class of untrusted input, and the summary names that crossing.

Functional, UX, logging, configuration-validation and correctness rules are not security requirements. They belong in the OpenSpec specs of the change. `orch.toml` is operator-written, and its strict loading is a spec matter.

- **STRIDE granularity:** full STRIDE rows only for a DFD element or flow the change adds. Otherwise the architect writes an assessment entry: change, crossings touched, threats rated, REQs touched and outcome.

Rejected:
- A STRIDE section per change, the current habit. It produced most of the 1.36 MB.
- Dropping STRIDE. New elements still need a systematic check.

### 6. Reviews stop chains through the prompt, not through orch

`security-review.md` reports `new_threats` only for in-scope threats rated above the band, and writes the rating into the text (`… (L3/I2)`). Below the band, a threat goes into `notes` as accepted. A correctness or concurrency bug in the change is a finding (`changes_requested` from Medium), never a new threat. A risk that the change mitigates is not reported again unless the mitigation is clearly broken, and then the finding says exactly what is broken. The architect prompts say the same for their `new_mitigations`: only work a human would plausibly want for a risk outside the band.

`kinds._file_new_threats` and `kinds._plan_mitigations` stay unchanged.

Rejected:
- Result fields `likelihood`/`impact` with orch filtering by them. The result-file contract would grow, and the same agent would still choose the numbers.
- A human triage ticket before every `new_threats` entry. It moves the noise to the human.
- A cap per change. It cuts arbitrarily, not by risk.

### 7. The rules ship in the bundled prompts

The scope, scale, band, authority, assessment outcomes and review rules (Decisions 1–6, without this repo's examples) go into `security-architect.md`, `system-security-architect.md` and `security-review.md`. Each prompt says that the repo's own scope section, if present, adds its actors and examples.

`docs/agents/security-architect.md` and `security-reviewer.md` keep only this repo's specifics:
- the README visibility of the `TEST:` risk and the container or VM assumption;
- the reviewer checklist of `gitops.do_merge`, plugins and write locations;
- a pointer to the scope section.

First lines, the run rules and the result JSON shapes stay unchanged.

Rejected: rules in role notes only. Other workspaces would keep the endless-mitigation behaviour.

### 8. Consolidation by an index; ids and test names stay

`docs/security/threat-model.md` gets a "Requirement index" directly below the heading "Security requirements". It is one table with the columns `ID · class · where`.

| Class | Meaning |
|---|---|
| `security` | the row is in the table |
| `spec` | `<capability>`: `<requirement name>` |
| `merged` | into `REQ-x`, as case `(letter)` |
| `obsolete` | with a reason |

The audit applies these rules:

- **Non-security rows are replaced by index lines.** This covers rows whose behaviour a spec requirement already states: error messages, CLI, log or metrics output, doctor, routing, plan lifecycle, and strict config loading.
- **Duplicates and edge cases become lettered cases.** Their text becomes a case of the kept REQ (the lowest id of a duplicate group, unless another is clearly the general rule).
- **Superseded rows and correctness-only rows become `obsolete`.** This covers locks and races, e.g. REQ-7, 8, 9 and 191.
- **Kept rows lose their "Binds …" lists.** A capability reference replaces them (`— *capability*, ADR-n`).
- **Spec-only ids get index lines.** The ids REQ-208 to REQ-230 have no row today; their lines point at the spec requirement their change named.

No id is reused or renumbered, and no `test_req<n>` test is renamed or removed. A test tagged with a moved id keeps its tag, and its id resolves through the index.

A row whose behaviour no spec requirement states yet stays in the table. It gets the marker `(functional; kept until a spec holds it)`, and the audit summary lists these rows for a follow-up candidate.

Rejected:
- Renaming tests to new ids or to capability names: 1,616 functions, no gain in coverage.
- A second registry `docs/requirements.md`. There would be two places to look.
- Deleting ids. `--req-report` and gate-debt reviews would lose them.
- Writing new spec requirements in this change. They cannot be known before the audit.

### 9. Re-rating the register

Every `R-*` row gets a likelihood and an impact on the scale of Decision 2, and one treatment from Decision 4:

- `Accepted (band)`;
- `Accepted (human, <ref>)`;
- `Mitigate`;
- `Resolved`;
- `Out of scope (operator-privileged actor)`;
- `Defect (<ref>)`.

Rows in the old categories map as follows:

- An "Accepted (owner: maintainer)" row from a design that a human merged becomes `Accepted (human, ADR-<n>)`.
- An "Accepted (score < 12 …)" row outside the band goes into the task's one human question (Decision 3).
- R-3 (PATH hijack by the operator's environment) becomes out of scope.
- R-4, R-6 and R-7 become defects with their resolution.

Rows are not deleted, so links from STRIDE tables keep working.

Rejected: closing out-of-scope rows by deletion. The ids are referenced in STRIDE tables and ADRs.

### 10. No numeric REQ budget

The guard against growth is Decision 5 (a REQ needs a named crossing) plus the review of the security-arch ticket.

Rejected:
- A count or size budget per change, as a test or an `orch.toml` key. A count test was rejected for tests in ADR-0043, and a key adds configuration for one repo's habit.

### 11. A unit guard keeps ids resolvable

`tests/unit/test_req_index.py` reads `docs/security/threat-model.md` and the test sources as text, in process. It fails, naming the id, in three cases:
- an id from a `test_req<n>` name or a `req("REQ-n")` marker has neither a table row nor an index line;
- an index line of class `merged` names a REQ without a row;
- an index line of class `spec` names a capability without `openspec/specs/<capability>/spec.md`.

The guard checks text, not meaning. Whether a row is really a security requirement is for the review to judge.

Rejected: a check inside `--req-report`. That option is a report, not a gate (`test-harness`).

## Invariants

The change touches no code path of the loop. No push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. The first lines of the three prompts stay unchanged, so role recognition by the fake agent is unchanged. Agent output stays untrusted data. A rating written into a `new_threats` text is never parsed by orch.

## Risks / Trade-offs

- **An agent rates low to avoid work.** The security reviewer and the human reviewer of the security-arch ticket see every rating with its reason. The band is small: an agent can accept only L ≤ 2 and I ≤ 2.
- **Moving rows hides security content.** The guard keeps ids resolvable, the class is reviewed per task, and any doubtful row stays `security`.
- **The consolidation is large.**
  - It is split by id range (tasks 5.2 and 5.3, 6.1 and 6.2), so each ticket stays reviewable.
  - Merges across ranges go into the lower kept id, so 5.3 depends on 5.2.
  - The size target is a hypothesis, measured in 5.1 and at the end of 5.3.

## Measurements

Filled by task 5.1 (baseline) and at the end of tasks 5.3 and 6.2 (after):
- `pytest --collect-only -q --req-report` id lines;
- REQ rows and `R-*` rows;
- bytes of the file, the requirements section and the register;
- rows per index class.

Baseline (2026-10-26, a745fa9):
- `--req-report`: 234 id lines.
- Threat model: 224 REQ rows; 170 R-* rows.
- Bytes: file 1,367,239; requirements section 453,631; risk register 155,733.
- Requirement index: 23 `spec` rows.

After consolidation (2026-10-26, be8b5d2 with the change of task 5.3):
- `--req-report`: 234 id lines, the same ids as the baseline.
- Threat model: 99 REQ rows (39 of REQ-1..REQ-120, 60 of REQ-121..REQ-254); 170 R-* rows.
- Bytes: file 1,218,242; requirements section 304,634; risk register 155,733.
- Requirement index: 155 lines: 119 `spec`, 24 `merged`, 12 `obsolete` (REQ-1..REQ-120: 59, 18, 4; REQ-121..REQ-254: 60, 6, 8, including the never-assigned ids REQ-192..REQ-195, REQ-232 and REQ-233).
- Rows kept as functional: 2 (REQ-91, REQ-254).

Register after re-rating (2026-10-26, cb46f8f with the change of task 6.2):
- Threat model: 170 R-* rows (R-1..R-173; R-166..R-168 were never assigned), none deleted.
- Bytes: risk register 166,540.
- Rows per treatment over R-1..R-173: 74 `Accepted (band)`, 61 `Accepted (human, <ref>)` (ADRs and the questions `beads-orch-mz64.14` and `beads-orch-mz64.15`), 31 `Resolved`, 3 `Defect (<ref>)`, 1 `Out of scope (operator-privileged actor)`, 0 `Mitigate`.
