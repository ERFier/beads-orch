# Proposal

## Why

- **Three debt checks, three code paths.** orch has three separate checks that each measure one kind of debt and each file their own ticket:
  - gate debt in `loop._gate_debt` (ADR-0028): median full merge gate over `gate_target_s` files `Reduce gate time of <repo>` with `role:<gate_debt_role>`, filed 13 times since 2026-10-20;
  - test debt in `gitops._test_budget` (ADR-0029, ADR-0034): a change over its test budget files a `test-debt` candidate at its change merge;
  - flaky debt in `flakydebt.check` (ADR-0113): a test that keeps passing only on its rerun files a P1 fix ticket.
  Each has its own state section, journal-signature skip, error wrapper, dedupe and text frame. No check looks at anything else, and a new detector would be a fourth copy.
- **The user asked for one mechanism (2026-11-01 ~21:40).** After `beads-orch-x6g9` (review-job merges bypassed the merge queue: two code paths for one operation, one without the lock) the user said duplicate code paths are a sign of large technical debt and asked for its detection and fix "like the test debt ... the same overall mechanism".
- **Small fix tickets do not reach an aggregate target (user direction 2026-11-03).** Four gate-time tickets (`k9n9`, `zci3`, `9p95`, `dbrr`) trimmed about 30 s of summed test time while the suite grew from 6.4k to 10.4k tests and the full merge gate from 384 s to about 850 s (target 300 s). The cause was found only by a diagnosis (`beads-orch-m63x`): pytest-xdist `load` scheduling left 4 of 6 workers idle; the journal showed about 2 of 10 cores used even when a gate ran alone. One option (`--dist worksteal`, `beads-orch-7ke5`) took the first full gate to 502 s (measured 2026-11-03 12:20 UTC). So a debt finding with an aggregate target must become a high-priority candidate with an explicit target, a diagnosis step and a scope large enough to reach it, and go through ranking, proposal and planning.
- **The groundwork is merged.** The outbox and the subscriber registry (`events-outbox`, ADR-0122) and `app/reactions.py` (`event-reactions`, ADR-0129) let a detector react to `UnitMerged`. ADR-0119 puts new code into `services/` and `app/`.

Candidates: beads-orch-ypmp

Coverage: beads-orch-ypmp partial: new detectors (duplicate code paths for one operation, module boundary violations and private cross-module names, oversized modules and functions, near-duplicate function bodies), the invariant registry of "operation X always goes through Y", a scheduled trigger for code-based detectors, routing findings that need a human decision to the needs-human digest, the found/fixed/saved/incident metrics beyond filings, and packaging the framework for repos outside orch remain; each detector is its own part of at most M

## What Changes

- **One detector registry (REQ-712).** `app/debt.py` holds the registry and the only code that files debt tickets. A detector declares its name, label, trigger, output kind, priority rule and cap; it returns findings and files nothing itself. The gate-debt, test-debt and flaky-debt checks become the first three detectors, and their old filing paths are removed in the same change.
- **Measured by orch only (REQ-713).** A detector reads the journal, orch's state, the configuration and git; never agent output, ticket text or labels.
- **Two triggers (REQ-714).** `pass` detectors run after the merge pass when the journal or the config changed since their last complete run (today's skip, now shared). `change-merge` detectors run in a new subscriber `debt` on the `UnitMerged` of a change into the base.
- **Aggregate findings become P1 candidates (REQ-715).** A finding whose target no single fix ticket can reach is filed as a candidate (`openspec-candidate` plus the detector label, no `role:`, priority 1 or higher) with a fixed text: `## Debt: <detector>`, a `Target:` line, a diagnosis section, a scope section and an escaped JSON data block. Gate debt and test debt are such detectors.
- **Bounded findings stay tickets (REQ-716).** A finding one ticket can fix (one flaky test) is filed as a ticket with the detector's role, as today.
- **One open ticket per group, a cap per check (REQ-717).** Dedupe by orch-key, at most the detector's cap of new tickets per check and repo.
- **One state section (REQ-718).** Filing times move from `gate_debt` and `flaky_debt` into one section `debt`, copied once at the first start.
- **Never stops the loop (REQ-719).** One error wrapper per detector and repo.
- **Journal and metrics (REQ-720).** Each filing writes a `debt` journal line; `orch metrics --debt` shows filings per repo and detector.
- **Gate-debt diagnosis data (REQ-721).** The gate-debt candidate carries the window's CPU utilisation and the number of gates that ran alone, so the diagnosis starts from the data that found the real cause in `beads-orch-m63x`.
- **Docs.** ADR-0166, the guide page `docs/guide/how/debt.md` with the feature `debt`, updated `gate-debt.md`, `test-budget.md` and `flaky-debt.md`, `docs/architecture.md`, `docs/extending.md` (how to add a detector), the configuration reference, and changelog fragments.

New:
- state: the section `debt` (per detector, repo and group: `ticket`, `filed`) and the flag `debt_migrated`;
- journal: lines with stage `debt`;
- CLI: the option `orch metrics --debt`;
- event-bus subscriber: `debt`;
- feature: `debt`;
- modules: `services/debt.py`, `app/debt.py`.

Changed:
- the gate-debt check files a candidate (labels `openspec-candidate`, `gate-debt`; priority 1; no `role:`) instead of a `role:<gate_debt_role>` ticket at priority 2;
- `gate_debt_role` is still accepted but ignored; `orch doctor` warns when it is set (a `changed` fragment);
- the `test-debt` candidate gets priority 1 unless its propagated priority is higher.

No new `orch.toml` key, result-file field, hook event or dependency. No saving is claimed.

Out of scope:
- New detectors (structural debt): each is its own part. The architecture review (`beads-orch-uavf1`) files structural-debt candidates from its own review, not through this registry.
- The invariant registry and a scheduled (daily or every N merges) trigger; they come with the first code-based detector.
- The needs-human digest route (`beads-orch-qgqn`) and reserved debt capacity (`beads-orch-qy169`).
- Removing the tester's and reviewer's `## Gate debt` modes; an open legacy gate-debt ticket still uses them.
- Packaging the framework as a library for projects orch does not drive.

## Capabilities

### New Capabilities

- `debt-framework`:
  - One registry of debt detectors files every debt ticket (REQ-712).
  - Detectors measure only orch's own data (REQ-713).
  - Detectors run when their data changes (REQ-714).
  - An aggregate finding becomes a high-priority candidate with a target (REQ-715).
  - A finding one fix reaches becomes a ticket (REQ-716).
  - One open ticket per finding group, a cap per check (REQ-717).
  - Debt state lives in one section, migrated once (REQ-718).
  - The debt framework never stops the loop or changes a merge (REQ-719).
  - Every debt filing is journaled and shown by `orch metrics --debt` (REQ-720).
  - The gate-debt candidate carries diagnosis data (REQ-721).

### Modified Capabilities

- `gate-debt`: the check files a candidate with a target; `gate_debt_role` is ignored; its state lives in `debt`.
- `flaky-debt`: its filing times live in `debt` (REQ-558, REQ-560); behaviour otherwise unchanged.

## Impact

- **Code:**
  - `services/debt.py` (new, pure): `Detector`, `Finding`, the text frame, the cap and the dedupe decision.
  - `app/debt.py` (new): the registry, `run_pass`, the subscriber body, filing through `ensure_ticket`, the `debt` state and its migration, the feature `debt`; listed in `hooks.BUILTIN_FEATURE_MODULES`.
  - `app/events.py`: registers the subscriber `debt`.
  - `loop.py`: `_gate_debt` and the `flakydebt.check` call are replaced by `app.debt.run_pass`; `gate_debt_text` moves to the gate-debt detector.
  - `gitops.py`: the filing part of `_test_budget` moves to the test-debt detector; the measurement helpers stay.
  - `flakydebt.py`: keeps `group`, `counts`, `title`, `ticket_text` as the flaky detector's measurement; `check` and its state code go.
  - `journal.py`: `append_debt`, the utilisation and alone counts, the `debt` metrics table; `cli.py`: `metrics --debt`; `doctor.py`: the `gate_debt_role` warning.
- **Tests:** unit tests for the service and the detectors' findings; integration tests for filing, dedupe, migration, the subscriber and the metrics; the existing gate-debt, test-budget and flaky-debt tests move to the new paths unchanged in what they check, apart from the changed gate-debt output.
- **Invariants:** no push, no tag, no branch move. Subscribers and the pass check never stop the loop (REQ-583). Agent output never reaches a detector; finding data reaches ticket text only as escaped JSON.
