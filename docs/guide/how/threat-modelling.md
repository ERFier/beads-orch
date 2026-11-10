# Threat modelling
Features: `threat-modelling`

## What it does

In a repo with integration branches, every change gets one change security review before its archive and change merge, whatever its labels (an empty `general.security_review_role` turns it off). The security reviewer checks the whole change diff against the threat model, and the change's tickets get only their normal review. Findings become planned fix tickets inside the change. The rounds are bounded by `general.max_review_rounds`; after the last round with changes requested, a human decides (`needs-human` on the epic). orch also holds the epic when a ticket carrying the review's or the planning ticket's orch-key was not filed by orch (close that ticket, then remove `needs-human`), or when the review ticket was closed without a result (reopen it, then remove `needs-human`).

Elsewhere, a `security-sensitive` ticket is reviewed by the security reviewer only when its work role is configured for review (`roles.*.review_role` is set). In that case orch uses the security review role instead of the normal review role, and the security reviewer checks the change against the threat model. A security-sensitive ticket whose role has no review role goes straight to merge or approval.

New threats a security review reports become separate threat-model work for a security architect, who keeps the model in the repo up to date.

## When it acts

When a ticket outside a change carries the `security-sensitive` label and its work role has a `review_role`, or when a security review reports `new_threats` (threat-model work). The prompts limit the scope to attackers who reach the system through untrusted channels.

## What you see

- Updates to the security documents in the repo's security directory.
- Threat tickets and review findings that name the affected asset.
- In a repo with integration branches, one change security review ticket per round, below the change's epic.
- Whether a security-sensitive unit waits for human approval depends on the repo's approval configuration (see merge approval).

## What you can decide

- `general.security_review_role` names the security reviewer role.
- `general.max_review_rounds` sets the number of change security review rounds.
- `repos.*.security_dir` sets the directory that holds the security documents.
- The keys are in [Configuration](../../reference/configuration.md).

## Details

[ADR-0044](../../adr/0044-threat-model-scope.md), [ADR-0047](../../adr/0047-threat-model-measures.md), [ADR-0165](../../adr/0165-change-security-review.md) and the spec [threat-modelling](../../../openspec/specs/threat-modelling/spec.md). The change security review is specified by the spec `change-security-review` in `openspec/changes/change-security-review`.
