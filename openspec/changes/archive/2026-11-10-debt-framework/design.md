# Design

## Context

orch measures three kinds of debt today, each in its own code path:

| Check | Where | Trigger | Output | State |
|---|---|---|---|---|
| gate debt (ADR-0028, REQ-537) | `loop._gate_debt`, `loop.gate_debt_text` | after the merge pass, skipped while journal and config are unchanged | ticket `Reduce gate time of <repo>`, `gate-debt`, `role:<gate_debt_role>`, P2 | `gate_debt[<db>]` |
| test debt (ADR-0029, ADR-0034) | `gitops._test_budget`, `gitops.test_debt_text` | inline after a change merge | candidate `Pay test debt of change <name>`, `openspec-candidate`, `test-debt`, propagated priority | change record field `test_budget` |
| flaky debt (ADR-0113, REQ-556 to REQ-560) | `flakydebt.check` | after the merge pass, own skip | ticket `Fix flaky test <test>`, `flaky-debt`, `role:<flaky_debt_role>`, P1, at most 3 per check | `flaky_debt[<db>][<group>]` |

All three use `ensure_ticket` with an orch-key, write only escaped JSON data, and catch every error. They differ in the skip, the state shape and the text frame, and each new detector would copy them a fourth time.

Candidate `beads-orch-ypmp` asks for one mechanism with pluggable detectors that file high-priority candidates; this change is its framework part plus the migration of the existing checks. Its notes (user direction 2026-11-03, worked example `beads-orch-m63x`) add: a finding with an aggregate target must become a candidate with an explicit target, a diagnosis step and enough scope; a detector must find the real cause before work is filed, and utilisation (`cpu_s / (duration_s × workers)`) and runs that were alone are the signals that found it. The comment of 2026-11-09 says detectors become event subscribers.

Goals: one registry and one filing path; the three checks as its detectors; gate debt and test debt as P1 candidates with target, diagnosis and scope; flaky debt unchanged for the user; one state section; a journal line and a metrics view per filing.

Non-goals: new detectors, the invariant registry, a scheduled trigger, the needs-human digest route, reserved debt capacity, packaging for other projects (see the proposal's "Out of scope").

## Decisions

### Decision 1: A detector returns findings; only `app/debt.py` files

`services/debt.py` (pure, ADR-0119 `services` layer) defines:

- `Detector`: `name` (also the label: `gate-debt`, `test-debt`, `flaky-debt`), `trigger` (`pass` or `change-merge`), `applies(cfg, db)` (the repo has the detector's key), `detect(inputs) -> list[Finding]`, `output` (`candidate` or `ticket`), `cap` (new tickets per check and repo: gate 1, test 1, flaky 3), `notify` (a notification event name or none; only `flaky-debt`);
- `Finding`: `group` (the dedupe part: `-` for the repo, the test group, the change epic), `key` (the orch-key; the three existing keys `gate-debt:<db>`, `test-debt:<db>:<epic>`, `flaky-debt:<db>:<key_part(group)>` stay, so open tickets are found again), `title`, `measured` and `target` (numbers or none), `rank` (sort order for the cap), `text` (from the frame of Decision 4), `role` (only for `ticket` output), `priority` (for `ticket` output), `notes` (epic notes a change-merge detector appends, such as `Test budget exceeded` and `Test debt measured`);
- the cap and dedupe decision: given findings and which keys are open, which to create, which to reuse, which to hold back.

`app/debt.py` holds the registry (`register_detector`), the inputs (journal lines, config, state, the change record), `run_pass(s)`, the subscriber body, and the one filing function that calls `ensure_ticket`. The detectors' measurement code stays where it is (`journal.debt_window`, `journal.test_budget`, `flakydebt.counts`) and is called by detector functions in `app/debt.py`.

An AST test fails when a module other than `app/debt.py` passes one of the labels `gate-debt`, `test-debt` or `flaky-debt` to `ensure_ticket`, `bd_create` or `create_child`. This is the first "operation X always goes through Y" rule the candidate asks for.

*Rejected:* a detector that files itself through a shared helper. That keeps one filing helper but N callers that each decide labels, priority and caps, which is the duplication this change removes. *Rejected:* plugin-registered detectors through the hook API. Hooks may never stop the loop and run untrusted plugin code; a detector files tickets. The registry is internal until a detector outside orch exists.

### Decision 2: Two triggers; `change-merge` detectors are a subscriber

- `pass`: after the merge pass, where `_gate_debt` and `flakydebt.check` run today. One shared skip per detector: the journal's size and mtime and the config's mtime are stored when a run of that detector completed for every repo without a held-back finding; an unchanged signature skips it. This is today's behaviour of both checks.
- `change-merge`: a new event-bus subscriber `debt` on `UnitMerged` of a change unit into the base. It runs the test-debt detector, which today is called inline in `do_merge` after the merge. "Measured once" stays the change record's `test_budget` field.

The subscriber records and files in the same call, unlike `follow-up` (REQ-603, REQ-604). The test-debt filing is one `ensure_ticket` per change merge, as today, and moving it to the pass would need a request queue for no gain.

*Rejected:* only a pass trigger, reading change merges from the journal. The change merge already publishes `UnitMerged`, and the architecture rework (comment of 2026-11-09, ADR-0119) asks for subscribers. *Rejected:* a scheduled trigger now. No detector of this change needs one; it comes with the first code-based detector.

### Decision 3: Aggregate findings become P1 candidates, bounded findings stay tickets

A detector's `output` is fixed by what one ticket can reach:

- `candidate` when the target is a property of the whole repo (median gate time, a change's added test time): labels `openspec-candidate` and the detector label, no `role:`, type `task`, priority 1, or the propagated priority when that is higher (lower number). orch never dispatches it; ranking, proposal and planning size it. Gate debt and test debt.
- `ticket` when one fix reaches the target (one flaky test stops flaking): the detector's role and priority, as today. Flaky debt.

So the gate-debt check no longer files a `role:<gate_debt_role>` ticket. `gate_debt_role` stays a valid key (backwards compatibility of `orch.toml`): it is still checked when set, and ignored, and `orch doctor` warns `gate_debt_role is ignored since the debt framework`. An open legacy gate-debt ticket keeps the key `gate-debt:<db>`, so it is reused and no candidate is filed while it is open.

*Rejected:* filing small tickets and letting several add up. The four gate-time tickets of 2026-11 show they do not reach the target (proposal Why). *Rejected:* a per-repo key to choose the output. The output follows from the target, and a key would let a workspace bring back the failure mode the user ruled out. *Rejected:* removing `gate_debt_role`. That breaks a valid `orch.toml` without an ADR on removal; a deprecation warning keeps it loading.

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

*Rejected:* a free-form text per detector. The proposer needs the target and the scope in a fixed place to plan a change that reaches it.

### Decision 5: One state section, copied once

Filing times move into `debt`: `debt[<detector>][<db>][<group>] = {"ticket", "filed"}` (Z form, `util.utc_z`). At the first dispatcher start without `debt_migrated`, orch copies `gate_debt[<db>]` to `debt["gate-debt"][<db>]["-"]` and every `flaky_debt[<db>][<group>]` to `debt["flaky-debt"][<db>][<group>]`, keeping the stored time strings as they are, sets `debt_migrated` and logs `debt: migrated <n> entries`. The old sections stay in `state.json` unread, so a downgrade still finds them. A malformed entry is logged and counts as absent, as both checks do today. Test debt keeps the change record field `test_budget`.

*Rejected:* keeping one section per detector. Each new detector would add a section and its own malformed-entry code. *Rejected:* deleting the old sections. A downgrade would then refile from old data.

### Decision 6: Utilisation and alone gates in the gate-debt data

For the gates of the debt window, the data block adds:

- `utilisation`: the median of `cpu_s / (duration_s × gate_workers)` over window gates with `cpu_s` and an integer `gate_workers`, rounded to 0.01; `null` with none;
- `alone`: the number of window gates whose start-to-end interval overlaps no other gate line of the journal, and the median `duration_s` of those (or `null`).

Both come from the journal fields orch writes itself (`cpu_s`, `gate_workers`, `start`, `end`). A low utilisation of a gate that ran alone points at scheduling or configuration, not at test count, as in `beads-orch-m63x`.

*Rejected:* host CPU counts for `workers auto`. The journal does not record them per gate; a guessed value would make the number look precise when it is not.

### Decision 7: A `debt` journal line per filing and `orch metrics --debt`

Each created or reused debt ticket writes one journal line with stage `debt`: `repo`, `detector`, `group` (cut to 200 characters), `ticket`, `outcome` (`filed` or `reused`), `measured`, `target`, `start`. Nothing is written with the journal off. `orch metrics --debt` shows per repo and detector the filed and reused counts, the last measured value and target, and the last ticket; `--csv` adds `metrics-debt.csv`. The candidate's "fixed" and "saved" metrics are left out (see the proposal's Coverage): they need a measure after the fix that each detector defines differently.

*Rejected:* counting from Beads labels. Anyone can set a label; the journal holds only what orch filed.

### Decision 8: The architecture review's debt signal

The change `architecture-review` (REQ-697) asks the gate-debt, flaky-debt and test-debt checks to call `request_review(db, reason)` when they create a new ticket. With this change there is one filing function. Whichever change merges second puts that call into `app/debt.py`'s filing function, once, for a created (not a reused) ticket, with the detector name as `reason`. Task 2.4 says how.

*Rejected:* three call sites kept after the migration. That is the duplication this change removes.

## Invariants

- **No push, no tag, no branch move.** The framework only creates and annotates tickets and writes `state.json` and the journal.
- **The loop never stops.** `run_pass` catches and logs every error per detector and repo; the subscriber `debt` runs under REQ-583. A failing detector writes no state for its repo and is retried on the next pass (pass) or not at all (change-merge, as the inline check today: the epic gets no note).
- **The merge is never changed.** The test-debt detector runs after the change merge's `UnitMerged`, so it cannot change the merge result, the epic's close or the `merged` event.
- **Agent output is untrusted.** Detectors read only orch-written data (journal, state, config, git). Labels, priority, type, keys and texts are orch's; data reaches ticket text only as escaped JSON.

## Risks / Trade-offs

- **Test debt moves from inline to a subscriber.** The note and candidate now appear at the drain after the merge instead of before the epic closes. The outbox delivers after a restart, and `test_budget` keeps it measured once. → An integration test drives a change merge and checks the note, the candidate and a second delivery.
- **Gate-debt behaviour changes for workspaces that relied on a `role:` ticket.** → A `changed` fragment, the doctor warning, and the guide page say the check now files a candidate.
- **The registry is internal.** A plugin cannot add a detector yet. → Accepted; `docs/extending.md` describes how a built-in detector is added.

## Migration Plan

One change. The ADR first, then the service and registry, then each detector moved with its tests, then docs, then the merge gate. The old paths go in the task that moves their detector (strangler rule of ADR-0119). The state copy runs once at the first start after the upgrade.

## Open Questions

None.
