# Proposal

## Why

Merge approval is all-or-nothing per repo. With `require_approval = true` every merge into the base branch waits for `orch approve`, even a one-line docs fix; with `false` nothing waits, even a change to the security model.

- **2026-10-07:** `require_approval` was turned off for beads-orch because every approved review waited for `orch approve` and little got finished. Since then no human has looked at any merge before it landed, including the changes to the gate, the lock, signal handling and agent confinement.
- **Integration branches (ADR-0019)** already reduced approvals to one per change, but the decision is still blind: the human sees `orch approve <epic>` and a title, not what the change does or where its risk lies.
- **orch knows the risk signals:** the `security-sensitive` label, the paths a diff touches, its size, ADR, contract and config changes, review rounds, send-backs and flaky gates. None of them feed the approval decision today.

This change takes the candidate `beads-orch-xfl` as split on 2026-10-17. Pushing branches and opening pull or merge requests for the review moved to `beads-orch-4tn5` (review-requests) and is out of scope here.

## What Changes

- **Approval policy per repo:** `require_approval` accepts `"policy"` besides `true` and `false`. With `"policy"`, orch decides per merge into the base branch (a standalone ticket, or a change's epic):
  - **rules:** configured conditions that always need a human: labels (default `security-sensitive`), path patterns, a diff size limit, ADR, contract or config files touched;
  - **risk score:** a number from fixed, documented weights for the signals above plus review rounds, send-backs, flaky gates and code changed without test changes; a configurable `threshold`;
  - a merge needs a human when a rule matches **or** the score reaches the threshold; otherwise it merges automatically.
- **Score shown:** `orch status` and the ready-to-merge notification show the score and its main contributors; every automatic merge logs its score (`merged automatically, score 23 < 40`).
- **Review summary:** when a merge needs a human, a `summary` role (agent, read-only plus the result file) writes what changed and why and where the biggest risk points are, normally about half a page and at most about one page. orch stores it with the ticket, shows it in `orch pending` and puts its first lines into the notification.
- `true` and `false` keep their meaning; existing `orch.toml` files behave as before.

## Capabilities

### New Capabilities

- `merge-approval`: how orch decides whether a merge into the base branch needs a human: rules, risk score, threshold, the review summary and how they are shown.

### Modified Capabilities

- `change-integration`: "A finished change is merged once" follows the repo's approval setting, which can now be `"policy"`; the change merge is decided like a ticket merge, with the change's whole diff and its tickets' history.

## Impact

- **Code:** a new `approval.py` (rules, score, decision), `gitops.merge_or_hold` and `loop._merge_pending_ready` (decision through it), a `summary` processor kind and bundled prompt, `cli.py` (`status`, `pending`), config validation.
- **Config:** `require_approval = "policy"` and a new optional table `[repos.<db>.approval]` (`threshold`, `labels`, `paths`, `max_diff_lines`); the `orch init` templates and `docs/extending.md`.
- **Prompts:** a new bundled `summary.md` (first line and role recognised by the fake agent).
- **Security:** the summary is untrusted agent output shown to the human, never executed; the decision uses only orch's own data (labels, git diff stats, state), never agent text.
- **Docs:** `docs/architecture.md` (merge step), README, an ADR.
- **This repo:** stays at `require_approval = false` until the user decides (2026-10-17).
