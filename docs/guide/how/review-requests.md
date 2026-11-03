# Review requests

Features: `review-requests`

## What it does

For a repo that opts in, orch pushes the branch of a unit that waits for approval and opens a pull or merge request on the git host, so people can review it there.

## When it acts

When a unit starts waiting for human approval in a repo with a `repos.<db>.review_requests` table. Without the table, nothing is pushed.

## What you see

- The review branch on the remote and a request on the host.
- The request is linked in the ticket.
- Approval on the host by a listed approver counts as approval.

## What you can decide

- `repos.*.review_requests` sets the remote, the host API and the approvers.
- orch pushes only this branch, fast-forward only; never a tag, a base or a release branch.
- The key is in [Configuration](../../reference/configuration.md); approving by hand is `orch approve` in [CLI](../../reference/cli.md).

## Details

[ADR-0090](../../adr/0090-review-requests.md) and the spec [review-requests](../../../openspec/specs/review-requests/spec.md). The setup is in [Extending orch](../../extending.md).
