# Merge approval
Features: `merge-approval`

## What it does

orch merges a finished unit into its base branch only after a human approves it, unless the repo's rules let it merge by itself. It never pushes.

## When it acts

When a unit has passed the gate and review. With `require_approval = true` every unit waits, with `false` none does, and with `"policy"` a risk score decides.

## What you see

- `orch pending` lists every ready-to-merge unit, and `orch status` lists the same units under `Ready to merge:`. Each entry carries a marker that says what happens to it:
  - `needs your approval → orch approve <id>`: a human must approve it; the only entries that count as waiting for you. A unit with the `needs-human` hold always shows this marker, also when it is a change member.
  - `approved by <who> (tip <tip>), waiting for the merge queue`: approved at the current branch tip; the next `orch run` pass merges it.
  - `no approval needed (policy score <s>/<t>, below the threshold)` or `no approval needed (approval is off for this repo)`: the repo's policy or setting (`require_approval = false`) lets it merge after review.
  - `no approval needed: merges into its change branch <branch>`: a sub-ticket of an integration change merges into that change branch. It is not a unit for you; the change as a whole is approved (see [Changes](../changes.md)).
  - `not decided yet`: the policy has no stored decision for it yet.

  An approval stored for another tip (the branch moved, or its tip cannot be read) is still shown as `approved by <who> at <time> (tip <old tip>)` next to the current `tip <new tip>` line (or `tip unreadable`); its marker is `needs your approval → orch approve <id>` until you approve the current tip.

  The marker comes from the same decision the merge uses, so it shows what the next pass will do. The status headline counts the ready-to-merge units and those that need your approval: `<n> ready to merge (<k> need your approval)`. `orch pending` prints `Nothing waiting for approval.` above the list only when no entry needs your approval. Closed units still marked ready to merge are listed too and need `orch approve` after reopening. The marker appears in `orch status` and `orch pending` only, and both render one shared decision from the read model; `orch graph` draws the same decision as a step: `ticket:human-approval` when a human must approve, `ticket:merge` when none must (ADR-0143).
- `orch approve <id>` records your approval; the next `orch run` pass then merges the unit.
- The merge is a merge commit on the base branch; nothing is pushed.
- orch saves each merge before it moves a branch. When orch stops, or a close fails after the merge, the next start or pass finishes the merge from that record: the unit is closed once and its events are published once.

## What you can decide

- `repos.*.require_approval` is `true` (hold every unit), `false` (hold none) or `"policy"` (hold by risk score).
- `repos.*.approval` sets the rules of `"policy"`: `threshold` (risk score), `labels` (such as `security-sensitive`), `paths` and `max_diff_lines`. A unit that crosses one waits.
- The keys are in [Configuration](../../reference/configuration.md), the commands `approve` and `pending` in [CLI](../../reference/cli.md).

## Details

[ADR-0024](../../adr/0024-approval-policy-and-risk-score.md) and the spec [merge-approval](../../../openspec/specs/merge-approval/spec.md). The operator view is in the [approvals guide](../approvals.md).
