# Proposal

## Why

- **One flaky test was rerun 18 times in about four hours, and nothing filed work for it.** On 2026-11-01, `tests/integration/test_reviewreq_providers_security.py::test_req466_timeout_gives_the_fixed_reason[gitlab]` passed only on its gate rerun 18 times in about four hours, with related `[gitlab]` cases. Each time orch logged `gate flaky`, sent `gate-flaky` and appended a note to `beads-orch-24n4`. The cause, a 0.3 s timeout under load, was fixed only after the supervisor filed `beads-orch-o5mg.35` by hand.
- **The flaky sink is never dispatched.** `beads.flaky_note` creates `Flaky tests in the <db> gate` with priority 3, the label `backlog` and no role, so orch never runs it. From 2026-10-22, `beads-orch-24n4` grew to 230 KB and 103 entries, until it broke the agent start (`beads-orch-sk7v`, taken by the open change `prompt-budget`). The supervisor gave it a role and compacted it on 2026-11-01.
- **Gate debt already works on demand.** `Reduce gate time of beads-orch` (`gate_target_s` 300, `gate_debt_role`) was filed 13 times from 2026-10-20, and each closed in about 30 to 60 minutes. The user expected flaky tests to be handled the same way (2026-11-01).
- **Flakes are frequent, but the journal cannot count them per test.** Measured on 2026-11-04 over the workspace journal (`runs.jsonl`): beads-orch has 235 rerun gate lines, 111 of them flaky (80 reruns of a merge gate, 31 of an attempt gate), from 2026-10-28 to 2026-11-04, with 49 on 2026-11-01 alone. No gate line names its flaky tests. The test ids exist only in the log, the hook event and the sink's notes.
- **No saving is claimed.** A flake costs a rerun and an untrusted verdict, not a failed attempt. Whether the fix tickets lower the number of flaky gates is measured after the release (Workflow follow-up).

Candidates: beads-orch-9tio

This change takes the candidate `beads-orch-9tio` (flaky tests become part of the debt mechanism).

## What Changes

- **Journal: flaky reruns name their tests (REQ-561).** A gate line with stage `rerun` and `flaky` true gets `flaky_tests`: the test ids that orch already reads from the first run's output (at most 10, each checked against orch's test-id pattern). The field is present only when at least one id was found.
- **Keys (REQ-556).** These per-repo keys are opt-in, like `gate_target_s`:
  - `flaky_debt_threshold`: an integer of at least 1, unset by default, so the check is off;
  - `flaky_debt_window_days`: 1 to 90, default 7;
  - `flaky_debt_role`: a role of kind `work`, default `impl-complex`.
  `orch doctor` warns when a threshold is set while the journal is off or `gate_rerun` is empty.
- **orch counts flakes per test (REQ-557).** After each merge pass, orch reads the journal. It counts the flaky rerun lines that name a test, within the window and after the time it recorded for that test. A test is its id without a trailing `[...]` parameter part, so parametrized cases share one count. Lines are counted, not cases.
- **orch files one fix ticket per test (REQ-558).** When a count reaches the threshold and no ticket of that test is open, orch creates `Fix flaky test <test>`: priority 1, type `bug`, labels `flaky-debt` and `role:<flaky_debt_role>`. It records `{ticket, filed}` in the new state entry `flaky_debt`, logs one line and sends the new `info` notification `flaky-debt` (REQ-562). While the ticket is open, orch files no second one, and flakes recorded while it is open do not count toward the next. A check files at most three tickets per repo.
- **The ticket carries data and rules (REQ-559).** The description is a fixed orch text with the heading `## Flaky test` and no `TEST:` line. It names the count, the threshold and the window. It tells the agent to find and fix the cause in the test or the code, and never to skip, mark expected-to-fail, delete or weaken the test. The test, its cases and the newest 10 flakes (ticket, start, stage, command) appear only in a fenced JSON block written with escaping.
- **The check never stops the loop (REQ-560).**
- **Docs.** ADR-0113; the new guide page `docs/guide/how/flaky-debt.md` and the Feature `flaky-debt`; `docs/guide/how/flaky-tests.md` links to the new page; `docs/architecture.md`; `docs/reference/configuration.md` (generated); the `orch.toml` templates; the security docs (REQ-556 to REQ-562, R-210); an `added` fragment.

This change adds:
- the `orch.toml` keys `[repos.<db>] flaky_debt_threshold`, `flaky_debt_window_days` and `flaky_debt_role`;
- the state entry `flaky_debt`;
- the journal field `flaky_tests` of gate lines;
- the Beads label `flaky-debt`;
- the notification event `flaky-debt`.

It adds no CLI command, CLI option, hook event, result-file field or dependency.

Not breaking: the keys are optional, and the check is off without a threshold. A gate line without `flaky_tests` reads as before. The existing flaky behaviour stays as it is: the rerun, the `gate_flaky` hook, the `gate-flaky` notification, the history entry and the sink ticket.

Out of scope:
- The form of the sink's notes. The open change `prompt-budget` (REQ-530) rewrites them as a bounded per-test summary. This change leaves `beads.flaky_note`, `FLAKY_DESC` and the acceptance-gate requirement "Flaky gate passes are recorded" unchanged.
- Filing the ticket inside the change that added the test, when the test is new on the integration branch (the candidate's first placement idea; design Decision 6).
- A quarantine list for attempt gates (the candidate's "optionally"; design Decision 7).
- Raising the priority of an open fix ticket, or appending to it on later flakes. Its priority is already 1, and an appending note is the unbounded growth this change avoids.
- A new mode in a bundled prompt. The rules travel in the fixed ticket text (design Decision 5).
- Setting the keys in this repo's `orch.toml`. That uses what the change adds, so it is a Workflow follow-up.

## Capabilities

### New Capabilities

- `flaky-debt`:
  - Flaky debt is configured per repo (REQ-556).
  - orch counts flaky reruns per test (REQ-557).
  - orch files one fix ticket per flaky test (REQ-558).
  - The flaky-test ticket carries the data and the rules (REQ-559).
  - The flaky-debt check never stops the loop (REQ-560).

### Modified Capabilities

- `run-journal`: new requirement "Flaky rerun lines name their tests" (REQ-561).
- `notifications`:
  - new requirement "orch reports a filed flaky-test ticket" (REQ-562);
  - modified requirement "Every notification is a typed event" (`flaky-debt` joins the `info` events of the catalogue).

## Impact

- **Code:**
  - `flakydebt.py` (new, stdlib only): the test grouping, the count over journal lines, the fixed ticket text, the check, and the Feature `flaky-debt`.
  - `loop.py`: calls the check after the merge pass, next to `_gate_debt`.
  - `gitops.py` and `gatebackends.py`: pass the first run's test ids to the rerun's journal line.
  - `journal.py`: the `flaky_tests` field.
  - `confkeys.py`, `config.py` and `doctor.py`: the three keys, their checks and the doctor warning.
  - `config.py`: the notification event `flaky-debt`.
- **Tests:**
  - `tests/unit`:
    - the grouping, the window and the recorded time;
    - the threshold, the open-ticket rule and the cap of three, with `bd` stubbed;
    - the fixed text and its escaping;
    - the keys and the doctor warning;
    - the journal field and the notification catalogue.
  - `tests/integration`: a gate that fails and passes on its rerun through a real gate shell writes `flaky_tests`; the check files one ticket through the fake `bd`.
  - `tests/e2e`: none. No loop behaviour needs a program driven end to end that a lower tier cannot show.
- **Invariants:** no push, tag, branch move or merge is added. The new code runs inside a check that catches every error, and no hook event is added, so "hooks never stop the loop" is untouched. Test ids and gate commands are untrusted data. They appear only in the title and in the escaped JSON block, and never become a command, an argument or a gate command.
