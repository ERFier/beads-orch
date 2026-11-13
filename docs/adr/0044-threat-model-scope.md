# ADR-0044: One threat-model scope, a 1–4 rating and a small acceptance band, carried by the bundled security prompts

Status: Accepted · Date: 2026-10-26 · Candidate `beads-orch-bc2` · Builds on the interim rules of 2026-10-08 in `docs/security/threat-model.md` ("Scope and risk acceptance (binding, interim rules of 2026-10-08)"), ADR-0032 (agent prompt rules), ADR-0036 (complete reviews, `security-review.md`), ADR-0043 (a test that counts tests was rejected; Decision 10) and ADR-0030 (`orch-remote` is only a word there; Decision 1) · Amended by ADR-0069 (the model in four files)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0069](0069-threat-model-docs.md) (D8, D11): model split into four files; index in security-requirements.md; [ADR-0084](0084-threat-tickets-to-change.md) (D6): security review marks pre-existing threats; change threats filed in the change; [ADR-0165](0165-change-security-review.md) (D6): inside integration changes one change-level security review replaces per-ticket ones.

## Context

**Small risks started chains of work.** Security reviews of the loop-safeguards lock code started three threat-model updates (`beads-orch-8mn`, `beads-orch-pbw`, `beads-orch-6xn`), three planning tickets and the epic `beads-orch-xgb` for a same-host stale-lock race in a local single-user tool (candidate `beads-orch-bc2`, user input 2026-10-08). All of them are closed now. Up to 2026-10-26, orch filed 9 "Update threat model" tickets from `new_threats`, 16 "Plan security measures" tickets from `new_mitigations`, and 39 tickets with `role:security-arch` in this repo.

**The scope rules are interim and live only in this repo.** On 2026-10-08 the user merged these rules into `docs/security/threat-model.md`, `docs/agents/security-architect.md` and `docs/agents/security-reviewer.md`: no threats from a local actor with the operator's privileges; likelihood and impact 1–4; likelihood ≤ 2 and impact ≤ 2 is accepted without new work; correctness bugs are defects, not threats. The bundled prompts that every workspace gets do not contain them:

- `security-architect.md` lists four artefacts (DFD, STRIDE per element, `REQ-*` with security test cases, risk register), asks for security requirements on every run, says "keep IDs stable, mark removed items `obsolete`" (so nothing is ever merged) and "Never accept a risk with score ≥ 12 yourself". It gives no scale and no scope.
- `system-security-architect.md` rates "likelihood 1–5 · impact 1–5" with the same "score ≥ 12" rule, so an agent accepts any score below 12 (e.g. L3×I3).
- `security-review.md` asks for `new_threats` whenever the DFD or the STRIDE model lacks something.

orch itself reads no rating: `kinds._plan_mitigations` turns an architect's `new_mitigations` into one "Plan security measures" ticket, and `kinds._file_new_threats` turns each `new_threats` entry of a security review into one "Update threat model" ticket (`role:security-arch` or `role:system-security-arch`). Both fields are free text.

**The requirement table grew into a test registry.** Measured on `develop` at `ac5941b`, 2026-10-26: `docs/security/threat-model.md` is 1,360,914 bytes; its "Security requirements" section is 451,291 bytes with 224 `REQ-*` rows (ids up to REQ-254); its risk register is 155,770 bytes with 170 `R-*` rows (ids up to R-165). `tests/` holds 1,616 `test_req<n>` functions over 231 distinct ids. 23 of these ids have no row (REQ-208 to REQ-230, spec requirements of later changes numbered in their `tasks.md`); 17 rows have no test named after them (REQ-1, 2, 3, 5–9, 23, 54, 63, 84, 92, 151, 152, 159, 169). The REQ ids are test tags: `tests/conftest.py::req_ids` marks a test `test_req<n>…` with `req("REQ-<n>")`, `pytest --req-report` prints one line per id, and reviewers of `gate-debt` tickets keep every id covered (`docs/agents/reviewer.md`). So every id must keep resolving and no test name may change.

The candidate cites a read-only audit of REQ-1 to REQ-191, judged from row titles: about 83 rows are security requirements, 67 are real but not security, 25 are duplicates (e.g. REQ-110/116/134/147/173/181/190, "agent text reaches the terminal only cleaned and on one line"), 10 are edge cases of another REQ, and 6 are superseded or out of scope (REQ-7, 8, 9 and 191 are locks or races). The target of roughly 80–85 security requirements is a hypothesis; the change measures the real counts before and after (design "Measurements").

**The register mixes old and new scope.** Under the interim rules 73 rows are "Accepted (L ≤ 2, I ≤ 2)" and 27 "Accepted (owner: maintainer)"; 7 rows are "Accepted (score < 12 …)", accepted by an agent under the old rule. R-3 (PATH hijack) is a local-actor threat; R-4, R-6 and R-7 are concurrency defects.

**Deployment assumption.** README "Security assumptions": run the dispatcher in a container or VM with only the workspace mounted. `orch-remote` exists only as a word in ADR-0030; there is no remote deployment.

Fewer threat-model tickets per change and a smaller model are expected effects, not measured ones; no requirement depends on them. They are checked after the release (Workflow follow-up of the change).

## Decision

### 1. Scope by privilege, not by deployment; no profile key

The attacker list is the same for every deployment:

| Actor | Reaches orch through | In scope |
|---|---|---|
| A1 manipulated agent | result files, ticket text, memories, answers, commits in its worktree | yes |
| A2 author of project data | code, issues and data the agents read (prompt injection) | yes |
| A3 contributor | repository content that arrives through review | yes, as far as review lets it pass |
| A4 network peer | anything over the network (model APIs, ntfy, package indexes) | yes |
| A5 other local user without the operator's privileges | files and directories orch creates | yes, rated by the deployment |
| A6 local actor with the operator's privileges or higher (same user, administrator, root, malware) | `orch.toml`, the install, PATH, the working copy, the Beads database | **no** |

The deployment changes the likelihood, not the scope. A5 is rare (1) in the README's container or VM with only the workspace mounted, unlikely (2) on a single-user laptop, and possible (3) on a shared CI host; the repo's scope section names these examples. A prompt-injected agent (A2 through A1) is in scope as agent output, as today. Agent confinement (`beads-orch-1ss`, closed) lowers the likelihood of an agent reaching outside its worktree, not the scope. Concurrency and correctness bugs are defects, not threats.

Rejected: a key such as `[security] profile = "laptop" | "ci" | "container"` passed to the prompts as a placeholder. The scope turns on privileges, which the key does not change; the key would only move likelihood examples into configuration, and every workspace would need it.

### 2. Likelihood and impact 1–4, decided as a pair

- **Likelihood:** 1 rare (needs several independent mistakes, or an actor the deployment excludes); 2 unlikely (needs one unusual configuration or a deliberate, crafted input that review should catch); 3 possible (an agent or project data can trigger it in normal use); 4 likely (it has happened, or normal use triggers it).
- **Impact:** 1 negligible (a log line or an extra event); 2 minor (wasted runs or human time, a wrong status a human can fix, no wrong merge); 3 serious (unreviewed code merged, a wrong branch move, secrets readable by an agent, work silently lost); 4 severe (code execution outside the agent boundary, a push or tag, a base branch moved without approval, credentials leaked off the host).

The score `L×I` stays in the register for ordering only. The decision uses the pair: **likelihood ≤ 2 and impact ≤ 2** is the acceptance band. A register that already uses another scale (a system register with 1–5) keeps it until it is re-rated; the band still means both values ≤ 2.

Rejected:
- A score threshold (e.g. `L×I ≤ 4`): it would accept L1×I4, a severe risk.
- The 1–5 scale of `system-security-architect.md`: its middle level invites "3" by default, and it differs from the repo scale.

### 3. Agents accept only the band; a human accepts the rest

- A security architect or system security architect accepts a risk itself only inside the band. It records treatment `Accepted (band)` with a one-line reason and adds nothing to `new_mitigations`.
- Outside the band it proposes the cheapest treatment that reaches the band: mitigate, transfer or avoid.
- When it wants to accept a risk outside the band, it asks the human once per run with `orch ask --answerer human`. The question lists every such R-id with its rating and reason, with options to accept all or to name the ones to mitigate. Then it stops. After the answer the row records `Accepted (human, <question id>)`.
- A risk accepted in a design that a human approved records `Accepted (human, ADR-<n>)`.

This replaces "Never accept a risk with score ≥ 12 yourself" in both architect prompts. The work prompts already reserve security risk-acceptance questions for the human (`worker.md`).

Rejected:
- Agents accepting any score below 12: today's rule; it accepted L3×I3.
- `needs-human` on the ticket: it loses the question and its answer as a record.
- A decision ticket per risk: it repeats the chain this change removes.

### 4. Decisions live in the register row

The register gets no new column. The treatment cell names who accepted (`band`, `human, <qid>` or `human, ADR-<n>`), and the residual cell keeps the reason. A change whose design accepts a risk says so in its ADR, as today. Out-of-scope and defect outcomes are treatments too: `Out of scope (operator-privileged actor)`, and `Defect (<ticket id>)`, which points at the bug ticket or names the review finding.

Rejected:
- A Beads issue type `risk`: orch would need a new kind or type handling, and risks would move away from their ratings.
- ADR-only acceptance: the register is where reviewers look.

### 5. An assessment is the architect's output; a REQ needs a crossing

The security architect assesses the change against the model and records one of these outcomes, each of which is complete:

- covered by REQ-x (case y);
- accepted risk, rated L/I;
- a new lettered case of an existing REQ;
- a new REQ.

A new REQ is allowed only for a new trust-boundary crossing or a new class of untrusted input, and the summary names that crossing. Functional, UX, logging, configuration-validation and correctness rules are not security requirements; they belong in the OpenSpec specs of the change. `orch.toml` is operator-written, and its strict loading is a spec matter.

STRIDE granularity: full STRIDE rows only for a DFD element or flow the change adds. Otherwise the architect writes an assessment entry: change, crossings touched, threats rated, REQs touched and outcome.

Rejected:
- A STRIDE section per change, the current habit: it produced most of the 1.36 MB.
- Dropping STRIDE: new elements still need a systematic check.

### 6. Reviews stop chains through the prompt, not through orch

`security-review.md` reports `new_threats` only for in-scope threats rated above the band, and writes the rating into the text (`… (L3/I2)`). Below the band a threat goes into `notes` as accepted. A correctness or concurrency bug in the change is a finding (`changes_requested` from Medium), never a new threat. A risk that the change mitigates is not reported again unless the mitigation is clearly broken, and then the finding says exactly what is broken. The architect prompts say the same for their `new_mitigations`: only work a human would plausibly want for a risk outside the band.

`kinds._file_new_threats` and `kinds._plan_mitigations` stay unchanged; a rating in the text is never parsed.

Rejected:
- Result fields `likelihood`/`impact` with orch filtering by them: the result-file contract would grow, and the same agent would still choose the numbers.
- A human triage ticket before every `new_threats` entry: it moves the noise to the human.
- A cap per change: it cuts arbitrarily, not by risk.

### 7. The rules ship in the bundled prompts

The scope, scale, band, authority, assessment outcomes and review rules (Decisions 1–6, without this repo's examples) go into `src/beads_orch/prompts/security-architect.md`, `system-security-architect.md` and `security-review.md`. Each prompt says that the repo's own scope section, if present, adds its actors and examples. `system-security-architect.md` loses its 1–5 scale; both architect prompts lose the "score ≥ 12" rule.

`docs/agents/security-architect.md` and `docs/agents/security-reviewer.md` keep only this repo's specifics: the README visibility of the `TEST:` risk and the container or VM assumption; the reviewer checklist of `gitops.do_merge`, plugins and write locations; a pointer to the scope section.

**The first lines of the three security prompts are unchanged**, as are the shared run rules (ADR-0032) and the result JSON shapes and completeness rule (ADR-0036). So `tests/fakes/agent`, which recognises the roles by first line (`**security architect**`, `**system security architect**`, `**security reviewer**`), is unchanged, and `tests/unit/test_req_prompt_rules.py` passes unchanged.

Rejected: rules in role notes only. Role notes reach only this repo's agents; other workspaces would keep the endless-mitigation behaviour.

### 8. Consolidation by a requirement index; ids and test names stay

`docs/security/threat-model.md` gets a "Requirement index" directly below the heading "Security requirements": one table with the columns `ID · class · where`.

| Class | `where` holds |
|---|---|
| `security` | the row is in the table |
| `spec` | `<capability>`: `<requirement name>` |
| `merged` | into `REQ-x`, as case `(letter)` |
| `obsolete` | a reason |

The audit applies these rules:

- **Non-security rows are replaced by index lines** (`spec`) where a spec requirement already states the behaviour: error messages, CLI, log or metrics output, doctor, routing, plan lifecycle, strict config loading.
- **Duplicates and edge cases become lettered cases** (`merged`) of the kept REQ: the lowest id of a duplicate group, unless another is clearly the general rule. Merges across id ranges go into the lower kept id.
- **Superseded and correctness-only rows become `obsolete`**, e.g. the locks and races REQ-7, 8, 9 and 191.
- **Kept rows lose their "Binds …" lists**; a capability reference replaces them (`— *capability*, ADR-n`).
- **Spec-only ids get index lines:** REQ-208 to REQ-230 have no row today; their `spec` lines point at the spec requirement their change named.
- A row whose behaviour no spec requirement states yet stays in the table with the marker `(functional; kept until a spec holds it)`, and the audit summary lists these rows for a follow-up candidate.
- Doubtful rows stay `security`.

No id is reused or renumbered, and **no `test_req<n>` test is renamed or removed**. A test tagged with a moved id keeps its tag, and its id resolves through the index.

Rejected:
- Renaming tests to new ids or to capability names: 1,616 functions, no gain in coverage.
- A second registry `docs/requirements.md`: two places to look.
- Deleting ids: `--req-report` and gate-debt reviews would lose them.
- Writing new spec requirements in this change: they cannot be known before the audit.

### 9. Re-rating the register

Every `R-*` row gets a likelihood and an impact on the scale of Decision 2 and exactly one treatment: `Accepted (band)`, `Accepted (human, <ref>)`, `Mitigate`, `Resolved`, `Out of scope (operator-privileged actor)` or `Defect (<ref>)`. Old categories map as follows:

- "Accepted (owner: maintainer)" from a design a human merged → `Accepted (human, ADR-<n>)`.
- "Accepted (score < 12 …)" outside the band → the range's one human question (Decision 3), then `Accepted (human, <question id>)` or `Mitigate`.
- R-3 (PATH hijack by the operator's environment) → `Out of scope (operator-privileged actor)`.
- R-4, R-6 and R-7 → `Defect (<ref>)` with their resolution.

Rows are not deleted, so links from STRIDE tables and ADRs keep working.

Rejected: closing out-of-scope rows by deletion; the ids are referenced in STRIDE tables and ADRs.

### 10. No numeric REQ budget

The guard against growth is Decision 5 (a new REQ needs a named crossing) plus the review of the security-arch ticket.

Rejected: a count or size budget per change, as a test or an `orch.toml` key. A count test was rejected for tests in ADR-0043, and a key adds configuration for one repo's habit.

### 11. A unit guard keeps ids resolvable

`tests/unit/test_req_index.py` reads `docs/security/threat-model.md` and the test sources (`tests/**/*.py`) as text, in process, with no subprocess. It fails, naming the id, when:

- an id from a `test_req<n>` name or a `req("REQ-n")` marker has neither a REQ table row nor an index line;
- an index line of class `merged` names a REQ without a row;
- an index line of class `spec` names a capability without `openspec/specs/<capability>/spec.md`.

The guard checks text, not meaning; whether a row is really a security requirement is for the review to judge.

Rejected: a check inside `--req-report`. That option is a report, not a gate (`test-harness`).

### Invariants (design "Invariants")

The change touches no code path of the loop. No push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. The first lines of the three security prompts stay unchanged, so role recognition by the fake agent is unchanged. Agent output stays untrusted data. A rating written into a `new_threats` text is free text that orch never parses.

### Non-goals

- Code changes in orch's handling of `new_threats` and `new_mitigations`.
- New `orch.toml` keys, result fields or Beads types.
- A deployment profile in `orch.toml` (Decision 1), rating fields in the result file (Decision 6), a REQ budget (Decision 10).
- Splitting `docs/security/threat-model.md` into several files, or rewriting the existing per-change STRIDE sections.
- New spec requirements for rows whose behaviour no spec states yet (kept and marked, listed for a follow-up candidate).
- Containers for agents and gates (`beads-orch-yjj`).

## Consequences and risks

- **An agent rates low to avoid work.** The security reviewer and the human reviewer of the security-arch ticket see every rating with its reason. The band is small: an agent can accept only L ≤ 2 and I ≤ 2, never L1×I4. The Workflow follow-up spot-checks every `Accepted (band)` entry.
- **Moving rows hides security content.** The guard keeps ids resolvable, the class is reviewed per task, and any doubtful row stays `security`.
- **The consolidation is large.** It is split by id range (REQ-1–120 and REQ-121–254; R-1–85 and R-86–165) so each ticket stays reviewable; merges across ranges go into the lower kept id, so the second REQ range depends on the first. The size target is a hypothesis, measured before and after.
- **Every workspace's security agents record differently after the upgrade:** fewer `new_threats` and `new_mitigations`, human questions for acceptances outside the band. Existing 1–5 system registers keep their scale until re-rated; the band is the same.
- **Security:** the decisions narrow what agents may accept on their own (from "score < 12" to the band); orch's trust boundaries, its parsing of agent output, the gate and git operations are unchanged. The threat model itself is changed only by the later tasks of the change, not by this ADR.
- **Contract:** no new `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, placeholder, CLI command, module or dependency. Not BREAKING for `orch.toml` or result files. The prompt changes alter what security agents of every workspace record, so one `changed` changelog fragment ships (`changelog.d/+threat-model-scope.changed.md`). No new REQ id: the requirements of this change are process and documentation rules (Decision 5), and their tests are named after the behaviour.

## Implementation guidance

Tasks are in `openspec/changes/threat-model-scope/tasks.md`. Files per task:

| File | Change (task) |
|---|---|
| `docs/adr/0044-threat-model-scope.md`, `docs/decisions.md` | this ADR and its line (1.1) |
| `src/beads_orch/prompts/security-architect.md`, `system-security-architect.md` | scope paragraph, 1–4 levels and band, authority rule with one `$ORCH ask --answerer human` per run, assessment outcomes, new-REQ rule, STRIDE only for new elements, `new_mitigations` only outside the band, pointer to the repo's scope section; "score ≥ 12" and "1–5" removed; first line, run rules, result JSON unchanged (2.1) |
| `src/beads_orch/prompts/security-review.md` | scope paragraph, `new_threats` only above the band with the rating, low risks in `notes`, defect rule, no-reopen rule; first line, completeness rule, environment-limit paragraph, result JSON unchanged (2.2) |
| `docs/agents/security-architect.md`, `docs/agents/security-reviewer.md` | this repo's specifics and a pointer to the scope section (2.2) |
| `changelog.d/+threat-model-scope.changed.md` | one `changed` fragment for 2.1 and 2.2 |
| `tests/unit/test_prompts.py` | `test_security_architect_prompts_carry_scope_scale_and_band` (parametrized over both architect prompts), `test_security_architect_prompt_names_complete_assessments` (2.1), `test_security_review_prompt_does_not_chain` (2.2) |
| `tests/unit/test_req_index.py` (new), `docs/security/threat-model.md` | the guard of Decision 11: one test over the real repo, one parametrized over the three spec scenarios with texts in `tmp_path`; "Requirement index" heading and the `spec` lines for REQ-208–230 (3.1) |
| `docs/security/threat-model.md`, `README.md` | binding "Scope and risk acceptance" section (actor table, deployment examples, level examples, band, authority, treatment names; "interim" removed); one README sentence (4.1) |
| `docs/security/threat-model.md`, `openspec/changes/threat-model-scope/design.md` | baseline measurements (5.1); REQ-1–120 (5.2) and REQ-121–254 with after-numbers (5.3); R-1–85 (6.1) and R-86–165 with counts per treatment (6.2), one human question per register range |
| `src/beads_orch/*.py`, `tests/fakes/*`, `orch.toml` template, `docs/extending.md`, `docs/architecture.md` | no change |

**Proving tests:** `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_req_prompt_rules.py` (2.1), plus `tests/unit/test_review_prompt.py` (2.2); `python -m pytest -q tests/unit/test_req_index.py` (3.1 to 6.2); the scenario "Orch's handling unchanged" is covered by the existing `new_threats` tests, run unchanged; `pytest --collect-only -q --req-report` lists the same ids before and after; `openspec validate threat-model-scope --strict` (7.1).

## Migration

1. **Every workspace:** nothing to migrate in `orch.toml` or result handling. After the upgrade, security agents follow the scope, rate 1–4, accept only the band, and ask the human for every other acceptance. A workspace with its own threat model may add a scope section with its actors and examples; the prompts point to it.
2. **This repo:** no `orch.toml` change. After archive, close `beads-orch-bc2` if `close-candidates` does not; file a candidate for the rows kept as functional, and one for splitting the threat-model file if it stays large.
3. Not BREAKING for `orch.toml` or result files. One `changed` fragment.
