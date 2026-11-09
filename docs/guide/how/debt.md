# Debt
Features: `debt`

## What it does

orch keeps one registry of debt detectors and one path that files their tickets. A detector measures orch's own data (the run journal, the state, the configuration) and reports findings; only the registry files them, at most a fixed number of new tickets per check and repo, and never twice for one open finding.

## When it acts

After each merge pass, for every detector that runs on the pass trigger and applies to a repo. A detector is skipped while the journal and the configuration are unchanged since its last complete run. A run that failed or held a finding back because of the cap is repeated on the next pass. No detector is registered yet; the gate, test and flaky checks still run as before.

## What you see

- One journal line with stage `debt` per filing: `repo`, `detector`, `group`, `ticket`, `outcome` (`filed` or `reused`), `measured`, `target` and `start`.
- A bounded finding becomes a ticket with the detector label and `role:<role>`. An aggregate finding becomes a candidate with `openspec-candidate` and the detector label, no role, priority 1 or higher.
- A failure is logged as `<repo>: <detector> check failed: <error>` and retried on the next pass; it never stops the loop.
- The first start of this version logs `debt: migrated <n> entries`: it copies the `gate_debt` and `flaky_debt` state into the `debt` section and leaves the old sections in place.

## What you can decide

- There is no key: the feature is on. A detector's own keys stay as they are: `gate_target_s`, `test_budget_s` and `flaky_debt_threshold`.
- With `[general] journal = false` no detector runs.

## Details

[ADR-0166](../../adr/0166-debt-framework.md) and the spec `debt-framework` in `openspec/changes/debt-framework`.
