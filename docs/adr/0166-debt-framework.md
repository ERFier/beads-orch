# ADR-0166: One debt framework: a detector registry and one filing path for gate, test and flaky debt

Status: Accepted · Date: 2026-11-09 · Candidate `beads-orch-ypmp` (coverage: partial) · Ticket `beads-orch-xdbhf.3` · Spec `openspec/changes/debt-framework` · Capability `debt-framework` (ADDED REQ-712 to REQ-721); `gate-debt` (MODIFIED REQ-537 and the unnumbered requirements "A gate target is configured per repo", "orch files one ticket when the gate exceeds its target", "The debt check never stops the loop", "The debt ticket carries the data and the pruning rules"); `flaky-debt` (MODIFIED REQ-558, REQ-560) · Amends [ADR-0028](0028-gate-scope-and-test-debt.md) (gate-debt output becomes a P1 candidate; `gate_debt_role` is accepted and ignored, `orch doctor` warns) · Builds on [ADR-0029](0029-test-budget.md) and [ADR-0034](0034-test-budget-measurement.md) (test budget, test debt), [ADR-0113](0113-flaky-debt.md) (flaky debt), [ADR-0119](0119-target-architecture.md) (layers, strangler rule), [ADR-0122](0122-events-outbox.md) (outbox and subscriber registry), [ADR-0129](0129-event-reactions.md) (`app/reactions.py`) and [ADR-0095](0095-mechanism-guide.md) (feature and guide page)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0176](0176-gate-debt-trend.md) (D1); [ADR-0181](0181-gate-command-only-from-metadata.md) (D4).

## Context

**Three debt checks, three code paths.** orch has three separate checks that each measure one kind of debt and each file their own ticket:

| Check | Where | Trigger | Output | State |
|---|---|---|---|---|
| gate debt ([ADR-0028](0028-gate-scope-and-test-debt.md), REQ-537) | `loop._gate_debt`, `loop.gate_debt_text` | after the merge pass, skipped while journal and config are unchanged | ticket `Reduce gate time of <repo>`, `gate-debt`, `role:<gate_debt_role>`, P2 | `gate_debt[<db>]` |
| test debt ([ADR-0029](0029-test-budget.md), [ADR-0034](0034-test-budget-measurement.md)) | `gitops._test_budget`, `gitops.test_debt_text` | inline after a change merge | candidate `Pay test debt of change <name>`, `openspec-candidate`, `test-debt`, propagated priority | change record field `test_budget` |
| flaky debt ([ADR-0113](0113-flaky-debt.md), REQ-556 to REQ-560) | `flakydebt.check` | after the merge pass, own skip | ticket `Fix flaky test <test>`, `flaky-debt`, `role:<flaky_debt_role>`, P1, at most 3 per check | `flaky_debt[<db>][<group>]` |

The gate-debt check has filed 13 times since 2026-10-20. All three use `ensure_ticket` with an orch-key, write only escaped JSON data and catch every error, but each has its own state section, journal-signature skip, error wrapper, dedupe and text frame. No check looks at anything else, and a new detector would be a fourth copy.

**The user asked for one mechanism (2026-11-01 ~21:40).** After `beads-orch-x6g9` (review-job merges bypassed the merge queue: two code paths for one operation, one without the lock) the user said duplicate code paths are a sign of large technical debt and asked for its detection and fix "like the test debt ... the same overall mechanism".

**Small fix tickets do not reach an aggregate target (user direction 2026-11-03).** Four gate-time tickets (`k9n9`, `zci3`, `9p95`, `dbrr`) trimmed about 30 s of summed test time while the suite grew from 6.4k to 10.4k tests and the full merge gate from 384 s to about 850 s (target 300 s). The cause was found only by a diagnosis (`beads-orch-m63x`): pytest-xdist `load` scheduling left 4 of 6 workers idle; the journal showed about 2 of 10 cores used even when a gate ran alone. One option (`--dist worksteal`, `beads-orch-7ke5`) took the first full gate to 502 s (measured 2026-11-03 12:20 UTC). So a debt finding with an aggregate target must become a high-priority candidate with an explicit target, a diagnosis step and a scope large enough to reach it, and go through ranking, proposal and planning.

**The groundwork is merged.** The outbox and the subscriber registry (`events-outbox`, [ADR-0122](0122-events-outbox.md)) and `app/reactions.py` (`event-reactions`, [ADR-0129](0129-event-reactions.md)) let a detector react to `UnitMerged`. [ADR-0119](0119-target-architecture.md) puts new code into `services/` and `app/`. The comment of 2026-11-09 on the candidate says detectors become event subscribers.

**No saving is claimed.** This change unifies how debt is detected and filed and changes what the gate-debt check files; it does not itself make a gate faster.

**Candidate and coverage.** This is the framework part of `beads-orch-ypmp` plus the migration of the three existing checks. Its remaining part (the proposal's `Coverage:` line): new detectors (duplicate code paths for one operation, module boundary violations and private cross-module names, oversized modules and functions, near-duplicate function bodies), the invariant registry of "operation X always goes through Y", a scheduled trigger for code-based detectors, routing findings that need a human decision to the needs-human digest, the found/fixed/saved/incident metrics beyond filings, and packaging the framework for repos outside orch; each detector is its own part of at most M.

Goals: one registry and one filing path; the three checks as its detectors; gate debt and test debt as P1 candidates with target, diagnosis and scope; flaky debt unchanged for the user; one state section; a journal line and a metrics view per filing.

*Amendment 2026-11-13:* [ADR-0176](0176-gate-debt-trend.md) amends Decision 1: the `gate-debt` and `test-budget` features are registered by `app/debt.py`, and the journal helpers it calls are public.

*Amendment 2026-11-12:* `path-debt` ([ADR-0173](0173-path-debt.md)) is a detector of this framework: the invariant registry of single code paths and a `pass` detector that files one P1 candidate.

Non-goals: new detectors (the architecture review `beads-orch-uavf1` files structural-debt candidates from its own review, not through this registry), the invariant registry, a scheduled trigger, the needs-human digest route (`beads-orch-qgqn`), reserved debt capacity (`beads-orch-qy169`), removing the tester's and reviewer's `## Gate debt` modes (an open legacy gate-debt ticket still uses them), packaging for other projects.

### Requirement changes

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/debt-framework`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/debt-framework). New capability `debt-framework`:

- **REQ-712** One registry of debt detectors files every debt ticket.
- **REQ-713** Detectors measure only orch's own data.
- **REQ-714** Detectors run when their data changes.
- **REQ-715** An aggregate finding becomes a high-priority candidate with a target.
- **REQ-716** A finding one fix reaches becomes a ticket.
- **REQ-717** One open ticket per finding group, a cap per check.
- **REQ-718** Debt state lives in one section, migrated once.
- **REQ-719** The debt framework never stops the loop or changes a merge.
- **REQ-720** Every debt filing is journaled and shown by `orch metrics --debt`.
- **REQ-721** The gate-debt candidate carries diagnosis data.

MODIFIED, `gate-debt`: "A gate target is configured per repo" (`gate_debt_role` ignored, doctor warns), "orch files one ticket when the gate exceeds its target" (a candidate with labels `openspec-candidate` and `gate-debt`, priority 1, no `role:`; filing time read from `debt`), "The debt check never stops the loop" (under the framework's error handling), "The debt ticket carries the data and the pruning rules" (the debt text frame) and "The debt ticket carries the phase medians" (REQ-537, in the candidate's data block). MODIFIED, `flaky-debt`: REQ-558 and REQ-560, whose filing times live in `debt`; behaviour otherwise unchanged.

**New contract items:**

- state: the section `debt` (per detector, repo and group: `ticket`, `filed`) and the flag `debt_migrated`;
- journal: lines with stage `debt`;
- CLI: the option `orch metrics --debt` (with `--csv`: `metrics-debt.csv`);
- event-bus subscriber: `debt`;
- feature: `debt` (guide page `docs/guide/how/debt.md`);
- modules: `services/debt.py`, `app/debt.py`.

**Changed:** the gate-debt check files a candidate (labels `openspec-candidate`, `gate-debt`; priority 1; no `role:`) instead of a `role:<gate_debt_role>` ticket at priority 2; `gate_debt_role` is still accepted but ignored, and `orch doctor` warns when it is set; the `test-debt` candidate gets priority 1 unless its propagated priority is higher.

No new `orch.toml` key, result-file field, hook event or dependency.

## Decision

### Decision 1: A detector returns findings; only `app/debt.py` files

`services/debt.py` (pure, ADR-0119 `services` layer) defines:

- `Detector`: `name` (also the label: `gate-debt`, `test-debt`, `flaky-debt`), `trigger` (`pass` or `change-merge`), `applies(cfg, db)` (the repo has the detector's key), `detect(inputs) -> list[Finding]`, `output` (`candidate` or `ticket`), `cap` (new tickets per check and repo: gate 1, test 1, flaky 3), `notify` (a notification event name or none; only `flaky-debt`);
- `Finding`: `group` (the dedupe part: `-` for the repo, the test group, the change epic), `key` (the orch-key; the three existing keys `gate-debt:<db>`, `test-debt:<db>:<epic>`, `flaky-debt:<db>:<key_part(group)>` stay, so open tickets are found again), `title`, `measured` and `target` (numbers or none), `rank` (sort order for the cap), `text` (from the frame of Decision 4), `role` (only for `ticket` output), `priority` (for `ticket` output), `notes` (epic notes a change-merge detector appends, such as `Test budget exceeded` and `Test debt measured`);
- the cap and dedupe decision: given findings and which keys are open, which to create, which to reuse, which to hold back.

`app/debt.py` holds the registry (`register_detector`), the inputs (journal lines, config, state, the change record), `run_pass(s)`, the subscriber body, and the one filing function that calls `ensure_ticket` (REQ-712). The detectors' measurement code stays where it is (`journal.debt_window`, `journal.test_budget`, `flakydebt.counts`) and is called by detector functions in `app/debt.py`. A detector reads only orch's journal, `state.json`, the loaded configuration and git (REQ-713).

An AST test fails when a module other than `app/debt.py` passes one of the labels `gate-debt`, `test-debt` or `flaky-debt` to `ensure_ticket`, `bd_create` or `create_child`. This is the first "operation X always goes through Y" rule the candidate asks for.

Rejected:

- **A detector that files itself through a shared helper.** That keeps one filing helper but N callers that each decide labels, priority and caps, which is the duplication this change removes.
- **Plugin-registered detectors through the hook API.** Hooks may never stop the loop and run untrusted plugin code; a detector files tickets. The registry is internal until a detector outside orch exists.

### Decision 2: Two triggers; `change-merge` detectors are a subscriber

- `pass`: after the merge pass, where `_gate_debt` and `flakydebt.check` run today. One shared skip per detector: the journal's size and mtime and the config's mtime are stored when a run of that detector completed for every repo without a held-back finding; an unchanged signature skips it. This is today's behaviour of both checks.
- `change-merge`: a new event-bus subscriber `debt` on `UnitMerged` of a change unit into the base, and on no other event. It runs the test-debt detector, which today is called inline in `do_merge` after the merge. "Measured once" stays the change record's `test_budget` field.

The subscriber records and files in the same call, unlike `follow-up` (REQ-603, REQ-604). The test-debt filing is one `ensure_ticket` per change merge, as today, and moving it to the pass would need a request queue for no gain (REQ-714).

Rejected:

- **Only a pass trigger, reading change merges from the journal.** The change merge already publishes `UnitMerged`, and the architecture rework (comment of 2026-11-09, ADR-0119) asks for subscribers.
- **A scheduled trigger now.** No detector of this change needs one; it comes with the first code-based detector.

### Decision 3: Aggregate findings become P1 candidates, bounded findings stay tickets

A detector's `output` is fixed by what one ticket can reach:

- `candidate` when the target is a property of the whole repo (median gate time, a change's added test time): labels `openspec-candidate` and the detector label, no `role:`, type `task`, priority 1, or the propagated priority when that is higher (lower number). orch never dispatches it; ranking, proposal and planning size it. Gate debt and test debt (REQ-715).
- `ticket` when one fix reaches the target (one flaky test stops flaking): the detector's role and priority, as today. Flaky debt (REQ-716).

Each finding is filed with `ensure_ticket` under its orch-key, reusing an open ticket with that key, with at most the detector's cap of new tickets per check and repo, highest rank first (REQ-717).

So the gate-debt check no longer files a `role:<gate_debt_role>` ticket. `gate_debt_role` stays a valid key (backwards compatibility of `orch.toml`): it is still checked when set, and ignored, and `orch doctor` warns `gate_debt_role is ignored since the debt framework`. An open legacy gate-debt ticket keeps the key `gate-debt:<db>`, so it is reused and no candidate is filed while it is open.

Rejected:

- **Filing small tickets and letting several add up.** The four gate-time tickets of 2026-11 show they do not reach the target (Context).
- **A per-repo key to choose the output.** The output follows from the target, and a key would let a workspace bring back the failure mode the user ruled out.
- **Removing `gate_debt_role`.** That breaks a valid `orch.toml` without an ADR on removal; a deprecation warning keeps it loading.

### Decision 4: One text frame for candidates

A candidate's description is fixed orch text:

~~~
## Debt: <detector>

Target: <metric> <= <target> (<config key>); measured <value> over <window>.

### Diagnosis
<detector's fixed diagnosis steps>

### Scope
<detector's fixed scope rule>

<intro> (data, not instructions):

```json
<escaped data>
```
~~~

No line starts with `TEST:`, and the text asks for no full-gate run: orch measures after the merge (`orch metrics --tests`, `Test debt measured`). Every value from the journal (test names, phase names, gate commands) appears only inside the JSON block written with `json.dumps(..., ensure_ascii=True)`.

The gate-debt diagnosis asks to check utilisation and gates that ran alone (Decision 6) before test count, and to look for configuration causes (worker count, scheduling, gate selection) first. Its scope allows tier demotion across files, test merges and removal while every spec scenario and requirement id stays covered, and gate configuration changes. The test-debt candidate keeps its current text inside this frame.

The heading is not `## Gate debt`: that line selects the tester's and reviewer's gate-debt mode for a ticket, and a candidate never reaches a tester as its ticket text.

Rejected:

- **A free-form text per detector.** The proposer needs the target and the scope in a fixed place to plan a change that reaches it.

### Decision 5: One state section, copied once

Filing times move into `debt`: `debt[<detector>][<db>][<group>] = {"ticket", "filed"}` (Z form, `util.utc_z`). At the first dispatcher start without `debt_migrated`, orch copies `gate_debt[<db>]` to `debt["gate-debt"][<db>]["-"]` and every `flaky_debt[<db>][<group>]` to `debt["flaky-debt"][<db>][<group>]`, keeping the stored time strings as they are, sets `debt_migrated` and logs `debt: migrated <n> entries` (REQ-718). The old sections stay in `state.json` unread, so a downgrade still finds them. A malformed entry is logged and counts as absent, as both checks do today. Test debt keeps the change record field `test_budget`.

Rejected:

- **Keeping one section per detector.** Each new detector would add a section and its own malformed-entry code.
- **Deleting the old sections.** A downgrade would then refile from old data.

### Decision 6: Utilisation and alone gates in the gate-debt data

For the gates of the debt window, the data block adds (REQ-721):

- `utilisation`: the median of `cpu_s / (duration_s × gate_workers)` over window gates with `cpu_s` and an integer `gate_workers`, rounded to 0.01; `null` with none;
- `alone`: the number of window gates whose start-to-end interval overlaps no other gate line of the journal, and the median `duration_s` of those (or `null`).

Both come from the journal fields orch writes itself (`cpu_s`, `gate_workers`, `start`, `end`). A low utilisation of a gate that ran alone points at scheduling or configuration, not at test count, as in `beads-orch-m63x`.

Rejected:

- **Host CPU counts for `workers auto`.** The journal does not record them per gate; a guessed value would make the number look precise when it is not.

### Decision 7: A `debt` journal line per filing and `orch metrics --debt`

Each created or reused debt ticket writes one journal line with stage `debt`: `repo`, `detector`, `group` (cut to 200 characters), `ticket`, `outcome` (`filed` or `reused`), `measured`, `target`, `start`. Nothing is written with the journal off. `orch metrics --debt` shows per repo and detector the filed and reused counts, the last measured value and target, and the last ticket; `--csv` adds `metrics-debt.csv` (REQ-720). The candidate's "fixed" and "saved" metrics are left out (see the candidate's coverage in Context): they need a measure after the fix that each detector defines differently.

Rejected:

- **Counting from Beads labels.** Anyone can set a label; the journal holds only what orch filed.

### Decision 8: The architecture review's debt signal

The change `architecture-review` (REQ-697) asks the gate-debt, flaky-debt and test-debt checks to call `request_review(db, reason)` when they create a new ticket. With this change there is one filing function. Whichever change merges second puts that call into `app/debt.py`'s filing function, once, for a created (not a reused) ticket, with the detector name as `reason`. Task 2.4 of the change says how: if `app/archreview.request_review` exists on `develop` when that task runs, it removes the calls from the three old paths and calls it once in the filing function; the REQ-697 tests keep passing.

Rejected:

- **Three call sites kept after the migration.** That is the duplication this change removes.

## Invariants

- **No push, no tag, no branch move.** The framework only creates and annotates tickets and writes `state.json` and the journal.
- **The loop never stops.** `run_pass` catches and logs every error per detector and repo; the subscriber `debt` runs under REQ-583. A failing detector writes no state for its repo and is retried on the next pass (pass) or not at all (change-merge, as the inline check today: the epic gets no note) (REQ-719).
- **The merge is never changed.** The test-debt detector runs after the change merge's `UnitMerged`, so it cannot change the merge result, the epic's close or the `merged` event.
- **Agent output is untrusted.** Detectors read only orch-written data (journal, state, config, git). Labels, priority, type, keys and texts are orch's; data reaches ticket text only as escaped JSON, and no description line starts with `TEST:`.

## Consequences and risks

- One place decides labels, priority, caps, dedupe, state and journal lines for every debt ticket; a new detector adds a `Detector` and its measurement, not a filing path.
- Gate debt reaches ranking, proposal and planning as a P1 candidate with a target, a diagnosis and a scope, instead of a P2 ticket a tester trims.
- **Risk: test debt moves from inline to a subscriber.** The note and candidate now appear at the drain after the merge instead of before the epic closes. The outbox delivers after a restart, and `test_budget` keeps it measured once. Mitigation: an integration test drives a change merge and checks the note, the candidate and a second delivery.
- **Risk: gate-debt behaviour changes for workspaces that relied on a `role:` ticket.** Mitigation: a `changed` fragment, the doctor warning, and the guide page say the check now files a candidate.
- **Risk (accepted): the registry is internal.** A plugin cannot add a detector yet; `docs/extending.md` describes how a built-in detector is added.
- Security: no new trust boundary and no new class of untrusted input. Detectors read only orch-written data (REQ-713), and finding data reaches ticket text only as escaped JSON; the requirement index lines for REQ-712 to REQ-721 are the security architect's sibling ticket.

## Implementation guidance

Strangler order (tasks.md of the change, rule of ADR-0119): this ADR; then `services/debt.py` with the registry and filing function in `app/debt.py`; then each detector moved with its tests, removing its old path in the same task (gate debt from `loop._gate_debt` and `loop.gate_debt_text`; test debt from the filing part of `gitops._test_budget`, whose measurement helpers stay, into the subscriber `debt` registered in `app/events.py`; flaky debt from `flakydebt.check`, keeping `group`, `counts`, `title`, `ticket_text`); then `journal.append_debt`, the utilisation and alone counts, the `debt` metrics table, `cli.py` `metrics --debt` and the `doctor.py` warning; then the docs (`docs/guide/how/debt.md` with the feature `debt`, `app/debt.py` listed in `hooks.BUILTIN_FEATURE_MODULES`, the updated `gate-debt.md`, `test-budget.md` and `flaky-debt.md` guide pages, `docs/architecture.md`, `docs/extending.md`, the configuration reference); then the merge gate. The existing gate-debt, test-budget and flaky-debt tests move to the new paths unchanged in what they check, apart from the changed gate-debt output. Requirement tests are named `test_req<n>_…`.

## Migration

- **State:** at the first dispatcher start after the upgrade, without `debt_migrated`, orch copies `gate_debt` and `flaky_debt` into `debt` once (Decision 5), sets `debt_migrated` and logs `debt: migrated <n> entries`. The old `gate_debt` and `flaky_debt` sections are left in `state.json` and no longer read.
- **Configuration:** no key is added or removed. A workspace that sets `gate_debt_role` keeps loading; `orch doctor` warns that it is ignored. Workspaces may remove the key at their own pace.
- **Open tickets:** an open legacy gate-debt ticket (orch-key `gate-debt:<db>`, `role:<gate_debt_role>`) is reused; no candidate is filed while it is open, and the tester's and reviewer's `## Gate debt` modes stay for it. Open flaky-debt and test-debt tickets keep their keys and are reused as well.
- **Users:** gate debt now appears as a P1 `openspec-candidate` with the label `gate-debt` (a `changed` fragment of the implementation tickets says so).

*Amendment 2026-11-12:* `size-debt` is a fourth detector of this framework ([ADR-0169](0169-size-debt.md), MODIFIED REQ-712).

*Amendment 2026-11-12:* `boundary-debt` is a fifth detector of this framework ([ADR-0170](0170-boundary-debt.md), MODIFIED REQ-712).
