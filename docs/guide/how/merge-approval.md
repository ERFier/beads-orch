# Merge approval

Features: `merge-approval`

## What it does

orch merges a finished unit into its base branch only after a human approves it, unless the repo's rules let it merge by itself. It never pushes.

## When it acts

When a unit has passed the gate and review. With `require_approval = true` every unit waits, with `false` none does, and with `"policy"` a risk score decides.

## What you see

- `orch pending` lists the tickets that wait for approval, with the reason.
- `orch approve <id>` records your approval; the next `orch run` pass then merges the unit.
- The merge is a merge commit on the base branch; nothing is pushed.

## What you can decide

- `repos.*.require_approval` is `true` (hold every unit), `false` (hold none) or `"policy"` (hold by risk score).
- `repos.*.approval` sets the rules of `"policy"`: `threshold` (risk score), `labels` (such as `security-sensitive`), `paths` and `max_diff_lines`. A unit that crosses one waits.
- The keys are in [Configuration](../../reference/configuration.md), the commands `approve` and `pending` in [CLI](../../reference/cli.md).

## Details

[ADR-0024](../../adr/0024-approval-policy-and-risk-score.md) and the spec [merge-approval](../../../openspec/specs/merge-approval/spec.md). The operator view is in the [approvals guide](../approvals.md).
