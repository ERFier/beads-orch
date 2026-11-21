# Debt
Features: `debt`

## What it does

orch keeps one registry of debt detectors and one path that files their tickets. A detector measures orch's own data (the run journal, the state, the configuration, git) and reports findings; only the registry files them. Each check files at most a fixed number of new tickets per repo, and never a second one for an open finding.

## When it acts

- `pass`: after each merge pass, for every detector that applies to a repo. A detector is skipped while the journal and the configuration are unchanged since its last complete run. A run that failed, or held a finding back because of the cap, runs again on the next pass.
- `change-merge`: when a change merges into its base branch, the subscriber `debt` runs the detectors of that trigger.

## What you see

- A bounded finding (one flaky test) becomes a ticket with the detector label and `role:<role>`.
- An aggregate finding (a repo's gate time, a change's added test time) becomes a candidate with the labels `openspec-candidate` and the detector label, no `role:`, priority 1 or the propagated priority when that is higher. orch never dispatches a candidate; ranking, proposal and planning size the change that reaches the target.
- A candidate's text starts with `## Debt: <detector>`, then a `Target:` line, `### Diagnosis`, `### Scope`, and the data as escaped JSON. No line starts with `TEST:`.
- Each filing writes one journal line with stage `debt`: `repo`, `detector`, `group`, `ticket`, `outcome` (`filed` or `reused`), `measured`, `target` and `start`. `orch metrics --debt` shows the filings per repo and detector.
- A failure is logged as `<repo>: <detector> check failed: <error>` and retried on the next pass; it never stops the loop or changes a merge.
- Filing times live in the state section `debt`. The first start of this version logs `debt: migrated <n> entries`: it copies the `gate_debt` and `flaky_debt` state into `debt` and sets `debt_migrated`; the old sections stay in place.

## What you can decide

- There is no key: the framework is on. Each detector's own keys stay as they are: `gate_target_s`, `gate_trend_pct`, `test_budget_s` and `flaky_debt_threshold`.
- With `[general] journal = false` no detector runs.

## Details

[ADR-0166](../../adr/0166-debt-framework.md) and the spec `debt-framework` in `openspec/changes/debt-framework`. The detectors: [Gate debt](gate-debt.md), [Flaky debt](flaky-debt.md), [Size debt](size-debt.md), [Boundary debt](boundary-debt.md), [Path debt](path-debt.md) and [Test budget](test-budget.md).
